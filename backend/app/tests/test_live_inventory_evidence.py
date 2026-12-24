"""Static published knowledge cannot certify instantaneous remaining stock."""

import asyncio

from app.services.qa.live_inventory_evidence import requires_live_inventory
from app.services.qa.stream_evidence_run import StreamEvidenceRun
from app.services.rag.base import RetrievedDocument
from app.schemas.chat import ChatRequest
from app.tests.test_pipeline import _build_test_pipeline


def test_live_inventory_distinct_from_published_schedule():
    assert requires_live_inventory("此刻还有多少张没卖的船票？")
    assert requires_live_inventory("现在末班还剩三张票吗？")
    assert requires_live_inventory("目前还有几个可用停车位？")
    assert not requires_live_inventory("周五16:30还有船票可以买末班吗？")
    assert not requires_live_inventory("今晚还剩几场固定演出？")
    assert not requires_live_inventory("票价是多少？")


def test_inventory_guard_clears_both_sources_and_generation_documents():
    class StaticRAG:
        async def retrieve(self, *_args, **_kwargs):
            return [RetrievedDocument(title="售票与发船", content="末班17:20发船，17:00停止卖票。",
                                      snippet="末班17:20发船。", source="已发布静态资料", entry_id=7)]

    async def scenario(query):
        run = StreamEvidenceRun(
            rag_service=StaticRAG(), query=query, normalized_query=query, scope=None,
            faq_documents=None, faq_sources=[], epoch_is_current=lambda: asyncio.sleep(0, result=True),
        )
        events = [event async for event in run.events()]
        return events, run.outcome

    events, outcome = asyncio.run(scenario("此刻还有多少张没卖的船票？"))
    assert [event.type for event in events] == ["status"]
    assert outcome is not None and outcome.documents == [] and outcome.sources == []

    events, outcome = asyncio.run(scenario("周五16:30还能买末班船票吗？"))
    assert [event.type for event in events] == ["status", "sources"]
    assert outcome is not None and len(outcome.documents) == len(outcome.sources) == 1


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
        assert len(pipeline.rag_service.scopes) == 1
        assert events[-1].type == "done" and events[-1].data["hit_level"] == "rag_insufficient"

        ordinary = [event async for event in pipeline.stream_chat(ChatRequest(
            query="周五16:30还能买末班船票吗？", session_id="static-schedule", text_only=True,
        ))]
        sources = next(event.data["docs"] for event in ordinary if event.type == "sources")
        assert len(sources) == len(pipeline.llm_service.received[0]["documents"]) == 1
        assert ordinary[-1].type == "done" and ordinary[-1].data["hit_level"] == "rag"

    asyncio.run(scenario())
