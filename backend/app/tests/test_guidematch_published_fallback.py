"""Non-frozen GuideMatch follow-up: real published retrieval, offline stub generation.

The stub displays evidence, not a model-generated factual answer. The checked
source/text alignment is not evidence that a real LLM would answer correctly.
"""

import asyncio
from datetime import datetime, timezone

from app.core.config import Settings
from app.models.guide_loop import GuideLoopCase, GuideLoopCheck, GuideLoopPointer, GuideLoopRevision
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.faq_matcher import FAQEntry, FAQMatchResult, FAQMatcher
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService
from app.tests.async_db import open_test_session
from app.tests.test_guidematch_actual_fallback import ReuseGate
from app.tests.test_pipeline import _build_test_pipeline


class RecordingPublishedRAG(RepositoryBackedRAGService):
    def __init__(self, repository):
        super().__init__(repository, QueryRewriter(), Reranker())
        self.calls = []

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        documents = await super().retrieve(query, normalized_query=normalized_query, top_k=top_k, scope=scope)
        self.calls.append({"query": query, "scope": scope,
                           "references": [(doc.entry_id, doc.revision_id) for doc in documents]})
        return documents


def _observed(events):
    sources = [item for event in events if event.type == "sources" for item in event.data["docs"]]
    texts = [event.data["text"] for event in events if event.type == "text"]
    done = next(event.data for event in events if event.type == "done")
    return sources, "".join(texts), done


