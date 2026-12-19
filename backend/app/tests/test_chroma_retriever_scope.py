from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.services.rag.base import BaseRAGService, RetrievalScope, RetrievedDocument
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.vector_store import VectorSearchResult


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

    def count(self) -> int:
        return len(self.results)

    def query(self, query_embedding, top_k, where=None):
        del query_embedding, where
        return self.results[:top_k]


class FakeVisibility:
    def __init__(self, chunks: dict[tuple[str, int, str], object] | None = None) -> None:
        self.chunks = chunks or {}
        self.calls: list[list[tuple[str, int, str]]] = []

    async def get_published_chunks(self, references):
        refs = list(references)
        self.calls.append(refs)
        return {ref: self.chunks[ref] for ref in refs if ref in self.chunks}


class FakeFallback(BaseRAGService):
    def __init__(
        self,
        *,
        current_chunk_ids: set[str] | None = None,
        replacements: dict[str, RetrievedDocument] | None = None,
        documents: list[RetrievedDocument] | None = None,
    ) -> None:
        self.current_chunk_ids = current_chunk_ids or set()
        self.replacements = replacements or {}
        self.documents = documents or []
        self.retrieve_calls: list[tuple[str, str | None, int, RetrievalScope | None]] = []

    async def is_current_vector_result(self, chunk_id: str, document: str) -> bool:
        del document
        return chunk_id in self.current_chunk_ids

    async def current_vector_document(self, chunk_id: str) -> RetrievedDocument | None:
        return self.replacements.get(chunk_id)

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        self.retrieve_calls.append((query, normalized_query, top_k, scope))
        return list(self.documents)


def _vector_result(
    chunk_id: str,
    entry_id: int,
    *,
    title: str = "旧向量标题",
    category: str = "景点信息",
    revision_id: str = "old-revision",
    score: float = 0.91,
) -> VectorSearchResult:
    return VectorSearchResult(
        id=chunk_id,
        document="旧向量正文",
        metadata={
            "title": title,
            "source": "manual",
            "source_entry_id": entry_id,
            "revision_id": revision_id,
            "category": category,
            "chunk_id": chunk_id,
        },
        score=score,
    )


def _replacement(
    chunk_id: str,
    entry_id: int | None,
    revision_id: str | None,
    *,
    title: str,
    category: str,
    content: str,
) -> RetrievedDocument:
    full_content = f"{title}\n{category}\n{content}"
    return RetrievedDocument(
        title=title,
        content=full_content,
        snippet=full_content[:200],
        source="manual",
        score=1.0,
        entry_id=entry_id,
        revision_id=revision_id,
        chunk_id=chunk_id,
    )


def _published_chunk(
    chunk_id: str,
    entry_id: int,
    revision_id: str,
    *,
    title: str,
    category: str,
    content: str,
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


class PlainFallback(BaseRAGService):
    """Fallback that cannot validate whether a vector chunk is still published."""

    def __init__(self, documents: list[RetrievedDocument] | None = None) -> None:
        self.documents = documents or []
        self.retrieve_calls: list[tuple[str, str | None, int, RetrievalScope | None]] = []

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        self.retrieve_calls.append((query, normalized_query, top_k, scope))
        return list(self.documents)


def _service(
    results: list[VectorSearchResult],
    fallback: BaseRAGService,
    visibility: FakeVisibility | None = None,
) -> VectorBackedRAGService:
    return VectorBackedRAGService(
        vector_store=FakeVectorStore(results),
        embedder=FakeEmbedder(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
        fallback=fallback,
        visibility=visibility,
    )


def test_stale_replacement_from_another_attraction_is_not_returned() -> None:
    chunk_id = "ke_16_old_001"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 99, "revision-99", title="鼋头渚", category="景点信息", content="太湖边的另一处景点。"
    )
    live_chunk = _published_chunk(
        chunk_id, 99, "revision-99", title="鼋头渚", category="景点信息", content="太湖边的另一处景点。"
    )
    visibility = FakeVisibility({(chunk_id, 99, "revision-99"): live_chunk})
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="灵山胜境官方介绍。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback, visibility)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert all("鼋头渚" not in document.title for document in documents)
    assert visibility.calls
    assert (chunk_id, 99, "revision-99") in visibility.calls[0]
    assert fallback.retrieve_calls[0][3] == RetrievalScope(source_entry_id=16)


def test_stale_replacement_with_different_category_is_not_returned() -> None:
    chunk_id = "ke_16_old_002"
    candidate = _vector_result(chunk_id, 16, category="历史沿革")
    replacement = _replacement(
        chunk_id, 16, "revision-16", title="灵山胜境", category="景点信息", content="当前分类已改为景点信息。"
    )
    live_chunk = _published_chunk(
        chunk_id, 16, "revision-16", title="灵山胜境", category="景点信息", content="当前分类已改为景点信息。"
    )
    visibility = FakeVisibility({(chunk_id, 16, "revision-16"): live_chunk})
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山历史",
                content="灵山胜境历史沿革。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback, visibility)

    documents = asyncio.run(
        service.retrieve(
            "灵山历史",
            normalized_query="灵山历史",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="历史沿革"),
        )
    )

    assert [document.title for document in documents] == ["灵山历史"]
    assert all("当前分类已改为景点信息" not in document.content for document in documents)


