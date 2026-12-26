"""Static published knowledge cannot certify instantaneous remaining stock."""

import asyncio

from app.services.qa.live_inventory_evidence import requires_live_inventory
from app.schemas.chat import ChatRequest
from app.services.qa.faq_matcher import FAQEntry, FAQMatcher
from app.tests.test_pipeline import _build_test_pipeline


def test_live_inventory_distinct_from_published_schedule():
    assert requires_live_inventory("此刻还有多少张没卖的船票？")
    assert requires_live_inventory("现在末班还剩三张票吗？")
    assert requires_live_inventory("目前还有几个可用停车位？")
    assert not requires_live_inventory("周五16:30还有船票可以买末班吗？")
    assert not requires_live_inventory("今晚还剩几场固定演出？")
    assert not requires_live_inventory("票价是多少？")


def test_static_inventory_query_uses_no_evidence_branch_not_llm():
    async def scenario():
        pipeline = _build_test_pipeline()
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="现在末班还剩三张票吗？", session_id="live-stock", text_only=True,
        ))]
        assert not any(event.type == "sources" for event in events)
        answer = "".join(event.data["text"] for event in events if event.type == "text")
        assert "没有明确记载" in answer and "证据" not in answer
        assert pipeline.llm_service.received == []
        assert pipeline.rag_service.scopes == []  # no static path can certify live stock
        assert events[-1].type == "done" and events[-1].data["hit_level"] == "rag_insufficient"

        ordinary = [event async for event in pipeline.stream_chat(ChatRequest(
            query="周五16:30还能买末班船票吗？", session_id="static-schedule", text_only=True,
        ))]
        sources = next(event.data["docs"] for event in ordinary if event.type == "sources")
        assert len(sources) == len(pipeline.llm_service.received[0]["documents"]) == 1
        assert ordinary[-1].type == "done" and ordinary[-1].data["hit_level"] == "rag"

    asyncio.run(scenario())


def test_live_inventory_cannot_bypass_guard_through_static_faq():
    async def scenario():
        matcher = FAQMatcher()
        matcher.add([FAQEntry(
            id="static-stock", category="实用信息", aliases=["现在末班还剩三张票吗"],
            answer="还剩三张票", sources=["静态FAQ"],
        )])
        pipeline = _build_test_pipeline(faq_matcher=matcher)
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="现在末班还剩三张票吗", session_id="faq-stock", text_only=True,
        ))]
        assert not any(event.type == "sources" for event in events)
        assert "还剩三张票" not in "".join(event.data["text"] for event in events if event.type == "text")
        assert pipeline.llm_service.received == []
        assert events[-1].data["hit_level"] == "rag_insufficient"

    asyncio.run(scenario())