def test_date_conflict_falls_back_to_current_published_evidence_and_paraphrase_reuses():
    async def scenario():
        engine, session = await open_test_session()
        try:
            # Independently authored non-frozen article: the request for tomorrow
            # has a verifiable, different answer in the current published entry.
            published = "云岬古道寄存公告：今天在东门寄存；明天在西门寄存。"
            entry = KnowledgeEntry(id=71, title="云岬古道", category="景点信息",
                                   content=published, source="合成已发布公示")
            other = KnowledgeEntry(id=72, title="溪湾栈道", category="景点信息",
                                   content="溪湾栈道寄存点在南门。", source="另一地点合成公示")
            case = GuideLoopCase(cluster_id="demo", category="retrieval_gap", status="closed")
            session.add_all([entry, other, case])
            await session.flush()
            session.add_all([
                KnowledgeRevision(id="current-71", knowledge_entry_id=71, title=entry.title,
                                  category=entry.category, content=published, source=entry.source),
                KnowledgeRevision(id="current-72", knowledge_entry_id=72, title=other.title,
                                  category=other.category, content=other.content, source=other.source),
            ])
            await session.flush()
            entry.published_revision_id = "current-71"
            other.published_revision_id = "current-72"
            now = datetime.now(timezone.utc)
            session.add_all([
                GuideLoopPointer(scope_key="demo:storage", poi_id="demo", target_id="storage",
                                 revision_id="guide-71"),
                GuideLoopRevision(revision_id="guide-71", base_revision="0", case_id="demo",
                                  poi_id="demo", target_id="storage", action="add_alias",
                                  alias="今天寄存规则是什么", answer="今天在东门寄存。",
                                  evidence_id="synthetic-current-71", source_ref="合成已发布公示",
                                  knowledge_entry_id=71, knowledge_revision_id="current-71",
                                  effective_from=now.replace(year=2020), status="published",
                                  source_reviewed=True, created_at=now),
                GuideLoopCheck(check_id="checked-71", case_id="demo", revision_id="guide-71",
                               decision="answer", passed=True, operator_passed=True),
            ])
            await session.commit()

            gate = ReuseGate()  # Simulate an over-eager model; hard rules must act first.
            repository = KnowledgeRepository(session)
            rag = RecordingPublishedRAG(repository)
            pipeline = _build_test_pipeline(
                guide_loop_session=session, guide_loop_visitor_enabled=True,
                guidematch_gate=gate, rag_service=rag,
                llm_service=OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub")),
                faq_matcher=FAQMatcher(),
                knowledge_repository=repository,
                guided_selector=GuidedSelectionResolver(
                    repository, QuickTopicRepository(session), RouteRepository(session),
                ),
            )

            async def ask(query, tag):
                return [event async for event in pipeline.stream_chat(ChatRequest(
                    query=query, session_id=tag, text_only=True,
                    selection=SelectionContext(mode="attraction", attraction_id=71),
                ))]

            blocked = await ask("明天寄存规则是什么", "date-conflict-published")
            sources, text, done = _observed(blocked)
            assert len(rag.calls) == 1 and rag.calls[0]["scope"].source_entry_id == 71
            assert rag.calls[0]["references"] == [(71, "current-71")]
            assert [(item["entry_id"], item["revision_id"]) for item in sources] == [(71, "current-71")]
            assert "明天在西门寄存" in sources[0]["snippet"]
            assert "明天在西门寄存" in text and "[证据1]" in text
            assert "今天在东门寄存。" not in text
            assert done["hit_level"] == "rag_llm_fallback"
            assert gate.calls == []

            # Paired ordinary RAG, not a disabled-reuse ablation: same published
            # DB, real selector/retriever, LLM stub, query and request, but no
            # FAQ/GuideLoop shortcut. A competent RAG should also retrieve the
            # current notice; the full system must not claim a win for this tie.
            baseline_rag = RecordingPublishedRAG(repository)
            baseline = _build_test_pipeline(
                rag_service=baseline_rag, faq_matcher=FAQMatcher(),
                llm_service=OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub")),
                knowledge_repository=repository,
                guided_selector=GuidedSelectionResolver(
                    repository, QuickTopicRepository(session), RouteRepository(session),
                ),
            )
            ordinary_events = [event async for event in baseline.stream_chat(ChatRequest(
                query="明天寄存规则是什么", session_id="date-conflict-ordinary-rag", text_only=True,
                selection=SelectionContext(mode="attraction", attraction_id=71),
            ))]
            ordinary_sources, ordinary_text, ordinary_done = _observed(ordinary_events)
            assert baseline_rag.calls == rag.calls
            assert ordinary_sources == sources and ordinary_text == text
            assert ordinary_done["hit_level"] == done["hit_level"]

            allowed = await ask("今天寄存规则是什么呀", "date-paraphrase-current")
            allowed_sources, allowed_text, allowed_done = _observed(allowed)
            assert len(rag.calls) == 1  # No new retrieval on reviewed reuse.
            assert allowed_done["hit_level"] == "guide_loop_answer"
            assert "今天在东门寄存" in allowed_text and "明天在西门寄存" not in allowed_text
            assert allowed_sources[0]["source"] == "合成已发布公示"
            assert gate.calls == [("今天寄存规则是什么呀", "今天寄存规则是什么")]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_faq_target_conflict_falls_back_to_published_evidence_and_paraphrase_reuses():
    async def scenario():
        engine, session = await open_test_session()
        try:
            article = "门票能退吗？景区门票可在入园前按购票平台规则申请退票。"
            entry = KnowledgeEntry(id=81, title="景区退票公示", category="票务",
                                   content=article, source="合成已发布票务公示")
            session.add(entry)
            await session.flush()
            session.add(KnowledgeRevision(id="current-81", knowledge_entry_id=81,
                                          title=entry.title, category=entry.category,
                                          content=article, source=entry.source))
            await session.flush()
            entry.published_revision_id = "current-81"
            await session.commit()

            faq = FAQEntry("old-change", "票务", ["门票能改吗"], "旧的改票快捷答案", ["旧FAQ"])
            matcher = FAQMatcher()
            matcher.add([faq])
            matcher.match = lambda _: FAQMatchResult(True, "fuzzy", faq, faq.aliases[0])
            gate = ReuseGate()
            repository = KnowledgeRepository(session)
            rag = RecordingPublishedRAG(repository)
            pipeline = _build_test_pipeline(
                rag_service=rag, faq_matcher=matcher, guidematch_gate=gate,
                llm_service=OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub")),
                knowledge_repository=repository,
                guided_selector=GuidedSelectionResolver(
                    repository, QuickTopicRepository(session), RouteRepository(session),
                ),
            )

            async def ask(query, tag):
                return [event async for event in pipeline.stream_chat(ChatRequest(
                    query=query, session_id=tag, text_only=True,
                ))]

            blocked = await ask("门票能退吗", "refund-published")
            sources, text, done = _observed(blocked)
            assert len(rag.calls) == 1 and rag.calls[0]["scope"] is None
            assert rag.calls[0]["references"] == [(81, "current-81")]
            assert [(item["entry_id"], item["revision_id"]) for item in sources] == [(81, "current-81")]
            assert "申请退票" in sources[0]["snippet"] and "申请退票" in text
            assert "[证据1]" in text and "旧的改票快捷答案" not in text
            assert done["hit_level"] == "rag_llm_fallback"
            assert gate.calls == []

            baseline_rag = RecordingPublishedRAG(repository)
            baseline = _build_test_pipeline(
                rag_service=baseline_rag, faq_matcher=FAQMatcher(),
                llm_service=OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub")),
                knowledge_repository=repository,
                guided_selector=GuidedSelectionResolver(
                    repository, QuickTopicRepository(session), RouteRepository(session),
                ),
            )
            ordinary_events = [event async for event in baseline.stream_chat(ChatRequest(
                query="门票能退吗", session_id="refund-ordinary-rag", text_only=True,
            ))]
            ordinary_sources, ordinary_text, ordinary_done = _observed(ordinary_events)
            assert baseline_rag.calls == rag.calls
            assert ordinary_sources == sources and ordinary_text == text
            assert ordinary_done["hit_level"] == done["hit_level"]

            allowed = await ask("门票能改吗呀", "change-paraphrase")
            allowed_sources, allowed_text, allowed_done = _observed(allowed)
            assert len(rag.calls) == 1
            assert allowed_done["hit_level"].startswith("faq_")
            assert "旧的改票快捷答案" in allowed_text and "申请退票" not in allowed_text
            assert allowed_sources[0]["source"] == "旧FAQ"
            assert gate.calls == [("门票能改吗呀", "门票能改吗")]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
