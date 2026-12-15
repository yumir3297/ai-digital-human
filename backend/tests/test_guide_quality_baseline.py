"""Reproducible pipeline baseline, not a factual or live-model evaluation."""
import asyncio
import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.rag.base import RetrievedDocument
from test_guide_control_isolation import _pipeline

CASES = json.loads((Path(__file__).parent / "fixtures/guide_quality_cases.json").read_text())


class FixedEvidence:
    def __init__(self, case):
        self.case = case

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        if not self.case["evidence"]:
            return []
        text = self.case["evidence"]
        return [RetrievedDocument(title=self.case["spot"], content=text, snippet=text,
                                  source="synthetic-evaluation-only", score=1.0)]


def run_case(case):
    llm = OpenAICompatibleLLMService(Settings(llm_provider="stub"))
    pipeline, _ = _pipeline(rag=FixedEvidence(case), llm=llm)
    request = ChatRequest(
        query=case["query"], session_id=case["id"], text_only=True,
        selection=SelectionContext(mode="attraction", attraction_id=1),
        guide_control={"style": "short_narration", "time_budget": "short"} if case["control"] else None,
    )

    async def run():
        return [event async for event in pipeline.stream_chat(request)]

    events = asyncio.run(run())
    chunks = "".join(e.data.get("token", "") for e in events if e.type == "text_chunk")
    texts = [e.data.get("text", "") for e in events if e.type == "text"]
    return {"answer": texts[-1] if texts else chunks,
            "sources": [e.data for e in events if e.type == "sources"],
            "done": [e.data for e in events if e.type == "done"],
            "errors": [e.data for e in events if e.type == "error"]}


@pytest.mark.parametrize("case", CASES, ids=lambda case: case["id"])
def test_fixed_quality_baseline(case):
    result = run_case(case)
    print(json.dumps({"id": case["id"], **result}, ensure_ascii=False))
    assert not result["errors"]
    assert result["answer"]
    assert result["done"]
    if case["evidence"]:
        assert case["evidence"] in result["answer"]
    else:
        assert not any(item.get("docs") for item in result["sources"])
