from __future__ import annotations

from collections import Counter
from time import perf_counter

from app.repositories.knowledge import KnowledgeRepository
from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import RerankResult, Reranker


class RepositoryBackedRAGService(BaseRAGService):
    def __init__(
        self,
        knowledge_repository: KnowledgeRepository,
        query_rewriter: QueryRewriter,
        reranker: Reranker,
    ) -> None:
        self.knowledge_repository = knowledge_repository
        self.query_rewriter = query_rewriter
        self.reranker = reranker
        self.candidate_k = 20
        self.reranker_mode = "resilient"
        self.last_mode = "not_run"
        self.last_embedding_ms = 0.0
        self.last_vector_query_ms = 0.0
        self.last_repository_query_ms = 0.0
        self.last_rerank_ms = 0.0
        self.last_reranker_mode = "not_run"
        self.fallback_mode = False
        self.fallback_reason = None
        self.last_fallback_used = False
        self.last_fallback_reason = None

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        self.last_mode = "repository"
        self.last_embedding_ms = 0.0
        self.last_vector_query_ms = 0.0
        self.last_repository_query_ms = 0.0
        self.last_reranker_mode = "not_run"
        self.last_rerank_ms = 0.0
        self.last_fallback_used = bool(self.fallback_mode)
        self.last_fallback_reason = self.fallback_reason if self.fallback_mode else None
        normalized = normalized_query or self.query_rewriter.rewrite(query)
        search_options = {
            "limit": max(top_k * 4, self.candidate_k, 10),
            "knowledge_id": scope.source_entry_id if scope else None,
            "category": scope.category if scope else None,
        }
        if scope is not None and scope.reject_cross_scope and scope.subject_entry_id is not None:
            search_options["subject_entry_id"] = scope.subject_entry_id
        search_started_at = perf_counter()
        candidates = await self.knowledge_repository.search(normalized, **search_options)
        self.last_repository_query_ms = (perf_counter() - search_started_at) * 1000

        documents: list[RetrievedDocument] = []
        query_tokens = Counter(token for token in normalized.split(" ") if token)

        for entry in candidates:
            haystack = f"{entry.title} {entry.content} {entry.aliases}"
            score = sum(haystack.count(token) for token in query_tokens)
            documents.append(
                RetrievedDocument(
                    title=entry.title,
                    content=entry.content,
                    snippet=entry.content[:160],
                    source=entry.source,
                    score=float(score),
                    entry_id=getattr(entry, "id", None),
                    revision_id=getattr(entry, "published_revision_id", None),
                )
            )

        rerank_started_at = perf_counter()
        if self.reranker_mode == "stable_order":
            ranked = [
                RerankResult(document=document, score=document.score)
                for document in documents[:top_k]
            ]
            self.last_reranker_mode = "stable_order_policy"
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
                ranked = Reranker().rerank(query, documents, top_k=top_k)
                self.last_reranker_mode = "stable_order_fallback"
        self.last_rerank_ms = (perf_counter() - rerank_started_at) * 1000
        return [item.document for item in ranked]
