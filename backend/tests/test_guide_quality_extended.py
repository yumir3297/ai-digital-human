"""Observe isolated pipeline behavior; synthetic snippets are not real facts."""
import asyncio
import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.rag.query_rewriter import QueryRewriter
from test_guide_control_isolation import _pipeline

CASES = json.loads((Path(__file__).parent / "fixtures/guide_quality_extended_cases.json").read_text())


class SelectedSubject:
    def __init__(self, spot):
        self.spot = spot

    async def resolve(self, query, selection, context):
        return ResolvedInteraction(selection=selection, scope=RetrievalScope(source_entry_id=1),
                                   resolution_source="selection", active_subject=self.spot)


class RecordingEvidence:
    def __init__(self, spot):
        self.spot = spot
        self.texts = []
        self.queries = []

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        self.queries.append({"query": query, "normalized_query": normalized_query})
        return [RetrievedDocument(title=self.spot, content=text, snippet=text,
                                  source=f"synthetic-{i}", score=1.0)
                for i, text in enumerate(self.texts, 1)]


async def replay(case):
    rag = RecordingEvidence(case["spot"])
    pipeline, _ = _pipeline(rag=rag, llm=OpenAICompatibleLLMService(Settings(llm_provider="stub")))
    pipeline.request_context_resolver.guided_selector = SelectedSubject(case["spot"])
    pipeline.request_context_resolver.query_rewriter = QueryRewriter()
    results = []
    for turn in case["turns"]:
        rag.texts = turn["evidence"]
        request = ChatRequest(query=turn["query"], session_id=case["id"], text_only=True,
                              selection=SelectionContext(mode="attraction", attraction_id=1),
                              context=turn.get("context"))
        before = len(rag.queries)
        events = [event async for event in pipeline.stream_chat(request)]
        texts = [event.data.get("text", "") for event in events if event.type == "text"]
        chunks = "".join(event.data.get("token", "") for event in events if event.type == "text_chunk")
        results.append({"query": turn["query"], "retrieval": rag.queries[before:],
                        "answer": texts[-1] if texts else chunks,
                        "sources": [e.data for e in events if e.type == "sources"],
                        "done": [e.data for e in events if e.type == "done"],
                        "errors": [e.data for e in events if e.type == "error"]})
    return results


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_extended_baseline(case):
    results = asyncio.run(replay(case))
    print(json.dumps({"id": case["id"], "turns": results}, ensure_ascii=False))
    assert len(results) == len(case["turns"])
    for result in results:
        assert result["answer"] and result["done"] and not result["errors"]
        assert result["done"][-1]["degraded"] is True
    if case["kind"] == "multiturn":
        assert case["spot"] in results[1]["retrieval"][0]["normalized_query"]
    if case["kind"] == "conflict":
        assert "可能存在冲突" in results[0]["answer"]
        for text in case["turns"][0]["evidence"]:
            assert text in results[0]["answer"]
    if case["kind"] == "stale":
        assert results[0]["done"][-1]["hit_level"] == "schedule_unverified"
        assert not results[0]["retrieval"]
        assert "当日官方公告" in results[0]["answer"]
        assert "17点" not in results[0]["answer"]
