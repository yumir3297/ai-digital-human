"""Published scoped entries must not lose high-ID evidence before ranking."""

import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision, RevisionSubjectLink
from app.repositories.knowledge import KnowledgeRepository
from app.services.rag.base import RetrievalScope
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService


def test_subject_scope_ranks_high_id_evidence_beyond_candidate_window():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            for table in (KnowledgeEntry.__table__, KnowledgeRevision.__table__, RevisionSubjectLink.__table__):
                await connection.run_sync(table.create)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                for entry_id in range(1, 36):
                    revision_id = f"revision-{entry_id}"
                    content = "北门船票请现场咨询" if entry_id != 34 else "北门坡道平缓，轮椅能直达台面"
                    entry = KnowledgeEntry(id=entry_id, title=f"资料 {entry_id}", category="景点信息", content=content,
                                           source="test", aliases="", published_revision_id=revision_id)
                    session.add(entry)
                    session.add(KnowledgeRevision(id=revision_id, knowledge_entry_id=entry_id,
                                                  title=entry.title, category=entry.category,
                                                  content=content, source=entry.source, aliases=""))
                    if entry_id > 1:
                        session.add(RevisionSubjectLink(id=f"link-{entry_id}", revision_id=revision_id,
                                                        subject_entry_id=1))
                await session.commit()
                service = RepositoryBackedRAGService(KnowledgeRepository(session), QueryRewriter(), Reranker())
                found = await service.retrieve("坐轮椅能经北门坡道直达台面吗？",
                                               scope=RetrievalScope(subject_entry_id=1), top_k=2)
                assert found[0].entry_id == 34
                assert found[0].revision_id == "revision-34"
                assert len(found) == 2
        finally:
            await engine.dispose()

    asyncio.run(scenario())
