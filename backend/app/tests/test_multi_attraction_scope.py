import asyncio
from types import SimpleNamespace

import pytest

from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService


def test_scope_rejects_invalid_or_ambiguous_ids():
    for ids in ((True, 2), (0, 2), ("1", 2)):
        with pytest.raises(ValueError):
            RetrievalScope(source_entry_ids=ids)
    with pytest.raises(ValueError):
        RetrievalScope(source_entry_id=1, source_entry_ids=(2, 3))
    assert RetrievalScope(source_entry_ids=(2, 2)).source_entry_id == 2


def test_multi_scope_fallback_uses_exact_entries_and_filters_unrelated():
    class Repository:
        async def search(self, query, *, limit, knowledge_id, category):
            assert knowledge_id in (13, 16)
            return [SimpleNamespace(id=knowledge_id, title=str(knowledge_id),
                                    content="资料", aliases="", source="手册",
                                    published_revision_id=f"rev-{knowledge_id}")]

    scope = RetrievalScope(source_entry_ids=(16, 13))
    repository = RepositoryBackedRAGService(Repository(), QueryRewriter(), Reranker())
    documents = asyncio.run(repository.retrieve("比较两处景点", scope=scope))
    assert {item.entry_id for item in documents} == {13, 16}
    assert VectorBackedRAGService._scope_to_where(scope) == {
        "source_entry_id": {"$in": [13, 16]}
    }

    class UnsafeFallback:
        async def retrieve(self, *args, **kwargs):
            return documents + [RetrievedDocument(title="无关", entry_id=42)]

    vector = VectorBackedRAGService(None, None, QueryRewriter(), Reranker(),
                                    fallback=UnsafeFallback())
    result = asyncio.run(vector.retrieve("比较两处景点", scope=scope))
    assert {item.entry_id for item in result} == {13, 16}
