import asyncio
import hashlib
from datetime import datetime, timezone

from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.llm.prompt_builder import EvidencePromptBuilder
from app.services.qa.guide_evaluation_prompt_observer import EvaluationPromptObserver
from app.services.qa.guide_evaluation_runner import EvaluationCase, run_fixed_cases
from app.services.qa.guide_evaluation_snapshot import EvidenceReference, EvidenceSnapshot
from app.services.rag.base import RetrievedDocument
from test_guide_control_isolation import _pipeline
import httpx
import pytest


def test_observes_actual_builder_used_in_pipeline_provider_request():
    async def scenario():
        snapshot = EvidenceSnapshot(reference=EvidenceReference(entry_id=1, revision_id="r", chunk_id="c"),
            title="示例", source="来源", content="合成正文内容", content_sha256=hashlib.sha256("合成正文内容".encode()).hexdigest(),
            captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        observer = EvaluationPromptObserver(EvidencePromptBuilder(max_chars_per_document=4), [snapshot])
        requests = []
        async def respond(request):
            requests.append(request)
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"回答"},"finish_reason":null}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n', headers={"content-type": "text/event-stream"})
        class Rag:
            async def retrieve(self, *args, **kwargs):
                return [RetrievedDocument(title="示例", source="来源", content="合成正文内容", snippet="合成", entry_id=1, revision_id="r", chunk_id="c")]
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            llm = OpenAICompatibleLLMService(Settings(llm_provider="openai", llm_api_key="test", llm_base_url="https://example.test", llm_model="test"), client=client, prompt_builder=observer)
            pipeline, _ = _pipeline(rag=Rag(), llm=llm)
            result = await run_fixed_cases(pipeline, [EvaluationCase(case_id="case", turns=[ChatRequest(query="介绍示例", session_id="eval", text_only=True)])],
                run_id="run", model_label="mock", snapshots=[snapshot], prompt_observer=observer)
        observation = result["results"][0]["prompt_observations"][0]
        assert observation["evidence"][0]["status"] == "rendered_content_matches"
        assert observation["evidence"][0]["rendered_chars"] == 4
        assert "合成正文" in requests[0].content.decode("utf-8")
        assert observation["provider_delivery_verified"] is False
        assert "合成正文" not in str(observation)
    asyncio.run(scenario())


@pytest.mark.parametrize(("changes", "expected"), [
    ({"chunk_id": "unknown"}, "reference_not_in_snapshot"),
    ({"source": "不同来源"}, "source_mismatch"),
    ({"title": "未经核验的标题"}, "title_mismatch"),
    ({"content": "伪造信息"}, "content_mismatch"),
    ({"content": "", "snippet": ""}, "empty_content"),
])
def test_prompt_observer_negative_evidence(changes, expected):
    snapshot = EvidenceSnapshot(reference=EvidenceReference(entry_id=1, revision_id="r", chunk_id="c"),
        title="示例", source="来源", content="合成正文", content_sha256=hashlib.sha256("合成正文".encode()).hexdigest(),
        captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    observer = EvaluationPromptObserver(EvidencePromptBuilder(), [snapshot])
    doc = {"title": "示例", "source": "来源", "content": "合成正文", "snippet": "合成", "entry_id": 1, "revision_id": "r", "chunk_id": "c"}
    observer.build("问题", [RetrievedDocument(**{**doc, **changes})])
    assert observer.observations[0]["evidence"][0]["status"] == expected
    assert observer.observations[0]["provider_delivery_verified"] is False


def test_observations_are_separated_by_turn_and_absent_on_local_path():
    async def scenario():
        snapshot = EvidenceSnapshot(reference=EvidenceReference(entry_id=1, revision_id="r", chunk_id="c"),
            title="示例", source="来源", content="合成正文", content_sha256=hashlib.sha256("合成正文".encode()).hexdigest(),
            captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        observer = EvaluationPromptObserver(EvidencePromptBuilder(), [snapshot])
        class Rag:
            async def retrieve(self, query, **kwargs):
                return [RetrievedDocument(title="示例", source="来源", content="合成正文" if "第一" in query else "伪造正文",
                    snippet="", entry_id=1, revision_id="r", chunk_id="c")]
        async def respond(request):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"回答"},"finish_reason":null}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n', headers={"content-type": "text/event-stream"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            llm = OpenAICompatibleLLMService(Settings(llm_provider="openai", llm_api_key="test", llm_base_url="https://example.test", llm_model="test"), client=client, prompt_builder=observer)
            pipeline, _ = _pipeline(rag=Rag(), llm=llm)
            cases = [EvaluationCase(case_id="multi", turns=[
                ChatRequest(query="第一景点介绍", session_id="same", text_only=True),
                ChatRequest(query="第二景点介绍", session_id="same", text_only=True),
            ])]
            result = await run_fixed_cases(pipeline, cases, run_id="run", model_label="mock", snapshots=[snapshot], prompt_observer=observer)
            assert [row["prompt_observations"][0]["evidence"][0]["status"] for row in result["results"]] == ["rendered_content_matches", "content_mismatch"]
            stub = OpenAICompatibleLLMService(Settings(llm_provider="stub"), prompt_builder=observer)
            local_pipeline, _ = _pipeline(rag=Rag(), llm=stub)
            local = await run_fixed_cases(local_pipeline, cases[:1], run_id="local", model_label="stub", snapshots=[snapshot], prompt_observer=observer)
            assert all(row["prompt_observations"] == [] for row in local["results"])
    asyncio.run(scenario())
