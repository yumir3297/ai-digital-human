from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge import KnowledgeRepository
from app.services.rag.base import RetrievedDocument
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService

TITLE = "灵山胜境"
CATEGORY = "景点信息"
CONTENT = "灵山胜境官方介绍。"


def _document(title: str = TITLE, category: str = CATEGORY, content: str = CONTENT) -> str:
    return "\n".join([title, category, content])


def _revision(revision_id: str, entry_id: int, content: str = CONTENT) -> KnowledgeRevision:
    return KnowledgeRevision(
        id=revision_id,
        knowledge_entry_id=entry_id,
        title=TITLE,
        category=CATEGORY,
        content=content,
        source="manual",
        aliases="",
    )


def _entry(
    entry_id: int,
    *,
    published_revision_id: str | None,
    withdrawn_at: datetime | None = None,
) -> KnowledgeEntry:
    return KnowledgeEntry(
        id=entry_id,
        title=TITLE,
        category=CATEGORY,
        content=CONTENT,
        source="manual",
        aliases="",
        published_revision_id=published_revision_id,
        withdrawn_at=withdrawn_at,
    )


def _chunk(chunk_id: str, entry_id: int, revision_id: str | None) -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_id=chunk_id,
        source_entry_id=entry_id,
        revision_id=revision_id,
        chunk_index=0,
        title=TITLE,
        category=CATEGORY,
        content=CONTENT,
        source="manual",
    )


def test_repository_current_vector_validation_requires_published_and_not_withdrawn() -> None:
    async def scenario() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            for table in (
                KnowledgeRevision.__table__,
                KnowledgeEntry.__table__,
                KnowledgeChunk.__table__,
            ):
                await connection.run_sync(table.create)

        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with session_factory() as session:
                session.add_all(
                    [
                        _revision("rev-published-1", 1),
                        _revision("rev-draft-1", 1, content="尚未发布的草稿内容。"),
                        _revision("rev-stale-1", 1, content="旧修订内容。"),
                        _revision("rev-published-2", 2),
                        _entry(1, published_revision_id="rev-published-1"),
                        _entry(
                            2,
                            published_revision_id="rev-published-2",
                            withdrawn_at=datetime(2024, 1, 1, tzinfo=UTC),
                        ),
                        _chunk("chunk-published", 1, "rev-published-1"),
                        _chunk("chunk-draft", 1, "rev-draft-1"),
                        _chunk("chunk-stale", 1, "rev-stale-1"),
                        _chunk("chunk-withdrawn-entry", 2, "rev-published-2"),
                        _chunk("chunk-no-revision", 1, None),
                    ]
                )
                await session.flush()

                service = RepositoryBackedRAGService(
                    knowledge_repository=KnowledgeRepository(session),
                    query_rewriter=QueryRewriter(),
                    reranker=Reranker(),
                )

                assert await service.is_current_vector_result("chunk-published", _document())
                assert not await service.is_current_vector_result("chunk-draft", _document())
                assert not await service.is_current_vector_result("chunk-stale", _document())
                assert not await service.is_current_vector_result("chunk-withdrawn-entry", _document())
                assert not await service.is_current_vector_result("chunk-no-revision", _document())
                assert not await service.is_current_vector_result("chunk-missing", _document())
                assert not await service.is_current_vector_result(
                    "chunk-published", _document(content="内容已被改写。")
                )

                current = await service.current_vector_document("chunk-published")
                assert isinstance(current, RetrievedDocument)
                assert current.title == TITLE
                assert current.content == _document()
                assert current.entry_id == 1
                assert current.revision_id == "rev-published-1"
                assert current.chunk_id == "chunk-published"

                assert await service.current_vector_document("chunk-draft") is None
                assert await service.current_vector_document("chunk-stale") is None
                assert await service.current_vector_document("chunk-withdrawn-entry") is None
                assert await service.current_vector_document("chunk-no-revision") is None
                assert await service.current_vector_document("chunk-missing") is None
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_repository_current_vector_validation_without_session_fails_closed() -> None:
    service = RepositoryBackedRAGService(
        knowledge_repository=SimpleNamespace(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
    )

    async def scenario() -> None:
        assert not await service.is_current_vector_result("chunk-published", _document())
        assert await service.current_vector_document("chunk-published") is None

    asyncio.run(scenario())
