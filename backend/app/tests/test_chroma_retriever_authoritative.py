from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_generation import KnowledgeGeneration
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge import KnowledgeRepository
from app.services.knowledge.visibility import VisibilityService
from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService
from app.services.rag.vector_store import ChromaVectorStore, VectorSearchResult
from app.tests.async_db import open_test_session


class FakeEmbedder:
    model_name = "fake"

    def embed(self, text: str) -> list[float]:
        return [1.0]

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] for _ in texts]


class FakeVectorStore:
    collection_name = "fake"

    def __init__(self, results: list[VectorSearchResult]) -> None:
        self.results = results
        self.last_where = None

    def count(self) -> int:
        return len(self.results)

    def query(self, query_embedding, top_k, where=None):
        del query_embedding
        self.last_where = where
        return list(self.results[:top_k])


class FakeVisibility:
    def __init__(self, chunks: dict[tuple[str, int, str], object]) -> None:
        self.chunks = chunks

    async def get_published_chunks(self, references):
        return {reference: self.chunks[reference] for reference in references if reference in self.chunks}


class ExplodingVisibility:
    async def get_published_chunks(self, references):
        del references
        raise RuntimeError("visibility unavailable")


class RecordingFallback(BaseRAGService):
    def __init__(self, documents: list[RetrievedDocument]) -> None:
        self.documents = documents
        self.calls: list[tuple[str, str | None, int, RetrievalScope | None]] = []

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        self.calls.append((query, normalized_query, top_k, scope))
        return list(self.documents)


def _vector_result(
    chunk_id: str,
    entry_id: int,
    revision_id: str,
    *,
    category: str = "景点信息",
    title: str = "向量旧标题",
    document: str = "向量旧正文",
    score: float = 0.8,
) -> VectorSearchResult:
    return VectorSearchResult(
        id=chunk_id,
        document=document,
        metadata={
            "title": title,
            "source": "vector",
            "chunk_id": chunk_id,
            "source_entry_id": entry_id,
            "revision_id": revision_id,
            "category": category,
        },
        score=score,
    )


