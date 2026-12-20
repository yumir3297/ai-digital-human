from __future__ import annotations

import logging
import json
from time import perf_counter

from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.embedder import BaseEmbedder
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import RerankResult, Reranker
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
        self.reranker_mode = "resilient"
        self.reranker_gate = reranker_gate or RerankerGate()
        self.visibility = visibility
        self.last_mode = "not_run"
        self.last_embedding_ms = 0.0
        self.last_vector_query_ms = 0.0
        self.last_rerank_ms = 0.0
        self.last_reranker_mode = "not_run"
        self.last_fallback_used = False
        self.last_fallback_reason = None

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
        self.last_fallback_used = False
        self.last_fallback_reason = None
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

        references = [
            (int(result.metadata["source_entry_id"]), str(result.metadata["revision_id"]))
            for result in candidates
            if result.metadata.get("source_entry_id") is not None
            and result.metadata.get("revision_id")
        ]
        visible = await self.visibility.filter_published(references) if self.visibility is not None else set(references)
        documents: list[RetrievedDocument] = []
        for result in candidates:
            meta = result.metadata
            if (
                scope is not None
                and scope.reject_cross_scope
                and scope.subject_entry_id is not None
                and not self._matches_subject(meta, scope.subject_entry_id)
            ):
                continue
            entry_id = meta.get("source_entry_id")
            revision_id = meta.get("revision_id")
            if self.visibility is not None and (
                entry_id is None or not revision_id or (int(entry_id), str(revision_id)) not in visible
            ):
                continue
            documents.append(
                RetrievedDocument(
                    title=meta.get("title", ""),
                    content=result.document,
                    snippet=result.document[:200],
                    source=meta.get("source", ""),
                    score=result.score,
                    entry_id=int(entry_id) if entry_id is not None else None,
                    revision_id=str(revision_id) if revision_id else None,
                )
            )

        if self.visibility is not None and not documents:
            return await self._fallback_or_empty(query, normalized, top_k, scope, "no_published_vectors")
        if (
            self.fallback is not None
            and len(documents) < top_k
            and (self.visibility is not None or (scope is not None and scope.subject_entry_id is not None))
        ):
            self.last_fallback_used = True
            self.last_fallback_reason = "scope_or_visibility_gap"
            fallback_documents = await self.fallback.retrieve(
                query,
                normalized_query=normalized,
                top_k=top_k,
                scope=scope,
            )
            for name in ("last_repository_query_ms", "last_rerank_ms", "last_reranker_mode"):
                if hasattr(self.fallback, name):
                    setattr(self, name, getattr(self.fallback, name))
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
        if self.reranker_mode == "stable_order":
            ranked = [
                RerankResult(document=document, score=document.score)
                for document in documents[:top_k]
            ]
            self.last_reranker_mode = "stable_order_policy"
        elif not decision.should_rerank:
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

        self.last_mode = "vector+fallback" if self.last_fallback_used else "vector"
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

    async def _fallback_or_empty(
        self,
        query: str,
        normalized_query: str,
        top_k: int,
        scope: RetrievalScope | None,
        reason: str,
    ) -> list[RetrievedDocument]:
        self.last_mode = f"fallback:{reason}"
        self.last_fallback_used = True
        self.last_fallback_reason = reason
        logger.warning("Vector RAG unavailable (%s); using repository-backed fallback.", reason)
        if self.fallback is None:
            return []
        documents = await self.fallback.retrieve(
            query,
            normalized_query=normalized_query,
            top_k=top_k,
            scope=scope,
        )
        for name in ("last_repository_query_ms", "last_rerank_ms", "last_reranker_mode"):
            if hasattr(self.fallback, name):
                setattr(self, name, getattr(self.fallback, name))
        return documents

    @staticmethod
    def _scope_to_where(scope: RetrievalScope | None) -> dict | None:
        if scope is None or scope.is_empty():
            return None
        conditions: list[dict] = []
        if scope.source_entry_id is not None:
            conditions.append({"source_entry_id": scope.source_entry_id})
        if scope.category is not None:
            conditions.append({"category": scope.category})
        if not conditions:
            # Subject links are JSON metadata today; retrieve candidates and apply
            # the exact subject predicate after visibility validation below.
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}

    @staticmethod
    def _matches_subject(metadata: dict, subject_entry_id: int) -> bool:
        if metadata.get("source_entry_id") == subject_entry_id:
            return True
        raw = metadata.get("subject_entry_ids")
        if isinstance(raw, list):
            return subject_entry_id in raw
        if isinstance(raw, str):
            try:
                return subject_entry_id in json.loads(raw)
            except (TypeError, ValueError):
                return False
        return False
