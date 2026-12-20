from __future__ import annotations

import logging
from time import perf_counter

from sqlalchemy import select

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_generation import KnowledgeGeneration
from app.models.knowledge_workspace import KnowledgeState
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.embedder import BaseEmbedder
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.reranker_gate import RerankerGate
from app.services.rag.vector_store import BaseVectorStore, ChromaVectorStore

logger = logging.getLogger(__name__)


class _VisibilityVerificationError(RuntimeError):
    pass


class VectorBackedRAGService(BaseRAGService):
    def __init__(
        self,
        vector_store: BaseVectorStore,
        embedder: BaseEmbedder,
        query_rewriter: QueryRewriter,
        reranker: Reranker,
        fallback: BaseRAGService | None = None,
        candidate_k: int = 20,
        reranker_gate: RerankerGate | None = None,
        visibility=None,
    ) -> None:
        self.vector_store = vector_store
        self.embedder = embedder
        self.query_rewriter = query_rewriter
        self.reranker = reranker
        self.fallback = fallback
        self.candidate_k = max(candidate_k, 1)
        self.reranker_gate = reranker_gate or RerankerGate()
        self.visibility = visibility
        self.last_mode = "not_run"
        self.last_embedding_ms = 0.0
        self.last_vector_query_ms = 0.0
        self.last_rerank_ms = 0.0
        self.last_reranker_mode = "not_run"

    async def _current_generation(self) -> int:
        # Read columns directly: the request's ORM identity map can predate a rebuild.
        row = (await self.visibility.session.execute(
            select(KnowledgeGeneration.generation, KnowledgeGeneration.indexed_generation)
            .where(KnowledgeGeneration.id == KnowledgeGenerationRepository.SINGLETON_ID)
        )).one()
        if row.generation != row.indexed_generation:
            raise RuntimeError("Stale RAG generation")
        return row.generation

    async def _read_current_epoch(self) -> int | None:
        visibility = self.visibility
        if visibility is None:
            return None
        reader = getattr(visibility, "read_epoch", None)
        if callable(reader):
            value = await reader()
            return int(value) if value is not None else None
        session = getattr(visibility, "session", None)
        if session is not None and callable(getattr(session, "execute", None)):
            result = await session.execute(
                select(KnowledgeState.epoch).where(KnowledgeState.id == 1)
            )
            value = result.scalar_one_or_none()
            return int(value) if value is not None else 1
        return None

    async def _managed_index_still_current(self, generation: int) -> bool:
        try:
            if await self._current_generation() != generation:
                return False
        except Exception:
            logger.exception("RAG generation changed after retrieval filtering.")
            return False
        store = self.vector_store
        if not isinstance(store, ChromaVectorStore):
            return True
        checker = getattr(store, "is_current", None)
        if not callable(checker):
            return False
        uses_base_checker = getattr(type(store), "is_current", None) is ChromaVectorStore.is_current
        has_pointer_state = hasattr(store, "pending_path") and hasattr(store, "persist_dir")
        if uses_base_checker and not has_pointer_state:
            return True
        readiness = getattr(store, "_require_ready", None)
        if callable(readiness) and (
            type(store) is ChromaVectorStore
            or getattr(type(store), "_require_ready", None) is not ChromaVectorStore._require_ready
        ):
            try:
                readiness()
            except Exception:
                logger.exception("RAG publication became pending after retrieval filtering.")
                return False
        try:
            return bool(checker(generation))
        except Exception:
            logger.exception("RAG index became unavailable or pending after retrieval filtering.")
            return False

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        # Avoid one target monopolising a comparison's semantic candidate window.
        if scope is not None and scope.source_entry_ids:
            return await self._fallback_or_empty(
                query, normalized_query or query, top_k, scope, "multi_entry_scope"
            )
        # A subject scope is a relation across published revisions, not the
        # source entry id stored in vector metadata.  Chroma cannot express the
        # revision-subject join safely, so use the authoritative repository
        # fallback instead of widening or silently dropping the scope.
        if scope is not None and scope.subject_entry_id is not None:
            return await self._fallback_or_empty(
                query, normalized_query or query, top_k, scope, "subject_scope"
            )
        self.last_embedding_ms = 0.0
        self.last_vector_query_ms = 0.0
        self.last_rerank_ms = 0.0
        self.last_reranker_mode = "not_run"
        try:
            initial_epoch = await self._read_current_epoch()
        except Exception:
            logger.exception("Could not read the current knowledge epoch before retrieval.")
            return await self._fallback_or_empty(query, normalized_query or query, top_k, scope, "visibility_error")
        normalized = normalized_query or self.query_rewriter.rewrite(query)
        try:
            generation_args = {}
            if isinstance(self.vector_store, ChromaVectorStore):
                generation_args["generation"] = await self._current_generation()
            collection_count = self.vector_store.count(**generation_args)
            if collection_count == 0:
                return await self._fallback_or_empty(query, normalized, top_k, scope, "empty_collection")

            embedding_started_at = perf_counter()
            query_embedding = self.embedder.embed(normalized)
            self.last_embedding_ms = (perf_counter() - embedding_started_at) * 1000

            query_started_at = perf_counter()
            candidates = self.vector_store.query(
                query_embedding,
                top_k=self.candidate_k,
                where=self._scope_to_where(scope),
                **generation_args,
            )
            if generation_args and await self._current_generation() != generation_args["generation"]:
                raise RuntimeError("RAG generation changed during retrieval")
            self.last_vector_query_ms = (perf_counter() - query_started_at) * 1000
        except Exception:
            logger.exception("Vector retrieval failed; falling back to repository-backed RAG.")
            return await self._fallback_or_empty(query, normalized, top_k, scope, "vector_error")

        if not candidates:
            return await self._fallback_or_empty(query, normalized, top_k, scope, "no_candidates")

        validator = getattr(self.fallback, "is_current_vector_result", None)
        current_loader = getattr(self.fallback, "current_vector_document", None)
        batch_loader = getattr(self.fallback, "published_vector_documents", None)
        if not callable(validator):
            validator = None
        if not callable(current_loader):
            current_loader = None
        if not callable(batch_loader):
            batch_loader = None

        documents: list[RetrievedDocument] = []
        seen_candidate_ids: set = set()
        requested_window = self.candidate_k
        current_batch = candidates
        expansion_attempts = 0
        while True:
            new_results = []
            for result in current_batch:
                key = self._candidate_window_key(result)
                if key in seen_candidate_ids:
                    continue
                seen_candidate_ids.add(key)
                new_results.append(result)
            if new_results:
                try:
                    window_documents = await self._resolve_window(
                        new_results,
                        scope,
                        validator,
                        current_loader,
                        batch_loader,
                    )
                except _VisibilityVerificationError:
                    return await self._fallback_or_empty(
                        query, normalized, top_k, scope, "visibility_error"
                    )
                documents = self._dedupe_documents(documents + window_documents)

            if not new_results:
                break
            if len(documents) >= self.candidate_k:
                break
            if len(current_batch) < requested_window:
                break
            effective_total = (
                int(collection_count)
                if isinstance(collection_count, int) and collection_count >= len(current_batch)
                else None
            )
            if effective_total is not None and requested_window >= effective_total:
                break
            expansion_attempts += 1
            if expansion_attempts > 12:
                break
            next_window = requested_window * 2
            if effective_total is not None and effective_total > requested_window:
                next_window = min(effective_total, next_window)
            if next_window <= requested_window:
                break
            requested_window = next_window
            try:
                query_started_at = perf_counter()
                current_batch = self.vector_store.query(
                    query_embedding,
                    top_k=requested_window,
                    where=self._scope_to_where(scope),
                    **generation_args,
                )
                if generation_args and await self._current_generation() != generation_args["generation"]:
                    raise RuntimeError("RAG generation changed during retrieval")
                self.last_vector_query_ms = (perf_counter() - query_started_at) * 1000
            except Exception:
                logger.exception("Vector retrieval failed while expanding candidates.")
                return await self._fallback_or_empty(query, normalized, top_k, scope, "vector_error")
            if not current_batch:
                break

        documents = self._dedupe_documents(documents)
        fallback_consulted = False
        fallback_only = False
        if validator is not None and self.fallback is not None:
            fallback_consulted = True
            supplement = await self._try_fallback_retrieve(
                query,
                normalized,
                top_k=max(top_k * 4, 10),
                scope=scope,
            )
            if supplement:
                documents = self._dedupe_documents(documents + list(supplement))

        if not documents:
            if fallback_consulted or self.fallback is None:
                self.last_mode = "fallback:no_published_vectors"
                return []
            fallback_only = True
            self.last_mode = "fallback:no_published_vectors"
            fallback_documents = await self._fallback_or_empty(
                query, normalized, top_k, scope, "no_published_vectors"
            )
            if not fallback_documents:
                return []
            documents = self._dedupe_documents(list(fallback_documents))

        if (
            not fallback_consulted
            and self.visibility is not None
            and len(documents) < top_k
            and self.fallback is not None
        ):
            fallback_consulted = True
            fallback_documents = await self._try_fallback_retrieve(
                query, normalized, top_k=top_k, scope=scope
            )
            if fallback_documents:
                documents = self._dedupe_documents(documents + list(fallback_documents))

        if not documents:
            return []

        generation = generation_args.get("generation")
        state_reason: str | None = None
        if isinstance(generation, int):
            if not await self._managed_index_still_current(generation):
                state_reason = "vector_error"
        if state_reason is None:
            try:
                final_epoch = await self._read_current_epoch()
            except Exception:
                logger.exception("Could not verify the knowledge epoch after retrieval filtering.")
                state_reason = "visibility_error"
            else:
                if initial_epoch is not None and final_epoch != initial_epoch:
                    state_reason = "visibility_changed"

        recovered = False
        if state_reason is not None:
            if self.fallback is None:
                self.last_mode = f"fallback:{state_reason}"
                return []
            documents = await self._fallback_or_empty(
                query, normalized, top_k, scope, state_reason
            )
            recovered = True
            documents, _invalidated = await self._fresh_final_documents(documents, scope)
            documents = self._dedupe_documents(documents)
            if not documents:
                return []
        else:
            documents, invalidated = await self._fresh_final_documents(documents, scope)
            documents = self._dedupe_documents(documents)
            if invalidated and not documents and not recovered and self.fallback is not None:
                documents = await self._fallback_or_empty(
                    query, normalized, top_k, scope, "visibility_changed"
                )
                recovered = True
                documents, _invalidated = await self._fresh_final_documents(documents, scope)
                documents = self._dedupe_documents(documents)
            if not documents:
                return []

        decision = self.reranker_gate.decide(
            scope=scope,
            candidate_count=len(documents),
            top_k=top_k,
        )
        rerank_started_at = perf_counter()
        if not decision.should_rerank:
            ranked = Reranker().rerank(query, documents, top_k=top_k)
            self.last_reranker_mode = f"skipped:{decision.reason}"
        else:
            try:
                ranked = self.reranker.rerank(query, documents, top_k=top_k)
                self.last_reranker_mode = str(
                    getattr(
                        self.reranker,
                        "last_mode",
                        getattr(self.reranker, "mode_name", type(self.reranker).__name__),
                    )
                )
            except Exception:
                logger.exception("Reranker failed outside its fallback wrapper; preserving vector order.")
                ranked = Reranker().rerank(query, documents, top_k=top_k)
                self.last_reranker_mode = "stable_order_fallback"
        self.last_rerank_ms = (perf_counter() - rerank_started_at) * 1000

        for item in ranked:
            item.document.score = item.score

        if state_reason is None and not recovered and not fallback_only:
            self.last_mode = "vector"
        elif self.last_mode == "not_run":
            self.last_mode = "vector"
        logger.info(
            "Vector RAG retrieved %s candidates in %.2fms after %.2fms embedding; "
            "reranker=%s returned %s documents in %.2fms.",
            len(candidates),
            self.last_vector_query_ms,
            self.last_embedding_ms,
            self.last_reranker_mode,
            len(ranked),
            self.last_rerank_ms,
        )
        return [item.document for item in ranked]

    async def _resolve_window(
        self,
        candidates,
        scope: RetrievalScope | None,
        validator,
        current_loader,
        batch_loader,
    ) -> list[RetrievedDocument]:
        parsed_candidates: list[tuple[object, tuple[str, int, str]]] = []
        authoritative_documents: list[RetrievedDocument] = []
        stale_candidates: list[tuple[object, RetrievedDocument]] = []
        if batch_loader is not None:
            eligible = [result for result in candidates if self._metadata_chunk_matches(result)]
            snapshots: dict = {}
            if eligible:
                try:
                    loaded = await batch_loader([result.id for result in eligible])
                except Exception:
                    logger.exception("Could not batch validate vector results against fresh knowledge.")
                    loaded = {}
                if isinstance(loaded, dict):
                    snapshots = loaded
            for result in eligible:
                document = snapshots.get(result.id)
                if document is None:
                    continue
                if document.content == result.document:
                    if self.visibility is None:
                        if not self._matches_authoritative_identity(result, document):
                            continue
                        if not self._matches_document_scope(document, scope):
                            continue
                        document.score = result.score
                        authoritative_documents.append(document)
                        continue
                    reference = self._reference_from_result(result)
                    if reference is None:
                        continue
                    if (
                        document.chunk_id != reference[0]
                        or self._parse_positive_int(document.entry_id) != reference[1]
                        or not document.revision_id
                        or str(document.revision_id) != reference[2]
                    ):
                        continue
                    parsed_candidates.append((result, reference))
                elif self.visibility is not None:
                    stale_candidates.append((result, document))
        else:
            for result in candidates:
                if not self._metadata_chunk_matches(result):
                    continue
                if validator is not None:
                    try:
                        is_current = await validator(result.id, result.document)
                    except Exception:
                        logger.exception("Could not validate vector result against current knowledge chunks.")
                        continue
                    if not is_current:
                        if self.visibility is not None and current_loader is not None:
                            try:
                                current = await current_loader(result.id)
                            except Exception:
                                logger.exception(
                                    "Could not load the current document for a stale vector result."
                                )
                                current = None
                            if current is not None:
                                stale_candidates.append((result, current))
                        continue
                    if self.visibility is None:
                        if current_loader is None:
                            continue
                        try:
                            current = await current_loader(result.id)
                        except Exception:
                            logger.exception("Could not load the authoritative current vector document.")
                            continue
                        if not self._matches_authoritative_identity(result, current):
                            continue
                        if not self._matches_document_scope(current, scope):
                            continue
                        current.score = result.score
                        authoritative_documents.append(current)
                        continue
                elif self.visibility is None:
                    logger.warning(
                        "Cannot verify vector result %s as published because no visibility service "
                        "or current-chunk validator is available; using fallback.",
                        result.id,
                    )
                    continue

                reference = self._reference_from_result(result)
                if reference is None:
                    continue
                parsed_candidates.append((result, reference))

        pending_replacements: list[tuple[object, RetrievedDocument, tuple[str, int, str]]] = []
        for original, replacement in stale_candidates:
            if not replacement.chunk_id or replacement.chunk_id != original.id:
                continue
            reference = self._replacement_reference(replacement)
            if reference is None:
                continue
            pending_replacements.append((original, replacement, reference))

        references = [reference for _, reference in parsed_candidates]
        references.extend(reference for _, _, reference in pending_replacements)
        visible: dict = {}
        if references and self.visibility is not None:
            try:
                result_map = await self.visibility.get_published_chunks(references)
            except Exception:
                logger.exception("Could not verify vector results against published knowledge.")
                raise _VisibilityVerificationError() from None
            if isinstance(result_map, dict):
                visible = result_map

        replacement_documents: list[RetrievedDocument] = []
        for _original, replacement, reference in pending_replacements:
            chunk = visible.get(reference)
            if chunk is None:
                continue
            if not self._chunk_matches_reference(chunk, reference):
                continue
            if not self._scope_matches_chunk(scope, chunk, reference):
                continue
            document = self._document_from_chunk(chunk, reference, replacement.score)
            if document is not None:
                replacement_documents.append(document)

        documents: list[RetrievedDocument] = list(authoritative_documents) + replacement_documents
        for result, reference in parsed_candidates:
            chunk = visible.get(reference)
            if chunk is None:
                continue
            if not self._chunk_matches_reference(chunk, reference):
                continue
            if not self._scope_matches_chunk(scope, chunk, reference):
                continue
            document = self._document_from_chunk(chunk, reference, result.score)
            if document is not None:
                documents.append(document)
        return documents

    async def _fresh_published_entry_refs(
        self, references: list[tuple[int, str]]
    ) -> set[tuple[int, str]] | None:
        normalized: set[tuple[int, str]] = set()
        for entry_id, revision_id in references:
            parsed = self._parse_positive_int(entry_id)
            if parsed is None or not revision_id or isinstance(revision_id, bool):
                continue
            normalized.add((parsed, str(revision_id)))
        if not normalized:
            return set()
        method = getattr(self.fallback, "fresh_published_entry_references", None)
        if callable(method):
            try:
                allowed = await method(list(normalized))
            except Exception:
                logger.exception("Could not verify published entry references against fresh knowledge.")
                return set()
            if allowed is None:
                return None
            current: set[tuple[int, str]] = set()
            for item in allowed:
                try:
                    entry_id, revision_id = item
                except (TypeError, ValueError):
                    continue
                parsed = self._parse_positive_int(entry_id)
                if parsed is None or not revision_id or isinstance(revision_id, bool):
                    continue
                current.add((parsed, str(revision_id)))
            return {reference for reference in normalized if reference in current}
        session = getattr(self.visibility, "session", None)
        if session is None or not callable(getattr(session, "execute", None)):
            return None
        entry_ids = {entry_id for entry_id, _ in normalized}
        try:
            rows = (await session.execute(
                select(
                    KnowledgeEntry.id,
                    KnowledgeEntry.published_revision_id,
                    KnowledgeEntry.withdrawn_at,
                ).where(KnowledgeEntry.id.in_(entry_ids))
            )).all()
        except Exception:
            logger.exception("Could not verify published entry references against fresh knowledge.")
            return set()
        existing = {
            int(entry_id): (published_revision_id, withdrawn_at)
            for entry_id, published_revision_id, withdrawn_at in rows
            if entry_id is not None
        }
        current: set[tuple[int, str]] = set()
        for reference in normalized:
            row = existing.get(reference[0])
            if row is None:
                # Legacy/fake fallback references may not exist in the database.
                current.add(reference)
                continue
            published_revision_id, withdrawn_at = row
            if (
                withdrawn_at is None
                and published_revision_id
                and str(published_revision_id) == reference[1]
            ):
                current.add(reference)
        return current

    async def _fresh_final_documents(
        self,
        documents: list[RetrievedDocument],
        scope: RetrievalScope | None,
    ) -> tuple[list[RetrievedDocument], bool]:
        if not documents:
            return [], False
        invalidated = False
        chunk_docs: list[tuple[RetrievedDocument, tuple[str, int, str]]] = []
        entry_docs: list[tuple[RetrievedDocument, tuple[int, str]]] = []
        passthrough: list[RetrievedDocument] = []
        for document in documents:
            if document.chunk_id:
                reference = self._replacement_reference(document)
                if reference is None:
                    invalidated = True
                    continue
                chunk_docs.append((document, reference))
            elif document.entry_id is not None and document.revision_id:
                entry_id = self._parse_positive_int(document.entry_id)
                if (
                    entry_id is None
                    or isinstance(document.revision_id, bool)
                    or not isinstance(document.revision_id, (str, int))
                    or not str(document.revision_id).strip()
                ):
                    invalidated = True
                    continue
                entry_docs.append((document, (entry_id, str(document.revision_id).strip())))
            else:
                passthrough.append(document)

        final_chunks: list[RetrievedDocument] = []
        if chunk_docs:
            getter = (
                getattr(self.visibility, "get_published_chunks", None)
                if self.visibility is not None
                else None
            )
            verified_chunks: list[tuple[RetrievedDocument, tuple[str, int, str]]] = []
            if callable(getter):
                references = list(dict.fromkeys(reference for _, reference in chunk_docs))
                try:
                    fresh_map = await getter(references)
                except Exception:
                    logger.exception("Could not re-verify published chunks after filtering.")
                    fresh_map = {}
                if not isinstance(fresh_map, dict):
                    fresh_map = {}
                for document, reference in chunk_docs:
                    chunk = fresh_map.get(reference)
                    if (
                        chunk is None
                        or not self._chunk_matches_reference(chunk, reference)
                        or not self._scope_matches_chunk(scope, chunk, reference)
                    ):
                        invalidated = True
                        continue
                    rebuilt = self._document_from_chunk(chunk, reference, document.score)
                    if rebuilt is None:
                        invalidated = True
                        continue
                    verified_chunks.append((rebuilt, reference))
            else:
                verified_chunks.extend(chunk_docs)
            batch_loader = getattr(self.fallback, "published_vector_documents", None)
            if verified_chunks and callable(batch_loader):
                chunk_ids = list(dict.fromkeys(reference[0] for _, reference in verified_chunks))
                try:
                    fresh_docs = await batch_loader(chunk_ids)
                except Exception:
                    logger.exception("Could not re-verify published chunks against fresh knowledge.")
                    fresh_docs = None
                if isinstance(fresh_docs, dict):
                    for document, reference in verified_chunks:
                        fresh = fresh_docs.get(reference[0])
                        if (
                            fresh is None
                            or self._parse_positive_int(fresh.entry_id) != reference[1]
                            or not fresh.revision_id
                            or str(fresh.revision_id) != reference[2]
                        ):
                            invalidated = True
                            continue
                        if (
                            scope is not None
                            and scope.entry_ids
                            and self._parse_positive_int(fresh.entry_id) not in scope.entry_ids
                        ):
                            invalidated = True
                            continue
                        if not callable(getter) and scope is not None and scope.category is not None:
                            invalidated = True
                            continue
                        fresh.score = document.score
                        final_chunks.append(fresh)
                else:
                    final_chunks.extend(document for document, _ in verified_chunks)
            else:
                final_chunks.extend(document for document, _ in verified_chunks)

        final_entries: list[RetrievedDocument] = []
        if entry_docs:
            references = list(dict.fromkeys(reference for _, reference in entry_docs))
            allowed = await self._fresh_published_entry_refs(references)
            if allowed is None:
                final_entries.extend(document for document, _ in entry_docs)
            else:
                for document, reference in entry_docs:
                    if reference not in allowed:
                        invalidated = True
                        continue
                    final_entries.append(document)

        return final_chunks + final_entries + passthrough, invalidated

    @classmethod
    def _dedupe_documents(cls, documents: list[RetrievedDocument]) -> list[RetrievedDocument]:
        chunk_documents: list[RetrievedDocument] = []
        entry_documents: list[RetrievedDocument] = []
        other_documents: list[RetrievedDocument] = []
        seen_chunks: set[tuple[int, str, str]] = set()
        seen_entries: set[tuple[int, str]] = set()
        seen_other: set[tuple[str, str, str]] = set()
        chunk_pairs: set[tuple[int, str]] = set()
        for document in documents:
            entry_id = cls._parse_positive_int(document.entry_id)
            revision_value = document.revision_id
            revision_id = (
                str(revision_value).strip()
                if isinstance(revision_value, (str, int))
                and not isinstance(revision_value, bool)
                and str(revision_value).strip()
                else None
            )
            if document.chunk_id and entry_id is not None and revision_id is not None:
                key = (entry_id, revision_id, str(document.chunk_id))
                if key in seen_chunks:
                    continue
                seen_chunks.add(key)
                chunk_pairs.add((entry_id, revision_id))
                chunk_documents.append(document)
            elif entry_id is not None and revision_id is not None:
                key = (entry_id, revision_id)
                if key in seen_entries:
                    continue
                seen_entries.add(key)
                entry_documents.append(document)
            else:
                key = (document.title, document.content, document.source)
                if key in seen_other:
                    continue
                seen_other.add(key)
                other_documents.append(document)
        entry_documents = [
            document for document in entry_documents
            if (
                cls._parse_positive_int(document.entry_id),
                str(document.revision_id).strip(),
            ) not in chunk_pairs
        ]
        return chunk_documents + entry_documents + other_documents

    async def _try_fallback_retrieve(
        self,
        query: str,
        normalized_query: str,
        *,
        top_k: int,
        scope: RetrievalScope | None,
    ) -> list[RetrievedDocument] | None:
        if self.fallback is None:
            return None
        try:
            documents = await self.fallback.retrieve(
                query,
                normalized_query=normalized_query,
                top_k=top_k,
                scope=scope,
            )
            if scope is not None and scope.source_entry_ids:
                documents = [document for document in documents
                             if self._parse_positive_int(document.entry_id) in scope.entry_ids]
            return documents
        except Exception:
            logger.exception("Repository-backed RAG fallback retrieval failed.")
            return None

    @staticmethod
    def _parse_positive_int(value) -> int | None:
        if value is None or isinstance(value, bool) or not isinstance(value, (int, str)):
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if parsed >= 1 else None

    @staticmethod
    def _candidate_window_key(result):
        metadata = getattr(result, "metadata", None)
        if not isinstance(metadata, dict):
            metadata = {}
        key = (
            getattr(result, "id", None),
            getattr(result, "document", None),
            metadata.get("source_entry_id"),
            metadata.get("revision_id"),
            metadata.get("chunk_id"),
        )
        try:
            hash(key)
            return key
        except TypeError:
            return repr(key)

    @classmethod
    def _metadata_chunk_matches(cls, result) -> bool:
        if not isinstance(getattr(result, "id", None), str) or not result.id:
            return False
        metadata = getattr(result, "metadata", None)
        if not isinstance(metadata, dict):
            return False
        metadata_chunk_id = metadata.get("chunk_id")
        if metadata_chunk_id is not None and str(metadata_chunk_id) != result.id:
            return False
        return True

    @classmethod
    def _reference_from_result(cls, result) -> tuple[str, int, str] | None:
        metadata = getattr(result, "metadata", None)
        if not isinstance(metadata, dict):
            return None
        entry_id = cls._parse_positive_int(metadata.get("source_entry_id"))
        if entry_id is None:
            return None
        raw_revision_id = metadata.get("revision_id")
        if (
            raw_revision_id is None
            or isinstance(raw_revision_id, bool)
            or not isinstance(raw_revision_id, (str, int))
        ):
            return None
        revision_id = str(raw_revision_id).strip()
        if not revision_id:
            return None
        return (result.id, entry_id, revision_id)

    @classmethod
    def _replacement_reference(cls, document: RetrievedDocument) -> tuple[str, int, str] | None:
        if (
            not isinstance(document.chunk_id, str)
            or not document.chunk_id
            or document.entry_id is None
            or not isinstance(document.revision_id, (str, int))
            or isinstance(document.revision_id, bool)
        ):
            return None
        entry_id = cls._parse_positive_int(document.entry_id)
        if entry_id is None:
            return None
        revision_id = str(document.revision_id).strip()
        if not revision_id:
            return None
        return (document.chunk_id, entry_id, revision_id)

    @classmethod
    def _chunk_matches_reference(cls, chunk, reference: tuple[str, int, str]) -> bool:
        chunk_id, entry_id, revision_id = reference
        if chunk is None:
            return False
        chunk_chunk_id = getattr(chunk, "chunk_id", None)
        if chunk_chunk_id is not None and str(chunk_chunk_id) != chunk_id:
            return False
        chunk_entry_id = getattr(chunk, "source_entry_id", None)
        if chunk_entry_id is not None and cls._parse_positive_int(chunk_entry_id) != entry_id:
            return False
        chunk_revision_id = getattr(chunk, "revision_id", None)
        if chunk_revision_id is not None and str(chunk_revision_id) != revision_id:
            return False
        return True

    @classmethod
    def _matches_authoritative_identity(cls, result, document: RetrievedDocument | None) -> bool:
        """Require vector metadata and repository identity to agree exactly."""
        if (
            document is None
            or document.chunk_id != result.id
            or document.content != result.document
        ):
            return False
        if not cls._metadata_chunk_matches(result):
            return False
        metadata = result.metadata
        raw_entry_id = metadata.get("source_entry_id")
        raw_revision_id = metadata.get("revision_id")
        if (
            isinstance(raw_entry_id, bool)
            or not isinstance(raw_entry_id, (int, str))
            or not raw_revision_id
            or document.entry_id is None
            or not document.revision_id
        ):
            return False
        parsed_entry_id = cls._parse_positive_int(raw_entry_id)
        document_entry_id = cls._parse_positive_int(document.entry_id)
        if parsed_entry_id is None or document_entry_id is None:
            return False
        return (
            parsed_entry_id == document_entry_id
            and str(raw_revision_id) == str(document.revision_id)
        )

    @classmethod
    def _matches_document_scope(
        cls,
        document: RetrievedDocument,
        scope: RetrievalScope | None,
    ) -> bool:
        if scope is None or scope.is_empty():
            return True
        if scope.category is not None:
            # Without an authoritative chunk row there is no trustworthy
            # category. Never guess it from the rendered document content.
            return False
        if scope.entry_ids:
            entry_id = cls._parse_positive_int(document.entry_id)
            if entry_id is None or entry_id not in scope.entry_ids:
                return False
        return True

    @classmethod
    def _scope_matches_chunk(
        cls,
        scope: RetrievalScope | None,
        chunk,
        reference: tuple[str, int, str],
    ) -> bool:
        if scope is None or scope.is_empty():
            return True
        if scope.entry_ids:
            if reference[1] not in scope.entry_ids:
                return False
            chunk_entry_id = getattr(chunk, "source_entry_id", None)
            if (
                chunk_entry_id is not None
                and cls._parse_positive_int(chunk_entry_id) not in scope.entry_ids
            ):
                return False
        if scope.category is not None:
            category = getattr(chunk, "category", None)
            if not isinstance(category, str) or category != scope.category:
                return False
        return True

    @classmethod
    def _document_from_chunk(
        cls,
        chunk,
        reference: tuple[str, int, str],
        score: float,
    ) -> RetrievedDocument | None:
        title = getattr(chunk, "title", None)
        category = getattr(chunk, "category", None)
        body = getattr(chunk, "content", None)
        source = getattr(chunk, "source", None)
        if not all(isinstance(value, str) for value in (title, category, body, source)):
            return None
        chunk_id = getattr(chunk, "chunk_id", None)
        if chunk_id is not None and str(chunk_id) != reference[0]:
            return None
        entry_id = cls._parse_positive_int(getattr(chunk, "source_entry_id", None))
        if entry_id is None:
            entry_id = reference[1]
        if entry_id != reference[1]:
            return None
        revision_value = getattr(chunk, "revision_id", None)
        revision_id = str(revision_value) if revision_value is not None else reference[2]
        if revision_id != reference[2]:
            return None
        content = "\n".join([title, category, body])
        return RetrievedDocument(
            title=title,
            content=content,
            snippet=content[:200],
            source=source,
            score=score,
            entry_id=entry_id,
            revision_id=revision_id,
            chunk_id=reference[0],
        )

    async def _fallback_or_empty(
        self,
        query: str,
        normalized_query: str,
        top_k: int,
        scope: RetrievalScope | None,
        reason: str,
    ) -> list[RetrievedDocument]:
        self.last_mode = f"fallback:{reason}"
        logger.warning("Vector RAG unavailable (%s); using repository-backed fallback.", reason)
        if self.fallback is None:
            return []
        try:
            documents = await self.fallback.retrieve(
                query,
                normalized_query=normalized_query,
                top_k=top_k,
                scope=scope,
            )
            if scope is not None and scope.source_entry_ids:
                documents = [document for document in documents
                             if self._parse_positive_int(document.entry_id) in scope.entry_ids]
            return documents
        except Exception:
            logger.exception("Repository-backed RAG fallback failed; returning no documents.")
            return []

    @staticmethod
    def _scope_to_where(scope: RetrievalScope | None) -> dict | None:
        if scope is None or scope.is_empty():
            return None
        conditions: list[dict] = []
        if scope.source_entry_id is not None:
            conditions.append({"source_entry_id": scope.source_entry_id})
        elif scope.subject_entry_id is not None:
            conditions.append({"source_entry_id": scope.subject_entry_id})
        elif scope.source_entry_ids:
            conditions.append({"source_entry_id": {"$in": list(scope.source_entry_ids)}})
        if scope.category is not None:
            conditions.append({"category": scope.category})
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}