def test_stale_replacement_for_unpublished_revision_is_not_returned() -> None:
    chunk_id = "ke_16_old_003"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 16, "draft-revision", title="灵山胜境", category="景点信息", content="尚未发布的草稿内容。"
    )
    visibility = FakeVisibility()
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="已发布版本内容。",
                source="manual",
                entry_id=16,
                revision_id="published-revision",
            )
        ],
    )
    service = _service([candidate], fallback, visibility)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert all("尚未发布的草稿内容" not in document.content for document in documents)
    assert [document.title for document in documents] == ["灵山胜境"]
    assert fallback.retrieve_calls


def test_valid_stale_replacement_is_kept_from_the_published_chunk() -> None:
    chunk_id = "ke_16_current_004"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 16, "revision-16", title="灵山胜境", category="景点信息", content="replacement 文本。"
    )
    live_chunk = _published_chunk(
        chunk_id, 16, "revision-16", title="灵山胜境", category="景点信息", content="数据库当前发布文本。"
    )
    visibility = FakeVisibility({(chunk_id, 16, "revision-16"): live_chunk})
    fallback = FakeFallback(replacements={chunk_id: replacement})
    service = _service([candidate], fallback, visibility)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="景点信息"),
        )
    )

    assert len(documents) == 1
    assert documents[0].title == "灵山胜境"
    assert documents[0].content == "灵山胜境\n景点信息\n数据库当前发布文本。"
    assert documents[0].entry_id == 16
    assert documents[0].revision_id == "revision-16"
    assert documents[0].chunk_id == chunk_id
    assert visibility.calls
    assert (chunk_id, 16, "revision-16") in visibility.calls[0]


def test_stale_replacement_is_not_used_without_visibility() -> None:
    chunk_id = "ke_16_current_004b"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 16, "revision-16", title="灵山胜境", category="景点信息", content="未经发布校验的 stale replacement。"
    )
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="已发布版本内容。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="景点信息"),
        )
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert all("未经发布校验的 stale replacement" not in document.content for document in documents)
    assert fallback.retrieve_calls


def test_stale_replacement_scope_is_checked_without_visibility() -> None:
    chunk_id = "ke_16_old_005"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 99, "revision-99", title="鼋头渚", category="景点信息", content="不应泄漏的景点资料。"
    )
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="灵山胜境官方介绍。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert all("不应泄漏的景点资料" not in document.content for document in documents)


def test_stale_replacement_category_is_checked_without_visibility() -> None:
    chunk_id = "ke_16_old_006"
    candidate = _vector_result(chunk_id, 16, category="历史沿革")
    replacement = _replacement(
        chunk_id, 16, "revision-16", title="灵山胜境", category="自然风光", content="当前已经改成自然风光分类。"
    )
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山历史",
                content="灵山胜境历史沿革。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山历史",
            normalized_query="灵山历史",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="历史沿革"),
        )
    )

    assert [document.title for document in documents] == ["灵山历史"]
    assert all("当前已经改成自然风光分类" not in document.content for document in documents)


def test_all_stale_out_of_scope_candidates_still_fall_back() -> None:
    chunk_id = "ke_16_old_007"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 99, "revision-99", title="鼋头渚", category="景点信息", content="不应返回的景点资料。"
    )
    fallback = FakeFallback(replacements={chunk_id: replacement})
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"
    assert fallback.retrieve_calls
    assert all(call[3] == RetrievalScope(source_entry_id=16) for call in fallback.retrieve_calls)


def test_missing_replacement_does_not_break_fallback() -> None:
    chunk_id = "ke_16_removed_008"
    candidate = _vector_result(chunk_id, 16)
    fallback = FakeFallback(
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="灵山胜境官方介绍。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert service.last_mode == "vector"


def test_draft_replacement_is_not_returned_without_visibility() -> None:
    chunk_id = "ke_16_draft_009"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 16, "draft-revision", title="灵山胜境", category="景点信息", content="尚未发布的草稿内容。"
    )
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="已发布版本内容。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert all("尚未发布的草稿内容" not in document.content for document in documents)
    assert fallback.retrieve_calls


def test_withdrawn_replacement_is_not_returned_without_visibility() -> None:
    chunk_id = "ke_16_withdrawn_010"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 16, "withdrawn-revision", title="灵山胜境", category="景点信息", content="已经撤回的知识内容。"
    )
    fallback = FakeFallback(replacements={chunk_id: replacement})
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"
    assert fallback.retrieve_calls


