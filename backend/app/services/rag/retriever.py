from __future__ import annotations

import logging
from collections import Counter
import heapq
import inspect
from types import SimpleNamespace

from sqlalchemy import and_, or_, select

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import RevisionSubjectLink
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.knowledge_chunk import KnowledgeChunkRepository
from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.bm25_reranker import tokenize_for_bm25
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
        self.session = session
        self.chunk_repository = KnowledgeChunkRepository(session) if session is not None else None
        self.query_rewriter = query_rewriter
        self.reranker = reranker

    def _fresh_session(self):
        session = self.session
        if session is not None and callable(getattr(session, "execute", None)):
            return session
        return None

    @staticmethod
    def _positive_entry_id(value) -> int | None:
        if value is None or isinstance(value, bool) or not isinstance(value, (int, str)):
            return None
        try:
            parsed = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return parsed if parsed >= 1 else None

    async def _fresh_chunk_rows(self, chunk_ids: list[str]) -> dict[str, SimpleNamespace]:
        """Read authoritative chunk + entry columns without the ORM identity map."""
        session = self._fresh_session()
        if session is None or not chunk_ids:
            return {}
        unique_ids = list(dict.fromkeys(str(item) for item in chunk_ids if item))
        if not unique_ids:
            return {}
        snapshots: dict[str, SimpleNamespace] = {}
        for offset in range(0, len(unique_ids), 400):
            batch = unique_ids[offset : offset + 400]
            result = await session.execute(
                select(
                    KnowledgeChunk.chunk_id,
                    KnowledgeChunk.source_entry_id,
                    KnowledgeChunk.revision_id,
                    KnowledgeChunk.title,
                    KnowledgeChunk.category,
                    KnowledgeChunk.content,
                    KnowledgeChunk.source,
                    KnowledgeEntry.published_revision_id,
                    KnowledgeEntry.withdrawn_at,
                )
                .join(KnowledgeEntry, KnowledgeEntry.id == KnowledgeChunk.source_entry_id)
                .where(
                    KnowledgeChunk.chunk_id.in_(batch),
                    KnowledgeChunk.revision_id.is_not(None),
                    KnowledgeEntry.published_revision_id.is_not(None),
                    KnowledgeEntry.withdrawn_at.is_(None),
                    KnowledgeChunk.revision_id == KnowledgeEntry.published_revision_id,
                )
            )
            for row in result.all():
                chunk_id = getattr(row, "chunk_id", None)
                revision_id = getattr(row, "revision_id", None)
                published_revision_id = getattr(row, "published_revision_id", None)
                entry_id = self._positive_entry_id(getattr(row, "source_entry_id", None))
                if (
                    not isinstance(chunk_id, str)
                    or not chunk_id
                    or entry_id is None
                    or not revision_id
                    or isinstance(revision_id, bool)
                    or not published_revision_id
                    or str(published_revision_id) != str(revision_id)
                    or getattr(row, "withdrawn_at", None) is not None
                ):
                    continue
                snapshots[chunk_id] = SimpleNamespace(
                    chunk_id=chunk_id,
                    source_entry_id=entry_id,
                    revision_id=str(revision_id),
                    title=row.title,
                    category=row.category,
                    content=row.content,
                    source=row.source,
                )
        return snapshots

    async def published_vector_documents(
        self, chunk_ids: list[str]
    ) -> dict[str, RetrievedDocument]:
        """Batch-load currently published chunks as fresh authoritative documents."""
        snapshots = await self._fresh_chunk_rows(list(chunk_ids))
        documents: dict[str, RetrievedDocument] = {}
        for chunk_id, chunk in snapshots.items():
            content = "\n".join([chunk.title, chunk.category, chunk.content])
            documents[chunk_id] = RetrievedDocument(
                title=chunk.title,
                content=content,
                snippet=content[:200],
                source=chunk.source,
                score=1.0,
                entry_id=chunk.source_entry_id,
                revision_id=chunk.revision_id,
                chunk_id=chunk.chunk_id,
            )
        return documents

    async def fresh_published_entry_references(
        self, references: list[tuple[int, str]]
    ) -> set[tuple[int, str]] | None:
        """Return published (entry_id, revision_id) pairs from fresh DB columns."""
        session = self._fresh_session()
        if session is None:
            return None
        normalized: set[tuple[int, str]] = set()
        for entry_id, revision_id in references:
            parsed = self._positive_entry_id(entry_id)
            if parsed is None or not revision_id or isinstance(revision_id, bool):
                continue
            normalized.add((parsed, str(revision_id)))
        if not normalized:
            return set()
        entry_ids = {entry_id for entry_id, _ in normalized}
        result = await session.execute(
            select(KnowledgeEntry.id, KnowledgeEntry.published_revision_id).where(
                KnowledgeEntry.id.in_(entry_ids),
                KnowledgeEntry.published_revision_id.is_not(None),
                KnowledgeEntry.withdrawn_at.is_(None),
            )
        )
        current = {
            (int(entry_id), str(revision_id))
            for entry_id, revision_id in result.all()
            if entry_id is not None and revision_id
        }
        return {reference for reference in normalized if reference in current}

    async def _current_published_chunk(self, chunk_id: str) -> KnowledgeChunk | SimpleNamespace | None:
        """Return the chunk only when it belongs to the live published revision.

        Vector stores can outlive a publication: a chunk id may still point at a
        draft or withdrawn revision. The repository check must therefore verify
        both the chunk's revision and the owning entry's publication state.
        """
        if not chunk_id:
            return None
        if self._fresh_session() is not None:
            snapshots = await self._fresh_chunk_rows([str(chunk_id)])
            return snapshots.get(str(chunk_id))
        if self.chunk_repository is None:
            return None
        try:
            chunk = await self.chunk_repository.get(chunk_id)
        except Exception:
            logger.exception("Could not read knowledge chunk %s for vector validation.", chunk_id)
            return None
        if chunk is None:
            return None
        chunk_key = getattr(chunk, "chunk_id", None)
        if chunk_key is not None and str(chunk_key) != str(chunk_id):
            return None
        revision_id = getattr(chunk, "revision_id", None)
        if not revision_id or isinstance(revision_id, bool):
            return None
        source_entry_id = self._positive_entry_id(getattr(chunk, "source_entry_id", None))
        if source_entry_id is None:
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

    async def _fresh_search_entries(
        self,
        normalized: str,
        limit: int,
        *,
        knowledge_id: int | None,
        subject_entry_id: int | None,
        category: str | None,
        after_id: int | None = None,
    ):
        session = self._fresh_session()
        if session is None:
            search = self.knowledge_repository.search
            parameters = inspect.signature(search).parameters
            kwargs = {
                "limit": limit,
                "knowledge_id": knowledge_id,
                "category": category,
            }
            if "subject_entry_id" in parameters:
                kwargs["subject_entry_id"] = subject_entry_id
            return await search(normalized, **kwargs)
        statement = select(
            KnowledgeEntry.id,
            KnowledgeEntry.title,
            KnowledgeEntry.content,
            KnowledgeEntry.aliases,
            KnowledgeEntry.source,
            KnowledgeEntry.published_revision_id,
        ).where(
            KnowledgeEntry.published_revision_id.is_not(None),
            KnowledgeEntry.withdrawn_at.is_(None),
        )
        if after_id is not None:
            statement = statement.where(KnowledgeEntry.id > after_id)
        if knowledge_id is not None:
            statement = statement.where(KnowledgeEntry.id == knowledge_id)
            if category is not None:
                statement = statement.where(KnowledgeEntry.category == category)
        else:
            if subject_entry_id is None:
                pattern = f"%{normalized}%"
                statement = statement.where(
                    or_(
                        KnowledgeEntry.title.ilike(pattern),
                        KnowledgeEntry.content.ilike(pattern),
                        KnowledgeEntry.aliases.ilike(pattern),
                    )
                )
            # The revision-subject relation already bounds this fallback to
            # published material about the selected subject. A whole spoken
            # question is almost never a substring of the article; applying
            # that predicate here makes the subject scope return nothing.
            if category is not None:
                statement = statement.where(KnowledgeEntry.category == category)
            if subject_entry_id is not None:
                statement = statement.outerjoin(
                    RevisionSubjectLink,
                    and_(
                        RevisionSubjectLink.revision_id == KnowledgeEntry.published_revision_id,
                        RevisionSubjectLink.subject_entry_id == subject_entry_id,
                    ),
                ).where(
                    or_(KnowledgeEntry.id == subject_entry_id, RevisionSubjectLink.id.is_not(None))
                )
        result = await session.execute(statement.order_by(KnowledgeEntry.id).limit(limit))
        return [
            SimpleNamespace(
                id=row.id,
                title=row.title,
                content=row.content,
                aliases=row.aliases or "",
                source=row.source,
                published_revision_id=row.published_revision_id,
            )
            for row in result.all()
        ]

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        normalized = normalized_query or self.query_rewriter.rewrite(query)
        candidate_limit = max(top_k * 4, 10)
        subject_scope = scope is not None and scope.subject_entry_id is not None
        query_tokens = Counter(tokenize_for_bm25(normalized)) if subject_scope else Counter(
            token for token in normalized.split(" ") if token
        )
        if scope and scope.source_entry_ids:
            candidates = []
            for entry_id in scope.source_entry_ids:
                candidates.extend(await self._fresh_search_entries(
                    normalized, 1, knowledge_id=entry_id, category=scope.category,
                    subject_entry_id=None,
                ))
        elif subject_scope and self._fresh_session() is not None:
            # Page through the entire published subject relation, keeping only
            # the best bounded window for the reranker. Limiting by ID before
            # scoring permanently excludes a relevant late-published entry.
            best: list[tuple[int, int, object]] = []
            after_id = None
            while True:
                page = await self._fresh_search_entries(
                    normalized, candidate_limit, knowledge_id=None,
                    subject_entry_id=scope.subject_entry_id, category=scope.category,
                    after_id=after_id,
                )
                if not page:
                    break
                for entry in page:
                    terms = Counter(tokenize_for_bm25(f"{entry.title} {entry.content} {entry.aliases}"))
                    score = sum(min(terms[token], count) for token, count in query_tokens.items())
                    candidate = (score, -entry.id, entry)
                    if len(best) < candidate_limit:
                        heapq.heappush(best, candidate)
                    elif candidate[:2] > best[0][:2]:
                        heapq.heapreplace(best, candidate)
                after_id = page[-1].id
                if len(page) < candidate_limit:
                    break
            candidates = [entry for _score, _id, entry in sorted(best, key=lambda item: item[:2], reverse=True)]
        else:
            candidates = await self._fresh_search_entries(
                normalized,
                candidate_limit,
                knowledge_id=scope.source_entry_id if scope else None,
                subject_entry_id=scope.subject_entry_id if scope else None,
                category=scope.category if scope else None,
            )

        documents: list[RetrievedDocument] = []

        for entry in candidates:
            haystack = f"{entry.title} {entry.content} {entry.aliases}"
            if scope is not None and scope.subject_entry_id is not None:
                terms = Counter(tokenize_for_bm25(haystack))
                score = sum(min(terms[token], count) for token, count in query_tokens.items())
            else:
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

        if scope is not None and scope.subject_entry_id is not None:
            documents.sort(key=lambda document: document.score, reverse=True)
        ranked = self.reranker.rerank(query, documents, top_k=top_k)
        return [item.document for item in ranked]
