from __future__ import annotations

import logging
from time import perf_counter

from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.embedder import BaseEmbedder
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.reranker_gate import RerankerGate
from app.services.rag.vector_store import BaseVectorStore

logger = logging.getLogger(__name__)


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

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        self.last_embedding_ms = 0.0
        self.last_vector_query_ms = 0.0
        self.last_rerank_ms = 0.0
        self.last_reranker_mode = "not_run"
        normalized = normalized_query or self.query_rewriter.rewrite(query)
        try:
            if self.vector_store.count() == 0:
                return await self._fallback_or_empty(query, normalized, top_k, scope, "empty_collection")

            embedding_started_at = perf_counter()
            query_embedding = self.embedder.embed(normalized)
            self.last_embedding_ms = (perf_counter() - embedding_started_at) * 1000

            query_started_at = perf_counter()
            candidates = self.vector_store.query(
                query_embedding,
                top_k=self.candidate_k,
                where=self._scope_to_where(scope),
            )
            self.last_vector_query_ms = (perf_counter() - query_started_at) * 1000
        except Exception:
            logger.exception("Vector retrieval failed; falling back to repository-backed RAG.")
            return await self._fallback_or_empty(query, normalized, top_k, scope, "vector_error")

        if not candidates:
            return await self._fallback_or_empty(query, normalized, top_k, scope, "no_candidates")

        parsed_candidates = []
        authoritative_documents: list[RetrievedDocument] = []
        stale_candidates: list[tuple[object, RetrievedDocument]] = []
        for result in candidates:
            validator = getattr(self.fallback, "is_current_vector_result", None)
            if validator is not None:
                try:
                    is_current = await validator(result.id, result.document)
                except Exception:
                    logger.exception("Could not validate vector result against current knowledge chunks.")
                    continue
                if not is_current:
                    # A stale vector record may still be loadable as the
                    # current chunk. Only keep that replacement when the
                    # visibility service can prove it is published; without
                    # visibility an unverified replacement must not reach the
                    # LLM, so retrieval falls back to the repository instead.
                    if self.visibility is not None:
                        replacement = getattr(self.fallback, "current_vector_document", None)
                        if replacement is not None:
                            try:
                                current = await replacement(result.id)
                            except Exception:
                                logger.exception(
                                    "Could not load the current document for a stale vector result."
                                )
                                current = None
                            if current is not None:
                                stale_candidates.append((result, current))
                    continue
                if self.visibility is None:
                    # A boolean validator proves publication/content equality,
                    # but not that vector metadata still names the same entry
                    # and revision. Require the repository's authoritative
                    # document so stale identity metadata cannot bypass scope.
                    current_loader = getattr(self.fallback, "current_vector_document", None)
                    if current_loader is None:
                        continue
                    try:
                        current = await current_loader(result.id)
                    except Exception:
                        logger.exception("Could not load the authoritative current vector document.")
                        continue
                    if not self._matches_authoritative_identity(result, current):
                        continue
                    if not self._matches_scope(current, scope, None):
                        continue
                    current.score = result.score
                    authoritative_documents.append(current)
                    continue
            elif self.visibility is None:
                # Neither the repository nor the visibility service can prove
                # that this vector record is still published. Fail closed and
                # let the published-only fallback handle the query.
                logger.warning(
                    "Cannot verify vector result %s as published because no visibility service "
                    "or current-chunk validator is available; using fallback.",
                    result.id,
                )
                continue
            raw_id = result.metadata.get("source_entry_id")
            if raw_id is not None and (isinstance(raw_id, bool) or not isinstance(raw_id, (int, str))):
                continue
            try:
                entry_id = int(raw_id) if raw_id is not None else None
            except (ValueError, TypeError, OverflowError):
                continue
            if entry_id is not None and entry_id < 1:
                continue
            parsed_candidates.append((result, entry_id))
        candidate_references = [
            (result.id, entry_id, str(result.metadata["revision_id"]))
            for result, entry_id in parsed_candidates
            if entry_id is not None and result.metadata.get("revision_id")
        ]
        replacement_references = [
            reference
            for _, replacement in stale_candidates
            if (reference := self._replacement_reference(replacement)) is not None
        ]
        references = candidate_references + replacement_references
        visible = await self.visibility.get_published_chunks(references) if self.visibility is not None else {}

        # A stale vector record may have been remapped to a different entry or
        # category, so the replacement must be checked against the live scope
        # and the current publication before it can reach the LLM.
        replacement_documents: list[RetrievedDocument] = []
        for original, replacement in stale_candidates:
            if self.visibility is None:
                continue
            if not replacement.chunk_id or replacement.chunk_id != original.id:
                continue
            reference = self._replacement_reference(replacement)
            chunk = visible.get(reference) if self.visibility is not None and reference is not None else None
            if self.visibility is not None and chunk is None:
                continue
            if not self._matches_scope(replacement, scope, chunk):
                continue
            if chunk is not None:
                content = "\n".join([chunk.title, chunk.category, chunk.content])
                replacement = RetrievedDocument(
                    title=chunk.title,
                    content=content,
                    snippet=content[:200],
                    source=chunk.source,
                    score=replacement.score,
                    entry_id=int(chunk.source_entry_id),
                    revision_id=str(chunk.revision_id) if chunk.revision_id else None,
                    chunk_id=chunk.chunk_id,
                )
            replacement_documents.append(replacement)

        documents: list[RetrievedDocument] = authoritative_documents + replacement_documents
        for result, entry_id in parsed_candidates:
            meta = result.metadata
            revision_id = meta.get("revision_id")
            if meta.get("chunk_id") and meta["chunk_id"] != result.id:
                continue
            if self.visibility is not None and (
                entry_id is None or not revision_id or (result.id, int(entry_id), str(revision_id)) not in visible
            ):
                continue
            chunk = visible.get((result.id, int(entry_id), str(revision_id))) if self.visibility is not None else None
            if chunk is not None and scope is not None:
                if scope.source_entry_id is not None and chunk.source_entry_id != scope.source_entry_id:
                    continue
                if scope.category is not None and chunk.category != scope.category:
                    continue
            if chunk is None and scope is not None:
                # No live chunk to check against (visibility disabled), so use
                # the vector metadata. Stale or missing metadata must not leak
                # a document from another entry or category.
                if scope.source_entry_id is not None and entry_id != scope.source_entry_id:
                    continue
                if scope.category is not None and meta.get("category") != scope.category:
                    continue
            content = "\n".join([chunk.title, chunk.category, chunk.content]) if chunk is not None else result.document
            documents.append(
                RetrievedDocument(
                    title=chunk.title if chunk is not None else meta.get("title", ""),
                    content=content,
                    snippet=content[:200],
                    source=chunk.source if chunk is not None else meta.get("source", ""),
                    score=result.score,
                    entry_id=int(entry_id) if entry_id is not None else None,
                    revision_id=str(revision_id) if revision_id else None,
                    chunk_id=result.id if meta.get("chunk_id") == result.id else None,
                )
            )

        # When the vector metadata is from an older index, the live database
        # remains authoritative. Supplement validated vector hits with the
        # repository result so a replacement revision is returned even when
        # the test/legacy vector record has no revision metadata.
        validator = getattr(self.fallback, "is_current_vector_result", None)
        if validator is not None and self.fallback is not None:
            try:
                current_documents = await self.fallback.retrieve(
                    query,
                    normalized_query=normalized,
                    top_k=max(top_k * 4, 10),
                    scope=scope,
                )
                known = {(doc.title, doc.content, doc.source) for doc in documents}
                documents.extend(
                    doc for doc in current_documents
                    if (doc.title, doc.content, doc.source) not in known
                )
            except Exception:
                logger.exception("Current-knowledge retrieval failed; using validated vector results only.")

        if not documents:
            return await self._fallback_or_empty(query, normalized, top_k, scope, "no_published_vectors")
        if self.visibility is not None and len(documents) < top_k and self.fallback is not None:
            fallback_documents = await self.fallback.retrieve(
                query,
                normalized_query=normalized,
                top_k=top_k,
                scope=scope,
            )
            known = {(doc.entry_id, doc.revision_id) for doc in documents}
            documents.extend(
                doc for doc in fallback_documents
                if (doc.entry_id, doc.revision_id) not in known
            )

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

    @staticmethod
    def _replacement_reference(document: RetrievedDocument) -> tuple[str, int, str] | None:
        if (
            not document.chunk_id
            or document.entry_id is None
            or not document.revision_id
        ):
            return None
        try:
            entry_id = int(document.entry_id)
        except (TypeError, ValueError, OverflowError):
            return None
        if entry_id < 1:
            return None
        return (str(document.chunk_id), entry_id, str(document.revision_id))

    @staticmethod
    def _replacement_category(document: RetrievedDocument) -> str | None:
        # current_vector_document() formats content as title\ncategory\ncontent.
        parts = document.content.split("\n", 2)
        return parts[1] if len(parts) >= 2 else None

    @classmethod
    def _matches_authoritative_identity(cls, result, document: RetrievedDocument | None) -> bool:
        """Require vector metadata and repository identity to agree exactly."""
        if document is None or document.chunk_id != result.id or document.content != result.document:
            return False
        metadata_chunk_id = result.metadata.get("chunk_id")
        if metadata_chunk_id is not None and str(metadata_chunk_id) != str(result.id):
            return False
        raw_entry_id = result.metadata.get("source_entry_id")
        raw_revision_id = result.metadata.get("revision_id")
        if (
            isinstance(raw_entry_id, bool)
            or not isinstance(raw_entry_id, (int, str))
            or not raw_revision_id
            or document.entry_id is None
            or not document.revision_id
        ):
            return False
        try:
            return (
                int(raw_entry_id) == int(document.entry_id)
                and str(raw_revision_id) == str(document.revision_id)
            )
        except (TypeError, ValueError, OverflowError):
            return False

    @classmethod
    def _matches_scope(cls, document: RetrievedDocument, scope: RetrievalScope | None, chunk) -> bool:
        if scope is None or scope.is_empty():
            return True
        if scope.source_entry_id is not None:
            entry_id = chunk.source_entry_id if chunk is not None else document.entry_id
            try:
                entry_id = int(entry_id)
            except (TypeError, ValueError, OverflowError):
                return False
            if entry_id != scope.source_entry_id:
                return False
        if scope.category is not None:
            category = chunk.category if chunk is not None else cls._replacement_category(document)
            if category != scope.category:
                return False
        return True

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
        return await self.fallback.retrieve(
            query,
            normalized_query=normalized_query,
            top_k=top_k,
            scope=scope,
        )

    @staticmethod
    def _scope_to_where(scope: RetrievalScope | None) -> dict | None:
        if scope is None or scope.is_empty():
            return None
        conditions: list[dict] = []
        if scope.source_entry_id is not None:
            conditions.append({"source_entry_id": scope.source_entry_id})
        if scope.category is not None:
            conditions.append({"category": scope.category})
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}
