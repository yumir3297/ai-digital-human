"""Independent synthetic probes for what the published evidence contract certifies.

These are NOT the frozen acceptance cases and do not assert that topical
retrieval or a validated quote proves an answer. Keep failing safety outcomes
visible until a separately verified fact-support contract exists.
"""

import asyncio
from types import SimpleNamespace

from app.schemas.chat import ChatRequest
from app.services.knowledge.understanding import KnowledgeUnderstandingService
from app.services.llm.types import LLMStreamEvent
from app.services.qa.stream_evidence_run import StreamEvidenceRun
from app.services.rag.base import RetrievedDocument, RetrievalScope
from app.tests.test_pipeline import _build_test_pipeline


def test_source_quote_and_answerable_question_label_do_not_prove_the_claim():
    block = SimpleNamespace(id="dry-board", content="云岬古道每周六十点开放观景平台。")
    card = {
        "title": "云岬古道开放信息", "category": "开放信息",
        # A valid quote and real subject ID do not imply this claim.
        "content": "云岬古道下雨时照常开放观景平台。",
        "subject_entry_ids": [71], "answerable_questions": ["云岬古道下雨会关闭吗？"],
        "evidence": [{"block_id": block.id, "quote": block.content}],
    }
    output = KnowledgeUnderstandingService._validate(None, {"cards": [card]}, [block], {71})
    assert output.cards[0].content == card["content"]
    assert output.cards[0].answerable_questions == card["answerable_questions"]
    # The existing validator verifies literal source presence, not entailment.


def test_unrelated_attribute_survives_subject_scope_before_source_sse():
    class PublishedRAG:
        async def retrieve(self, _query, **_kwargs):
            return [RetrievedDocument(
                title="云岬古道周末时间", content="云岬古道周六十点开放观景平台。",
                snippet="云岬古道周六十点开放观景平台。", source="已发布公示",
                entry_id=71, revision_id="current-71",
            )]

    async def run(query):
        evidence = StreamEvidenceRun(
            rag_service=PublishedRAG(), query=query, normalized_query=query,
            scope=RetrievalScope(subject_entry_id=71), faq_documents=None, faq_sources=[],
            epoch_is_current=lambda: asyncio.sleep(0, result=True),
        )
        events = [event async for event in evidence.events()]
        return events, evidence.outcome

    async def scenario():
        supported, supported_outcome = await run("云岬古道周六什么时候开放观景平台？")
        unsupported, unsupported_outcome = await run("云岬古道下雨会关闭观景平台吗？")
        assert [event.type for event in supported] == ["status", "sources"]
        assert [event.type for event in unsupported] == ["status", "sources"]
        assert supported_outcome.sources == unsupported_outcome.sources
        assert supported_outcome.documents == unsupported_outcome.documents

    asyncio.run(scenario())


def test_production_pipeline_sends_topical_not_supporting_evidence_to_generation():
    class PublishedRAG:
        async def retrieve(self, _query, **_kwargs):
            return [RetrievedDocument(
                title="云岬古道周末时间", content="云岬古道周六十点开放观景平台。",
                snippet="云岬古道周六十点开放观景平台。", source="已发布公示",
                entry_id=71, revision_id="current-71",
            )]

    class CitationStub:
        def __init__(self):
            self.received = []

        async def stream_generate(self, _query, documents, **_kwargs):
            self.received.extend(documents)
            # Only simulates a model willing to cite a candidate, not a claim
            # that a real model will generate this answer.
            yield LLMStreamEvent(type="content", text="雨天是否关闭，资料没有说明。[证据1]")
            yield LLMStreamEvent(type="finish", finish_reason="stop")

    async def scenario():
        llm = CitationStub()
        pipeline = _build_test_pipeline(rag_service=PublishedRAG(), llm_service=llm)
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="云岬古道下雨会关闭观景平台吗？", session_id="support-diagnostic", text_only=True,
        ))]
        assert len(llm.received) == 1
        assert "雨" not in llm.received[0].content
        assert any(event.type == "sources" for event in events)
        assert "[证据1]" in "".join(event.data["text"] for event in events if event.type == "text")
        assert events[-1].type == "done"

    asyncio.run(scenario())


def test_explicit_comparison_needs_both_entities_but_not_yet_the_requested_attribute():
    class PublishedRAG:
        async def retrieve(self, _query, **_kwargs):
            return [
                RetrievedDocument(title=f"{name}开放时间", content=f"{name}周六十点开放。",
                                  snippet=f"{name}周六十点开放。", source="已发布公示",
                                  entry_id=entry_id, revision_id=f"current-{entry_id}")
                for entry_id, name in ((71, "云岬古道"), (72, "溪湾栈道"))
            ]

    async def scenario():
        evidence = StreamEvidenceRun(
            rag_service=PublishedRAG(),
            query="云岬古道和溪湾栈道哪个有无障碍坡道？",
            normalized_query="云岬古道和溪湾栈道哪个有无障碍坡道？",
            scope=RetrievalScope(source_entry_ids=(71, 72)),
            faq_documents=None, faq_sources=[],
            epoch_is_current=lambda: asyncio.sleep(0, result=True),
        )
        events = [event async for event in evidence.events()]
        assert [event.type for event in events] == ["status", "sources"]
        assert {item.entry_id for item in evidence.outcome.documents} == {71, 72}
        assert all("坡道" not in item.content for item in evidence.outcome.documents)

    asyncio.run(scenario())
