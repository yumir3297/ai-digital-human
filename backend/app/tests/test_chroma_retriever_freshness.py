from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import event, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision, KnowledgeState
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


class SlicingFakeVectorStore:
    collection_name = "fake"

    def __init__(self, results: list[VectorSearchResult]) -> None:
        self.results = results
        self.requested_top_k: list[int] = []

    def count(self) -> int:
        return len(self.results)

    def query(self, query_embedding, top_k, where=None):
        del query_embedding, where
        self.requested_top_k.append(top_k)
        return list(self.results[:top_k])


class FakeVisibility:
    def __init__(self, chunks: dict[tuple[str, int, str], object]) -> None:
        self.chunks = chunks

    async def get_published_chunks(self, references):
        return {reference: self.chunks[reference] for reference in references if reference in self.chunks}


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
    title: str = "向量标题",
    category: str = "景点信息",
    document: str = "向量正文",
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


def _chunk_namespace(
    chunk_id: str,
    entry_id: int,
    revision_id: str,
    *,
    title: str = "灵山胜境",
    category: str = "景点信息",
    content: str = "灵山已发布内容。",
):
    return SimpleNamespace(
        chunk_id=chunk_id,
        source_entry_id=entry_id,
        revision_id=revision_id,
        title=title,
        category=category,
        content=content,
        source="manual",
    )


async def _seed_single_published(session, *, content: str = "灵山已发布内容。") -> None:
    session.add_all(
        [
            _revision("rev-1", 1, title="灵山胜境", category="景点信息", content=content),
            _entry(1, title="灵山胜境", category="景点信息", content=content, published_revision_id="rev-1"),
            _chunk("chunk-1", 1, "rev-1", title="灵山胜境", category="景点信息", content=content),
        ]
    )
    await session.commit()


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


