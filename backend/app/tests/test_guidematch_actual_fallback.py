"""Observe retrieval invocation after synthetic GuideMatch candidate decisions."""

import asyncio
from datetime import datetime, timezone

from app.models.guide_loop import GuideLoopCase, GuideLoopCheck, GuideLoopPointer, GuideLoopRevision
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.qa.faq_matcher import FAQEntry, FAQMatchResult, FAQMatcher
from app.tests.async_db import open_test_session
from app.tests.test_pipeline import RecordingRAGService, _build_test_pipeline


class ReuseGate:
    def __init__(self):
        self.calls = []

    def decide(self, query, candidate):
        self.calls.append((query, candidate))
        return "reuse"


def _result(events):
    return (
        [event.data for event in events if event.type == "sources"],
        "".join(event.data["text"] for event in events if event.type == "text"),
        next(event.data for event in events if event.type == "done"),
    )


def test_faq_scope_conflict_invokes_retrieval_and_paraphrase_still_reuses():
    async def scenario():
        matcher = FAQMatcher()
        entry = FAQEntry("one", "general", ["门票能改吗"], "旧的改票快捷答案", ["旧FAQ"])
        matcher.add([entry])
        # Pin candidate selection; routing and invocation use production code.
        # RecordingRAGService only proves retrieval was invoked, not that the
        # returned evidence supports the answer.
        matcher.match = lambda _: FAQMatchResult(True, "fuzzy", entry, entry.aliases[0])
        gate = ReuseGate()
        rag = RecordingRAGService()
        pipeline = _build_test_pipeline(faq_matcher=matcher, guidematch_gate=gate, rag_service=rag)

        blocked = [event async for event in pipeline.stream_chat(ChatRequest(
            query="门票能退吗", session_id="guard-reject", text_only=True,
        ))]
        sources, answer, done = _result(blocked)
        assert len(rag.scopes) == 1 and rag.scopes[0] is None
        assert sources and done["hit_level"] == "rag"
        assert "旧的改票快捷答案" not in answer
        assert gate.calls == []  # explicit answer-scope conflict precedes inference

        allowed = [event async for event in pipeline.stream_chat(ChatRequest(
            query="门票能改吗呀", session_id="guard-allow", text_only=True,
        ))]
        _, _, done = _result(allowed)
        assert len(rag.scopes) == 1 and done["hit_level"].startswith("faq")
        assert gate.calls == [("门票能改吗呀", "门票能改吗")]

    asyncio.run(scenario())


def test_guide_loop_date_conflict_reaches_retrieval_and_current_alias_can_reuse(tmp_path):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / "guard-fallback.db"))
        try:
            entry = KnowledgeEntry(id=13, title="合成讲解地点", category="景点信息", content="已发布内容", source="合成来源")
            case = GuideLoopCase(cluster_id="demo", category="retrieval_gap", status="closed")
            session.add_all([entry, case])
            await session.flush()
            knowledge = KnowledgeRevision(id="knowledge-v1", knowledge_entry_id=13, title=entry.title,
                                         category=entry.category, content=entry.content, source=entry.source)
            session.add(knowledge)
            await session.flush()
            entry.published_revision_id = knowledge.id
            now = datetime.now(timezone.utc)
            session.add_all([
                GuideLoopPointer(scope_key="demo:hours", poi_id="demo", target_id="hours", revision_id="guide-v1"),
                GuideLoopRevision(revision_id="guide-v1", base_revision="0", case_id="demo",
                                  poi_id="demo", target_id="hours", action="add_alias",
                                  alias="今天寄存规则是什么", answer="旧的今天寄存规则", evidence_id="synthetic",
                                  source_ref="合成来源", knowledge_entry_id=13,
                                  knowledge_revision_id=knowledge.id, effective_from=now.replace(year=2020),
                                  status="published", source_reviewed=True, created_at=now),
                GuideLoopCheck(check_id="review", case_id="demo", revision_id="guide-v1",
                               decision="answer", passed=True, operator_passed=True),
            ])
            await session.commit()
            gate = ReuseGate()
            rag = RecordingRAGService()
            pipeline = _build_test_pipeline(
                guide_loop_session=session, guide_loop_visitor_enabled=True,
                guidematch_gate=gate, rag_service=rag,
            )

            blocked = [event async for event in pipeline.stream_chat(ChatRequest(
                query="明天寄存规则是什么", session_id="visitor-conflict", text_only=True,
                selection=SelectionContext(mode="attraction", attraction_id=13),
            ))]
            sources, answer, done = _result(blocked)
            assert len(rag.scopes) == 1 and rag.scopes[0].subject_entry_id == 13
            assert sources and done["hit_level"] == "rag"
            assert "旧的今天寄存规则" not in answer and gate.calls == []

            allowed = [event async for event in pipeline.stream_chat(ChatRequest(
                query="今天寄存规则是什么呀", session_id="visitor-paraphrase", text_only=True,
                selection=SelectionContext(mode="attraction", attraction_id=13),
            ))]
            sources, answer, done = _result(allowed)
            assert len(rag.scopes) == 1 and done["hit_level"] == "guide_loop_answer"
            assert "旧的今天寄存规则" in answer and sources
            assert gate.calls == [("今天寄存规则是什么呀", "今天寄存规则是什么")]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
