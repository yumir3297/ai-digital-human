import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.llm.prompt_builder import EvidencePromptBuilder
from app.services.rag.base import RetrievedDocument
from test_guide_control_isolation import _pipeline


@pytest.mark.parametrize("persona", ["hanfu", "monk", "modern"])
def test_prompt_keeps_evidence_and_safety_without_fixed_format_or_example(persona):
    prompt = EvidencePromptBuilder().build("介绍示例", [RetrievedDocument(title="示例", content="资料正文", source="来源")], persona=persona)
    system = prompt.messages[0]["content"]
    assert prompt.version == "scenic-evidence-v7"
    assert "只能从下面【参考资料】" in system
    assert "[证据N]" in system and "资料覆盖不到的信息" in system
    assert "不要编造" in system and "现场条件安全" in system
    assert "必须严格分成两段" not in system and "不超过20个字" not in system
    assert "云溪塔" not in system and "站在观景台上远眺" not in system
    assert "资料正文" in prompt.messages[1]["content"]


def test_pipeline_sends_simplified_prompt_with_control_and_evidence():
    async def run():
        requests = []
        async def reply(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"回答[证据1]。"},"finish_reason":null}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n', headers={"content-type": "text/event-stream"})
        class Rag:
            async def retrieve(self, *args, **kwargs):
                return [RetrievedDocument(title="示例", content="合成证据正文", snippet="合成证据正文", source="测试来源")]
        async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
            llm = OpenAICompatibleLLMService(Settings(llm_provider="openai", llm_api_key="test", llm_base_url="https://example.test", llm_model="test"), client=client)
            pipeline, _ = _pipeline(rag=Rag(), llm=llm)
            events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="prompt-test", text_only=True,
                guide_control={"style": "short_narration", "time_budget": "short"}))]
        assert any(event.type == "done" for event in events)
        system, user = requests[0]["messages"]
        assert "围绕一个容易理解的主题" in user["content"]
        assert "不要编造" in system["content"] and "云溪塔" not in system["content"]
        assert "严格分成两段" not in system["content"]
        assert "合成证据正文" in user["content"]
    asyncio.run(run())