def test_stale_replacement_without_visibility_or_scope_is_not_returned() -> None:
    chunk_id = "ke_16_no_scope_011"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        chunk_id, 16, "revision-16", title="灵山胜境", category="景点信息", content="无 scope 时也不能泄漏。"
    )
    fallback = FakeFallback(
        replacements={chunk_id: replacement},
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="已发布版本内容。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ],
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve("灵山胜境", normalized_query="灵山胜境", top_k=5, scope=None)
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert all("无 scope 时也不能泄漏" not in document.content for document in documents)
    assert fallback.retrieve_calls[-1][3] is None


def test_replacement_with_none_chunk_id_is_not_returned_without_visibility() -> None:
    chunk_id = "ke_16_none_chunk_012"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        None, 16, "revision-16", title="灵山胜境", category="景点信息", content="缺少 chunk_id 的替换内容。"
    )
    fallback = FakeFallback(replacements={chunk_id: replacement})
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="景点信息"),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"


def test_replacement_with_mismatched_chunk_id_is_not_returned() -> None:
    chunk_id = "ke_16_original_013"
    candidate = _vector_result(chunk_id, 16)
    replacement = _replacement(
        "ke_99_other_013",
        16,
        "revision-16",
        title="灵山胜境",
        category="景点信息",
        content="chunk_id 与原始向量不一致的替换内容。",
    )
    fallback = FakeFallback(replacements={chunk_id: replacement})
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="景点信息"),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"


def test_published_current_vector_is_kept_without_visibility() -> None:
    chunk_id = "ke_16_published_014"
    candidate = _vector_result(chunk_id, 16)
    fallback = FakeFallback(
        current_chunk_ids={chunk_id},
        replacements={
            chunk_id: _replacement(
                chunk_id,
                16,
                "old-revision",
                title="旧向量标题",
                category="景点信息",
                content="旧向量正文",
            )
        },
    )
    candidate.document = fallback.replacements[chunk_id].content
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert len(documents) == 1
    assert documents[0].title == "旧向量标题"
    assert documents[0].content == "旧向量标题\n景点信息\n旧向量正文"
    assert documents[0].entry_id == 16
    assert documents[0].chunk_id == chunk_id
    assert service.last_mode == "vector"


def test_category_scope_is_not_guessed_from_content_without_visibility() -> None:
    chunk_id = "ke_16_published_014_category"
    candidate = _vector_result(chunk_id, 16, category="景点信息")
    fallback = FakeFallback(
        current_chunk_ids={chunk_id},
        replacements={
            chunk_id: _replacement(
                chunk_id,
                16,
                "old-revision",
                title="旧向量标题",
                category="景点信息",
                content="旧向量正文",
            )
        },
    )
    candidate.document = fallback.replacements[chunk_id].content
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16, category="景点信息"),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"
    assert fallback.retrieve_calls
    assert fallback.retrieve_calls[0][3] == RetrievalScope(
        source_entry_id=16, category="景点信息"
    )


def test_current_validator_cannot_override_mismatched_vector_identity_without_visibility() -> None:
    chunk_id = "ke_16_identity_mismatch_017"
    candidate = _vector_result(chunk_id, 99, revision_id="revision-99")
    fallback = FakeFallback(
        current_chunk_ids={chunk_id},
        replacements={
            chunk_id: _replacement(
                chunk_id,
                16,
                "revision-16",
                title="灵山胜境",
                category="景点信息",
                content="数据库中的另一身份正文。",
            )
        },
    )
    candidate.document = fallback.replacements[chunk_id].content
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=99),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"
    assert fallback.retrieve_calls


def test_unvalidated_vector_without_visibility_uses_fallback() -> None:
    chunk_id = "ke_16_unverified_015"
    candidate = _vector_result(chunk_id, 16)
    fallback = PlainFallback(
        documents=[
            RetrievedDocument(
                title="灵山胜境",
                content="唯一可信的已发布内容。",
                source="manual",
                entry_id=16,
                revision_id="revision-16",
            )
        ]
    )
    service = _service([candidate], fallback)

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert [document.title for document in documents] == ["灵山胜境"]
    assert all("旧向量正文" not in document.content for document in documents)
    assert service.last_mode == "fallback:no_published_vectors"
    assert fallback.retrieve_calls


def test_unvalidated_vector_without_visibility_or_fallback_returns_empty() -> None:
    chunk_id = "ke_16_unverified_016"
    candidate = _vector_result(chunk_id, 16)
    service = VectorBackedRAGService(
        vector_store=FakeVectorStore([candidate]),
        embedder=FakeEmbedder(),
        query_rewriter=QueryRewriter(),
        reranker=Reranker(),
        fallback=None,
        visibility=None,
    )

    documents = asyncio.run(
        service.retrieve(
            "灵山胜境",
            normalized_query="灵山胜境",
            top_k=5,
            scope=RetrievalScope(source_entry_id=16),
        )
    )

    assert documents == []
    assert service.last_mode == "fallback:no_published_vectors"