def _service(
    results: list[VectorSearchResult],
    *,
    visibility=None,
    fallback: BaseRAGService | None = None,
) -> VectorBackedRAGService:
    return VectorBackedRAGService(
        vector_store=FakeVectorStore(results),
        embedder=FakeEmbedder(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
        fallback=fallback,
        visibility=visibility,
    )


def _revision(
    revision_id: str,
    entry_id: int,
    *,
    title: str,
    category: str,
    content: str,
) -> KnowledgeRevision:
    return KnowledgeRevision(
        id=revision_id,
        knowledge_entry_id=entry_id,
        title=title,
        category=category,
        content=content,
        source="manual",
        aliases="",
    )


def _entry(
    entry_id: int,
    *,
    title: str,
    category: str,
    content: str,
    published_revision_id: str | None,
    withdrawn_at: datetime | None = None,
) -> KnowledgeEntry:
    return KnowledgeEntry(
        id=entry_id,
        title=title,
        category=category,
        content=content,
        source="manual",
        aliases="",
        published_revision_id=published_revision_id,
        withdrawn_at=withdrawn_at,
    )


def _chunk(
    chunk_id: str,
    entry_id: int,
    revision_id: str | None,
    *,
    title: str,
    category: str,
    content: str,
) -> KnowledgeChunk:
    return KnowledgeChunk(
        chunk_id=chunk_id,
        source_entry_id=entry_id,
        revision_id=revision_id,
        chunk_index=0,
        title=title,
        category=category,
        content=content,
        source="manual",
    )


async def _seed_authoritative_dataset(session) -> None:
    session.add_all(
        [
            _revision("rev-1", 1, title="灵山胜境", category="景点信息", content="灵山已发布内容。"),
            _revision("rev-2", 2, title="鼋头渚", category="景点信息", content="鼋头渚已发布内容。"),
            _revision("rev-3", 3, title="灵山历史", category="历史沿革", content="灵山历史已发布内容。"),
            _revision("rev-draft", 1, title="灵山胜境", category="景点信息", content="尚未发布的草稿内容。"),
            _revision("rev-4", 4, title="撤回景点", category="景点信息", content="已经撤回的内容。"),
            _entry(1, title="灵山胜境", category="景点信息", content="灵山已发布内容。", published_revision_id="rev-1"),
            _entry(2, title="鼋头渚", category="景点信息", content="鼋头渚已发布内容。", published_revision_id="rev-2"),
            _entry(3, title="灵山历史", category="历史沿革", content="灵山历史已发布内容。", published_revision_id="rev-3"),
            _entry(
                4,
                title="撤回景点",
                category="景点信息",
                content="已经撤回的内容。",
                published_revision_id="rev-4",
                withdrawn_at=datetime(2025, 1, 1, tzinfo=UTC),
            ),
            _chunk("chunk-1", 1, "rev-1", title="灵山胜境", category="景点信息", content="灵山已发布内容。"),
            _chunk("chunk-2", 2, "rev-2", title="鼋头渚", category="景点信息", content="鼋头渚已发布内容。"),
            _chunk("chunk-3", 3, "rev-3", title="灵山历史", category="历史沿革", content="灵山历史已发布内容。"),
            _chunk("chunk-draft", 1, "rev-draft", title="灵山胜境", category="景点信息", content="尚未发布的草稿内容。"),
            _chunk("chunk-4", 4, "rev-4", title="撤回景点", category="景点信息", content="已经撤回的内容。"),
        ]
    )
    await session.commit()


def test_real_visibility_publishes_only_matching_entry_category_revision_and_chunk(tmp_path) -> None:
    async def scenario() -> None:
        engine, setup_session = await open_test_session(str(tmp_path / "authoritative.db"))
        try:
            await _seed_authoritative_dataset(setup_session)
            await setup_session.close()
            session = async_sessionmaker(engine, expire_on_commit=False)()
            try:
                visibility = VisibilityService(session)
                candidate = _vector_result(
                    "chunk-1",
                    1,
                    "rev-1",
                    category="伪造分类",
                    title="伪造标题",
                    document="伪造正文",
                )
                service = _service([candidate], visibility=visibility)
                documents = await service.retrieve(
                    "灵山",
                    normalized_query="灵山",
                    top_k=5,
                    scope=RetrievalScope(source_entry_id=1, category="景点信息"),
                )
                assert len(documents) == 1
                assert documents[0].title == "灵山胜境"
                assert documents[0].content == "灵山胜境\n景点信息\n灵山已发布内容。"
                assert documents[0].entry_id == 1
                assert documents[0].revision_id == "rev-1"
                assert documents[0].chunk_id == "chunk-1"

                # Another attraction and another category must not leak.
                for scope in (
                    RetrievalScope(source_entry_id=2),
                    RetrievalScope(source_entry_id=1, category="历史沿革"),
                    RetrievalScope(category="历史沿革"),
                ):
                    rejected = _service([candidate], visibility=visibility)
                    assert await rejected.retrieve(
                        "灵山", normalized_query="灵山", top_k=5, scope=scope
                    ) == []

                # Draft revisions, withdrawn entries and wrong chunk ids never pass.
                for bad in (
                    _vector_result("chunk-draft", 1, "rev-draft"),
                    _vector_result("chunk-4", 4, "rev-4"),
                    _vector_result(
                        "chunk-1",
                        1,
                        "rev-1",
                        document="灵山胜境\n景点信息\n灵山已发布内容。",
                    ),
                ):
                    if bad.id == "chunk-1":
                        bad.metadata["chunk_id"] = "other-chunk"
                    rejected = _service([bad], visibility=visibility)
                    assert await rejected.retrieve(
                        "灵山", normalized_query="灵山", top_k=5,
                        scope=RetrievalScope(source_entry_id=1),
                    ) == []
            finally:
                await session.close()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_valid_stale_replacement_uses_the_published_chunk(tmp_path) -> None:
    async def scenario() -> None:
        engine, setup_session = await open_test_session(str(tmp_path / "replacement.db"))
        try:
            await _seed_authoritative_dataset(setup_session)
            await setup_session.close()
            session = async_sessionmaker(engine, expire_on_commit=False)()
            try:
                fallback = RepositoryBackedRAGService(
                    KnowledgeRepository(session), QueryRewriter(), Reranker()
                )
                stale = _vector_result(
                    "chunk-1",
                    1,
                    "rev-old",
                    document="灵山胜境\n景点信息\n旧的向量正文",
                )
                service = _service(
                    [stale],
                    visibility=VisibilityService(session),
                    fallback=fallback,
                )
                documents = await service.retrieve(
                    "current-only-query",
                    normalized_query="current-only-query",
                    top_k=5,
                    scope=RetrievalScope(source_entry_id=1, category="景点信息"),
                )
                assert documents
                replacement = next(document for document in documents if document.chunk_id == "chunk-1")
                assert replacement.title == "灵山胜境"
                assert replacement.content == "灵山胜境\n景点信息\n灵山已发布内容。"
                assert replacement.entry_id == 1
                assert replacement.revision_id == "rev-1"
                assert all("旧的向量正文" not in document.content for document in documents)
            finally:
                await session.close()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_publication_switch_during_filtering_rejects_old_revision(tmp_path) -> None:
    async def scenario() -> None:
        db_path = str(tmp_path / "switch.db")
        engine, setup_session = await open_test_session(db_path)
        try:
            await _seed_authoritative_dataset(setup_session)
            setup_session.add(
                _revision("rev-1-next", 1, title="灵山胜境", category="景点信息", content="新发布版本内容。")
            )
            await setup_session.commit()
            await setup_session.close()

            class SwitchingStore(FakeVectorStore):
                def query(self, query_embedding, top_k, where=None):
                    del query_embedding, where
                    with sqlite3.connect(db_path) as connection:
                        connection.execute(
                            "UPDATE knowledge_entries SET published_revision_id = ?, content = ? WHERE id = 1",
                            ("rev-1-next", "新发布版本内容。"),
                        )
                    return list(self.results[:top_k])

            session = async_sessionmaker(engine, expire_on_commit=False)()
            try:
                old_candidate = _vector_result(
                    "chunk-1",
                    1,
                    "rev-1",
                    document="灵山胜境\n景点信息\n灵山已发布内容。",
                )
                fallback = RepositoryBackedRAGService(
                    KnowledgeRepository(session), QueryRewriter(), Reranker()
                )
                service = VectorBackedRAGService(
                    vector_store=SwitchingStore([old_candidate]),
                    embedder=FakeEmbedder(),
                    query_rewriter=QueryRewriter(),
                    reranker=Reranker(),
                    fallback=fallback,
                    visibility=VisibilityService(session),
                )
                documents = await service.retrieve(
                    "灵山胜境",
                    normalized_query="灵山胜境",
                    top_k=5,
                    scope=RetrievalScope(source_entry_id=1, category="景点信息"),
                )
                assert all("灵山已发布内容" not in document.content for document in documents)
                assert any("新发布版本内容" in document.content for document in documents)
            finally:
                await session.close()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_visibility_unavailable_uses_same_scope_fallback(tmp_path) -> None:
    async def scenario() -> None:
        engine, setup_session = await open_test_session(str(tmp_path / "visibility-down.db"))
        try:
            await _seed_authoritative_dataset(setup_session)
            await setup_session.close()
            session = async_sessionmaker(engine, expire_on_commit=False)()
            try:
                stale = _vector_result(
                    "chunk-1",
                    1,
                    "rev-1",
                    document="灵山胜境\n景点信息\n旧向量正文",
                )
                fallback = RepositoryBackedRAGService(
                    KnowledgeRepository(session), QueryRewriter(), Reranker()
                )
                service = _service([stale], visibility=None, fallback=fallback)
                documents = await service.retrieve(
                    "灵山胜境",
                    normalized_query="灵山胜境",
                    top_k=5,
                    scope=RetrievalScope(source_entry_id=1, category="景点信息"),
                )
                assert documents
                assert all("旧向量正文" not in document.content for document in documents)
                assert any("灵山已发布内容" in document.content for document in documents)
            finally:
                await session.close()
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_visibility_error_and_wrong_chunk_attributes_fail_closed() -> None:
    candidate = _vector_result("chunk-1", 1, "rev-1")
    scope = RetrievalScope(source_entry_id=1, category="景点信息")
    fallback_doc = RetrievedDocument(
        title="数据库有效版本",
        content="已发布内容",
        source="manual",
        entry_id=1,
        revision_id="rev-1",
    )

    fallback = RecordingFallback([fallback_doc])
    service = _service([candidate], visibility=ExplodingVisibility(), fallback=fallback)
    documents = asyncio.run(service.retrieve("灵山", top_k=5, scope=scope))
    assert [document.title for document in documents] == ["数据库有效版本"]
    assert service.last_mode == "fallback:visibility_error"
    assert fallback.calls[0][3] == scope

    for chunk in (
        SimpleNamespace(
            chunk_id="other-chunk",
            source_entry_id=1,
            revision_id="rev-1",
            title="错误片段",
            category="景点信息",
            content="错误正文",
            source="manual",
        ),
        SimpleNamespace(
            chunk_id="chunk-1",
            source_entry_id=99,
            revision_id="rev-1",
            title="错误景点",
            category="景点信息",
            content="错误正文",
            source="manual",
        ),
        SimpleNamespace(
            chunk_id="chunk-1",
            source_entry_id=1,
            revision_id="rev-other",
            title="错误版本",
            category="景点信息",
            content="错误正文",
            source="manual",
        ),
    ):
        rejected = _service(
            [candidate],
            visibility=FakeVisibility({("chunk-1", 1, "rev-1"): chunk}),
        )
        assert asyncio.run(rejected.retrieve("灵山", top_k=5, scope=scope)) == []

    directory_fallback = RecordingFallback([fallback_doc])
    no_visibility = _service([candidate], visibility=None, fallback=directory_fallback)
    assert asyncio.run(no_visibility.retrieve("灵山", top_k=5, scope=scope)) == [
        fallback_doc
    ]
    assert directory_fallback.calls[0][3] == scope


def test_generation_checks_before_and_after_vector_query() -> None:
    class GenerationStore(ChromaVectorStore):
        collection_name = "generation-fake"

        def __init__(self, results: list[VectorSearchResult]) -> None:
            self.results = results

        def count(self, *, generation: int | None = None) -> int:
            assert generation == 1
            return len(self.results)

        def query(self, query_embedding, top_k, where=None, *, generation: int | None = None):
            del query_embedding, where
            assert generation == 1
            return list(self.results[:top_k])

    fallback = RecordingFallback(
        [
            RetrievedDocument(
                title="Repository fallback",
                content="已发布内容",
                source="manual",
                entry_id=1,
                revision_id="rev-1",
            )
        ]
    )
    candidate = _vector_result("chunk-1", 1, "rev-1")
    service = VectorBackedRAGService(
        vector_store=GenerationStore([candidate]),
        embedder=FakeEmbedder(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
        fallback=fallback,
        visibility=None,
    )
    calls: list[int] = []

    async def changing_generation() -> int:
        calls.append(1)
        return 1 if len(calls) == 1 else 2

    service._current_generation = changing_generation
    scope = RetrievalScope(source_entry_id=1, category="景点信息")
    documents = asyncio.run(service.retrieve("灵山", top_k=5, scope=scope))
    assert [document.title for document in documents] == ["Repository fallback"]
    assert service.last_mode == "fallback:vector_error"
    assert len(calls) == 2
    assert fallback.calls[0][3] == scope

    calls.clear()
    stable = VectorBackedRAGService(
        vector_store=GenerationStore([candidate]),
        embedder=FakeEmbedder(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
        fallback=RecordingFallback([]),
        visibility=FakeVisibility(
            {
                ("chunk-1", 1, "rev-1"): SimpleNamespace(
                    chunk_id="chunk-1",
                    source_entry_id=1,
                    revision_id="rev-1",
                    title="灵山胜境",
                    category="景点信息",
                    content="灵山已发布内容。",
                    source="manual",
                )
            }
        ),
    )

    async def stable_generation() -> int:
        calls.append(1)
        return 1

    stable._current_generation = stable_generation
    documents = asyncio.run(stable.retrieve("灵山", top_k=5, scope=scope))
    assert [document.title for document in documents] == ["灵山胜境"]
    assert len(calls) == 3
