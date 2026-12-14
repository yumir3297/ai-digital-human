from __future__ import annotations

import logging
from collections import Counter

from app.models.knowledge_chunk import KnowledgeChunk
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.knowledge_chunk import KnowledgeChunkRepository
from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker

logger = logging.getLogger(__name__)


class RepositoryBackedRAGService(BaseRAGService):
    def __init__(
        self,
        knowledge_repository: KnowledgeRepository,
        query_rewriter: QueryRewriter,
        reranker: Reranker,
    ) -> None:
        self.knowledge_repository = knowledge_repository
        session = getattr(knowledge_repository, "session", None)
        self.chunk_repository = KnowledgeChunkRepository(session) if session is not None else None
        self.query_rewriter = query_rewriter
        self.reranker = reranker

    async def _current_published_chunk(self, chunk_id: str) -> KnowledgeChunk | None:
        """Return the chunk only when it belongs to the live published revision.

        Vector stores can outlive a publication: a chunk id may still point at a
        draft or withdrawn revision. The repository check must therefore verify
        both the chunk's revision and the owning entry's publication state.
        """
        if self.chunk_repository is None or not chunk_id:
            return None
        try:
            chunk = await self.chunk_repository.get(chunk_id)
        except Exception:
            logger.exception("Could not read knowledge chunk %s for vector validation.", chunk_id)
            return None
        if chunk is None:
            return None
        revision_id = getattr(chunk, "revision_id", None)
        source_entry_id = getattr(chunk, "source_entry_id", None)
        if not revision_id or source_entry_id is None:
            return None
        entry_loader = getattr(self.knowledge_repository, "get", None)
        if entry_loader is None:
            return None
        try:
            entry = await entry_loader(source_entry_id)
        except Exception:
            logger.exception(
                "Could not read knowledge entry %s for vector validation.",
                source_entry_id,
            )
            return None
        if entry is None or getattr(entry, "withdrawn_at", None) is not None:
            return None
        published_revision_id = getattr(entry, "published_revision_id", None)
        if not published_revision_id or str(published_revision_id) != str(revision_id):
            return None
        return chunk

    async def is_current_vector_result(self, chunk_id: str, document: str) -> bool:
        chunk = await self._current_published_chunk(chunk_id)
        if chunk is None:
            return False
        current_document = "\n".join([chunk.title, chunk.category, chunk.content])
        return document == current_document

    async def current_vector_document(self, chunk_id: str) -> RetrievedDocument | None:
        chunk = await self._current_published_chunk(chunk_id)
        if chunk is None:
            return None
        content = "\n".join([chunk.title, chunk.category, chunk.content])
        return RetrievedDocument(
            title=chunk.title,
            content=content,
            snippet=content[:200],
            source=chunk.source,
            score=1.0,
            entry_id=chunk.source_entry_id,
            revision_id=chunk.revision_id,
            chunk_id=chunk.chunk_id,
        )

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        normalized = normalized_query or self.query_rewriter.rewrite(query)
        candidates = await self.knowledge_repository.search(
            normalized,
            limit=max(top_k * 4, 10),
            knowledge_id=scope.source_entry_id if scope else None,
            category=scope.category if scope else None,
        )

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

        ranked = self.reranker.rerank(query, documents, top_k=top_k)
        return [item.document for item in ranked]
