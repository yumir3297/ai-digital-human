import asyncio

import pytest

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.answer_fast_paths import resolve_unverified_schedule_answer
from app.services.rag.base import RetrievedDocument


@pytest.mark.parametrize("query", [
    "灵山大佛今天开放到几点？", "今天营业到几点", "景点开放几点结束",
    "景点开放时间", "几点关门",
])
def test_schedule_questions_use_unverified_response(query):
    assert "当日官方公告" in resolve_unverified_schedule_answer(query)


@pytest.mark.parametrize("query", [
    "灵山大佛建于哪一年？", "历史上的开放政策如何变化？", "大佛有多高？",
    "题字有几个字？", "今天的天气如何？",
])
def test_unrelated_questions_do_not_hit_schedule_response(query):
    assert resolve_unverified_schedule_answer(query) is None


@pytest.mark.parametrize("provider", ["stub", "openai"])
def test_degraded_evidence_warning_does_not_claim_conflict_is_proven(provider):
    async def run():
        service = OpenAICompatibleLLMService(Settings(llm_provider=provider, llm_api_key=""))
        return [event async for event in service.stream_generate(
            "景点有多高", [RetrievedDocument(title="合成", content="合成资料")])]

    events = asyncio.run(run())
    assert "可能存在冲突" in events[0].text
    assert "尚未核实" in events[0].text
    assert "合成资料" in events[0].text
    assert events[-1].finish_reason.startswith("fallback_")