def _service(
    store,
    *,
    visibility=None,
    fallback: BaseRAGService | None = None,
    candidate_k: int = 20,
) -> VectorBackedRAGService:
    return VectorBackedRAGService(
        vector_store=store,
        embedder=FakeEmbedder(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
        fallback=fallback,
        candidate_k=candidate_k,
        visibility=visibility,
    )


def test_repository_scope_fallback_ignores_identity_map_after_cross_session_withdrawal(tmp_path) -> None:
    async def scenario() -> None:
        db_path = str(tmp_path / "identity-withdraw.db")
        engine, reader = await open_test_session(db_path)
        try:
            await _seed_single_published(reader)
            await reader.commit()
            # Warm both the entry and chunk ORM identity maps.
            cached_entry = await reader.get(KnowledgeEntry, 1)
            assert cached_entry is not None and cached_entry.withdrawn_at is None
            await reader.commit()
            service = RepositoryBackedRAGService(
                KnowledgeRepository(reader), QueryRewriter(), Reranker()
            )
            assert await service.is_current_vector_result(
                "chunk-1", "灵山胜境\n景点信息\n灵山已发布内容。"
            )
            await reader.commit()

            writer = async_sessionmaker(engine, expire_on_commit=False)()
            await writer.execute(
                update(KnowledgeEntry)
                .where(KnowledgeEntry.id == 1)
                .values(
                    published_revision_id=None,
                    withdrawn_at=datetime(2026, 1, 1, tzinfo=UTC),
                )
            )
            await writer.commit()
            await writer.close()

            assert await service.current_vector_document("chunk-1") is None
            assert not await service.is_current_vector_result(
                "chunk-1", "灵山胜境\n景点信息\n灵山已发布内容。"
            )
            scoped = await service.retrieve(
                "灵山胜境",
                normalized_query="灵山胜境",
                top_k=5,
                scope=RetrievalScope(source_entry_id=1),
            )
            unscoped = await service.retrieve(
                "灵山胜境",
                normalized_query="灵山胜境",
                top_k=5,
            )
            assert scoped == []
            assert unscoped == []
        finally:
            await reader.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_repository_search_uses_fresh_columns_after_cross_session_publication(tmp_path) -> None:
    async def scenario() -> None:
        db_path = str(tmp_path / "identity-publish.db")
        engine, reader = await open_test_session(db_path)
        try:
            await _seed_single_published(reader, content="旧发布内容。")
            await reader.commit()
            cached = await reader.get(KnowledgeEntry, 1)
            assert cached is not None and cached.content == "旧发布内容。"
            await reader.commit()

            writer = async_sessionmaker(engine, expire_on_commit=False)()
            writer.add(
                _revision("rev-2", 1, title="灵山胜境", category="景点信息", content="新发布内容。")
            )
            await writer.flush()
            await writer.execute(
                update(KnowledgeEntry)
                .where(KnowledgeEntry.id == 1)
                .values(published_revision_id="rev-2", content="新发布内容。")
            )
            await writer.commit()
            await writer.close()

            service = RepositoryBackedRAGService(
                KnowledgeRepository(reader), QueryRewriter(), Reranker()
            )
            documents = await service.retrieve(
                "灵山胜境",
                normalized_query="灵山胜境",
                top_k=5,
                scope=RetrievalScope(source_entry_id=1, category="景点信息"),
            )
            assert len(documents) == 1
            assert documents[0].content == "新发布内容。"
            assert documents[0].revision_id == "rev-2"
        finally:
            await reader.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_epoch_withdrawal_before_request_does_not_leak_cached_entry(tmp_path) -> None:
    async def scenario() -> None:
        db_path = str(tmp_path / "epoch-before-request.db")
        engine, reader = await open_test_session(db_path)
        try:
            reader.add(KnowledgeState(id=1, epoch=1))
            await _seed_single_published(reader)
            await reader.commit()
            cached = await reader.get(KnowledgeEntry, 1)
            assert cached is not None
            fallback = RepositoryBackedRAGService(
                KnowledgeRepository(reader), QueryRewriter(), Reranker()
            )
            await fallback.retrieve(
                "灵山胜境", normalized_query="灵山胜境", top_k=5,
                scope=RetrievalScope(source_entry_id=1),
            )
            await reader.commit()

            writer = async_sessionmaker(engine, expire_on_commit=False)()
            await writer.execute(
                update(KnowledgeEntry)
                .where(KnowledgeEntry.id == 1)
                .values(published_revision_id=None, withdrawn_at=datetime(2026, 1, 1, tzinfo=UTC))
            )
            await writer.execute(
                update(KnowledgeState).where(KnowledgeState.id == 1).values(epoch=2)
            )
            await writer.commit()
            await writer.close()

            # The withdrawal epoch already exists when this request begins.
            visibility = VisibilityService(reader)
            assert await visibility.read_epoch() == 2
            candidate = _vector_result(
                "chunk-1", 1, "rev-1", document="灵山胜境\n景点信息\n灵山已发布内容。"
            )
            service = _service(
                SlicingFakeVectorStore([candidate]),
                visibility=visibility,
                fallback=fallback,
            )
            documents = await service.retrieve(
                "灵山胜境",
                normalized_query="灵山胜境",
                top_k=5,
                scope=RetrievalScope(source_entry_id=1, category="景点信息"),
            )
            assert documents == []
            assert all("灵山已发布内容" not in document.content for document in documents)
        finally:
            await reader.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_withdrawal_after_visibility_filtering_is_not_returned(tmp_path) -> None:
    async def scenario() -> None:
        db_path = str(tmp_path / "post-visibility-withdraw.db")
        engine, reader = await open_test_session(db_path)
        try:
            reader.add(KnowledgeState(id=1, epoch=1))
            await _seed_single_published(reader)
            await reader.commit()
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            writer_session = session_factory()

            class WithdrawAfterVisibility:
                def __init__(self) -> None:
                    self.switched = False
                    self.calls = 0

                async def read_epoch(self):
                    return await VisibilityService(reader).read_epoch()

                async def get_published_chunks(self, references):
                    self.calls += 1
                    result = await VisibilityService(reader).get_published_chunks(references)
                    if not self.switched:
                        self.switched = True
                        await writer_session.execute(
                            update(KnowledgeEntry)
                            .where(KnowledgeEntry.id == 1)
                            .values(
                                published_revision_id=None,
                                withdrawn_at=datetime(2026, 1, 1, tzinfo=UTC),
                            )
                        )
                        await writer_session.execute(
                            update(KnowledgeState).where(KnowledgeState.id == 1).values(epoch=2)
                        )
                        await writer_session.commit()
                    return result

                async def filter_published(self, references):
                    return await VisibilityService(reader).filter_published(references)

            visibility = WithdrawAfterVisibility()
            fallback = RepositoryBackedRAGService(
                KnowledgeRepository(reader), QueryRewriter(), Reranker()
            )
            candidate = _vector_result(
                "chunk-1", 1, "rev-1", document="灵山胜境\n景点信息\n灵山已发布内容。"
            )
            service = _service(
                SlicingFakeVectorStore([candidate]),
                visibility=visibility,
                fallback=fallback,
            )
            documents = await service.retrieve(
                "灵山胜境",
                normalized_query="灵山胜境",
                top_k=5,
                scope=RetrievalScope(source_entry_id=1, category="景点信息"),
            )
            assert documents == []
            assert all("灵山已发布内容" not in document.content for document in documents)
            await writer_session.close()
        finally:
            await reader.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_generation_change_after_filtering_falls_back_instead_of_returning_old_evidence() -> None:
    class GenerationStore(ChromaVectorStore):
        collection_name = "generation-fake"

        def __init__(self, results: list[VectorSearchResult]) -> None:
            self.results = results

        def count(self, *, generation: int | None = None) -> int:
            return len(self.results)

        def query(self, query_embedding, top_k, where=None, *, generation: int | None = None):
            del query_embedding, where
            return list(self.results[:top_k])

    candidate = _vector_result("chunk-1", 1, "rev-1")
    visibility = FakeVisibility(
        {("chunk-1", 1, "rev-1"): _chunk_namespace("chunk-1", 1, "rev-1")}
    )
    safe = RetrievedDocument(
        title="安全降级",
        content="当前已发布内容",
        source="manual",
        entry_id=1,
        revision_id="rev-1",
    )
    fallback = RecordingFallback([safe])
    service = _service(
        GenerationStore([candidate]),
        visibility=visibility,
        fallback=fallback,
    )
    calls: list[int] = []

    async def changing_generation() -> int:
        calls.append(1)
        return 1 if len(calls) < 3 else 2

    service._current_generation = changing_generation
    scope = RetrievalScope(source_entry_id=1, category="景点信息")
    documents = asyncio.run(service.retrieve("灵山", top_k=5, scope=scope))
    assert [document.title for document in documents] == ["安全降级"]
    assert service.last_mode.startswith("fallback:")
    assert len(calls) >= 3
    assert fallback.calls[0][3] == scope


def test_pending_after_filtering_falls_back_instead_of_returning_old_evidence() -> None:
    class PendingStore(ChromaVectorStore):
        collection_name = "pending-fake"

        def __init__(self, results: list[VectorSearchResult]) -> None:
            self.results = results
            self.pending = False

        def count(self, *, generation: int | None = None) -> int:
            return len(self.results)

        def query(self, query_embedding, top_k, where=None, *, generation: int | None = None):
            del query_embedding, where
            return list(self.results[:top_k])

        def is_current(self, generation: int) -> bool:
            del generation
            return not self.pending

    class PendingAfterVisibility:
        def __init__(self, store: PendingStore) -> None:
            self.store = store
            self.switched = False

        async def get_published_chunks(self, references):
            del references
            if not self.switched:
                self.switched = True
                self.store.pending = True
            return {
                ("chunk-1", 1, "rev-1"): _chunk_namespace("chunk-1", 1, "rev-1")
            }

    candidate = _vector_result("chunk-1", 1, "rev-1")
    store = PendingStore([candidate])
    safe = RetrievedDocument(
        title="安全降级",
        content="当前已发布内容",
        source="manual",
        entry_id=1,
        revision_id="rev-1",
    )
    fallback = RecordingFallback([safe])
    service = _service(store, visibility=PendingAfterVisibility(store), fallback=fallback)
    calls: list[int] = []

    async def current_generation() -> int:
        calls.append(1)
        return 1

    service._current_generation = current_generation
    scope = RetrievalScope(source_entry_id=1, category="景点信息")
    documents = asyncio.run(service.retrieve("灵山", top_k=5, scope=scope))
    assert [document.title for document in documents] == ["安全降级"]
    assert service.last_mode.startswith("fallback:")
    assert len(calls) >= 3
    assert fallback.calls[0][3] == scope


def test_invalid_candidate_window_expands_to_find_published_evidence() -> None:
    results = [
        _vector_result("chunk-draft-1", 1, "rev-draft-1"),
        _vector_result("chunk-draft-2", 1, "rev-draft-2"),
        _vector_result("chunk-valid", 1, "rev-1"),
    ]
    store = SlicingFakeVectorStore(results)
    visibility = FakeVisibility(
        {("chunk-valid", 1, "rev-1"): _chunk_namespace("chunk-valid", 1, "rev-1")}
    )
    service = _service(store, visibility=visibility, fallback=None, candidate_k=2)
    documents = asyncio.run(
        service.retrieve(
            "灵山", normalized_query="灵山", top_k=1,
            scope=RetrievalScope(source_entry_id=1, category="景点信息"),
        )
    )
    assert [document.chunk_id for document in documents] == ["chunk-valid"]
    assert store.requested_top_k[0] == 2
    assert store.requested_top_k[-1] > 2


def test_repository_vector_retrieval_batches_sql_and_deduplicates_results(tmp_path) -> None:
    async def scenario() -> None:
        db_path = str(tmp_path / "batch-sql.db")
        engine, setup = await open_test_session(db_path)
        entry_count = 20
        try:
            setup.add(KnowledgeState(id=1, epoch=1))
            revisions = []
            entries = []
            chunks = []
            results = []
            for index in range(1, entry_count + 1):
                revision_id = f"rev-{index}"
                content = f"景点{index}已发布内容。"
                revisions.append(
                    _revision(
                        revision_id, index,
                        title=f"景点{index}", category="景点信息", content=content,
                    )
                )
                entries.append(
                    _entry(
                        index, title=f"景点{index}", category="景点信息",
                        content=content, published_revision_id=revision_id,
                    )
                )
                chunk_id = f"chunk-{index}"
                chunks.append(
                    _chunk(
                        chunk_id, index, revision_id,
                        title=f"景点{index}", category="景点信息", content=content,
                    )
                )
                results.append(
                    _vector_result(
                        chunk_id, index, revision_id,
                        title=f"景点{index}",
                        document=f"景点{index}\n景点信息\n{content}",
                        score=1.0 - index * 0.01,
                    )
                )
            setup.add_all(revisions + entries + chunks)
            await setup.commit()
            await setup.close()

            reader = async_sessionmaker(engine, expire_on_commit=False)()
            try:
                fallback = RepositoryBackedRAGService(
                    KnowledgeRepository(reader), QueryRewriter(), Reranker()
                )
                store = SlicingFakeVectorStore(results)
                service = _service(
                    store,
                    visibility=VisibilityService(reader),
                    fallback=fallback,
                    candidate_k=entry_count,
                )
                statements: list[str] = []

                def capture(conn, cursor, statement, parameters, context, executemany):
                    del conn, cursor, parameters, context, executemany
                    statements.append(statement)

                event.listen(engine.sync_engine, "before_cursor_execute", capture)
                try:
                    documents = await service.retrieve(
                        "景点",
                        normalized_query="景点",
                        top_k=entry_count,
                        scope=None,
                    )
                finally:
                    event.remove(engine.sync_engine, "before_cursor_execute", capture)

                assert len(documents) == entry_count
                identities = [(document.entry_id, document.revision_id) for document in documents]
                assert len(identities) == len(set(identities))
                assert len(statements) < 20, f"{len(statements)} SQL statements executed"
            finally:
                await reader.close()
        finally:
            await engine.dispose()

    asyncio.run(scenario())
