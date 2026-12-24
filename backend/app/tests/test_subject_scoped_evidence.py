"""Subject-scoped repository fallback must not require a verbatim question substring."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision, RevisionSubjectLink
from app.repositories.knowledge import KnowledgeRepository
from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.cache import QACache
from app.services.qa.evidence_retrieval import retrieve_evidence
from app.services.qa.faq_matcher import FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.pipeline import QAPipeline
from app.services.rag.base import RetrievalScope
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService
from app.services.tts.stub import StubTTSService


class _EmptyCacheRepository:
    async def get(self, key):
        return None

    async def set(self, *args, **kwargs):
        return None


class _ChatLogRepository:
    async def create(self, **kwargs):
        return SimpleNamespace(id=1, **kwargs)


class _SelectedSubject:
    async def resolve(self, query, selection, context):
        return ResolvedInteraction(
            selection=selection,
            scope=RetrievalScope(subject_entry_id=selection.attraction_id),
            resolution_source="selection",
            active_subject="甲景区",
        )


def test_subject_scope_recovers_paraphrase_and_excludes_other_subject_and_old_revisions():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            for table in (KnowledgeEntry.__table__, KnowledgeRevision.__table__, RevisionSubjectLink.__table__):
                await connection.run_sync(table.create)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                entries = [
                    KnowledgeEntry(id=1, title="甲景区", category="景点信息", content="景区概况", source="fixture", aliases="", published_revision_id="a"),
                    KnowledgeEntry(id=2, title="乙景区", category="景点信息", content="景区概况", source="fixture", aliases="", published_revision_id="b"),
                    KnowledgeEntry(id=3, title="茶室", category="服务", content="可以坐下喝茶", source="fixture", aliases="", published_revision_id="c"),
                    KnowledgeEntry(id=4, title="甲景区母婴室", category="服务", content="东门旁可关门哺乳", source="fixture", aliases="", published_revision_id="d"),
                    KnowledgeEntry(id=5, title="乙景区母婴室", category="服务", content="北门有婴儿车", source="fixture", aliases="", published_revision_id="e"),
                    KnowledgeEntry(id=6, title="旧告示", category="服务", content="东门母婴室", source="fixture", aliases="", published_revision_id="new"),
                    KnowledgeEntry(id=7, title="撤回告示", category="服务", content="东门母婴室", source="fixture", aliases="", published_revision_id="g", withdrawn_at=datetime(2024, 1, 1, tzinfo=UTC)),
                ]
                session.add_all(entries)
                await session.flush()
                for entry in entries:
                    session.add(KnowledgeRevision(id=entry.published_revision_id, knowledge_entry_id=entry.id, title=entry.title, category=entry.category, content=entry.content, source=entry.source, aliases=""))
                session.add(KnowledgeRevision(id="old", knowledge_entry_id=6, title="旧告示", category="服务", content="旧内容", source="fixture", aliases=""))
                for entry_id, revision in ((3, "c"), (4, "d"), (5, "e"), (6, "old"), (7, "g")):
                    session.add(RevisionSubjectLink(id=f"link-{entry_id}", revision_id=revision, subject_entry_id=2 if entry_id == 5 else 1))
                await session.commit()

                service = RepositoryBackedRAGService(KnowledgeRepository(session), QueryRewriter(), Reranker())
                result = await retrieve_evidence(
                    service, query="在甲景区娃要喝奶，想找个能关上门喂的地方，往哪里走？",
                    normalized_query="甲景区 娃要喝奶 找个能关上门喂的地方 往哪里走",
                    scope=RetrievalScope(subject_entry_id=1), top_k=3,
                )
                assert [doc.entry_id for doc in result.documents] == [4, 1, 3]
                assert [source["evidence_id"] for source in result.sources] == ["证据1", "证据2", "证据3"]
                assert [source["revision_id"] for source in result.sources] == ["d", "a", "c"]
                assert all(doc.entry_id not in {2, 5, 6, 7} for doc in result.documents)
                # Direct source scope still retrieves the named article even for a paraphrase.
                direct = await service.retrieve("换个说法", scope=RetrievalScope(source_entry_id=4))
                assert [doc.entry_id for doc in direct] == [4]

                # Real QA retrieval -> source event -> production stub LLM's
                # evidence-labelled fallback -> final text; no paid provider.
                pipeline = QAPipeline(
                    query_rewriter=QueryRewriter(), faq_matcher=FAQMatcher(),
                    qa_cache=QACache(_EmptyCacheRepository(), ttl_seconds=60),
                    rag_service=service,
                    llm_service=OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub")),
                    tts_service=StubTTSService(), avatar_service=StubAvatarService(),
                    chat_log_repository=_ChatLogRepository(), guided_selector=_SelectedSubject(),
                    followup_suggestions=FollowUpSuggestionService(),
                )
                events = [event async for event in pipeline.stream_chat(ChatRequest(
                    query="在甲景区娃要喝奶，想找个能关上门喂的地方，往哪里走？",
                    session_id="subject-scope-test", text_only=True,
                    selection=SelectionContext(mode="attraction", attraction_id=1),
                ))]
                sources = next(event.data["docs"] for event in events if event.type == "sources")
                answer = next(event.data["text"] for event in events if event.type == "text")
                assert sources[0]["entry_id"] == 4
                assert sources[0]["revision_id"] == "d"
                assert "[证据1]" in answer and "东门旁可关门哺乳" in answer
                assert events[-1].type == "done"
                assert events[-1].data["hit_level"] == "rag_llm_fallback"
        finally:
            await engine.dispose()

    asyncio.run(scenario())
