import asyncio
import json
from contextvars import ContextVar

import httpx
import pytest

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.llm.prompt_builder import EvidencePromptBuilder
from app.services.rag.base import RetrievedDocument
from app.services.provider_budget import ProviderBudget, ProviderBudgetExceeded, provider_budget_scope


def documents() -> list[RetrievedDocument]:
    return [
        RetrievedDocument(
            title="灵山大佛",
            content="灵山大佛高88米，位于祥符禅寺北侧。",
            snippet="灵山大佛高88米。",
            source="官方景点资料.docx",
            score=0.98,
        ),
        RetrievedDocument(
            title="游览提示",
            content="请根据现场导览标识有序参观。",
            source="官方游览指南.docx",
            score=0.8,
        ),
    ]


def deepseek_settings(**overrides) -> Settings:
    values = {
        "llm_provider": "deepseek",
        "llm_api_key": "test-key",
        "llm_base_url": "https://api.deepseek.com",
        "llm_model": "deepseek-v4-pro",
        "llm_first_token_timeout_seconds": 1,
        "llm_read_timeout_seconds": 1,
        "llm_total_timeout_seconds": 3,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize("provider", ["deepseek", "other"])
def test_thinking_option_only_sent_to_deepseek(provider):
    async def run():
        requests = []
        async def handler(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, content=(
                b'data: {"choices":[{"delta":{"content":"answer"},"finish_reason":null}]}\n\n'
                b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                b'data: [DONE]\n\n'
            ))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(llm_provider=provider), client=client)
            events = [event async for event in service.stream_generate("query", documents())]
        assert any(event.text == "answer" for event in events)
        assert requests[0].get("thinking") == ({"type": "disabled"} if provider == "deepseek" else None)
    asyncio.run(run())


@pytest.mark.parametrize(("delta", "reason", "expected"), [
    ({"reasoning_content": "private reasoning"}, "length", "fallback_output_limit"),
    ({"content": " \n "}, "stop", "fallback_empty_answer"),
    ({"content": 123}, "stop", "fallback_empty_answer"),
    ({"content": "partial"}, "length", "length"),
])
def test_stream_distinguishes_visible_partial_answers_from_empty_responses(delta, reason, expected):
    async def run():
        payload = {"choices": [{"delta": delta, "finish_reason": reason}]}
        sse = f"data: {json.dumps(payload)}\n\ndata: [DONE]\n\n"
        transport = httpx.MockTransport(lambda _: httpx.Response(200, text=sse))
        async with httpx.AsyncClient(transport=transport) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            events = [event async for event in service.stream_generate("query", documents())]
        assert [event.finish_reason for event in events if event.type == "finish"] == [expected]
        assert "private reasoning" not in "".join(event.text for event in events)
        if reason == expected:
            assert events[0].text == "partial"
        else:
            assert "先为你展示检索到的资料" in events[0].text

    asyncio.run(run())


def test_deepseek_stop_without_done_stays_interrupted():
    async def run():
        sse = 'data: {"choices":[{"delta":{"content":"partial"},"finish_reason":"stop"}]}\n\n'
        transport = httpx.MockTransport(lambda _: httpx.Response(200, text=sse))
        async with httpx.AsyncClient(transport=transport) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            events = [event async for event in service.stream_generate("query", documents())]
        assert [event.finish_reason for event in events if event.type == "finish"] == ["interrupted_provider_error"]

    asyncio.run(run())


@pytest.mark.parametrize("cancel", [False, True])
def test_provider_uncertain_failure_stops_budget(cancel):
    async def run():
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            if cancel:
                raise asyncio.CancelledError()
            raise httpx.ReadTimeout("unknown outcome")
        budget = ProviderBudget(enabled=True, provider_call_limit=5, llm_output_limit=10000)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            with provider_budget_scope(budget):
                if cancel:
                    with pytest.raises(asyncio.CancelledError):
                        _ = [event async for event in service.stream_generate("query", documents())]
                else:
                    _ = [event async for event in service.stream_generate("query", documents())]
                with pytest.raises(ProviderBudgetExceeded):
                    _ = [event async for event in service.stream_generate("query", documents())]
        assert calls == 1 and budget.snapshot().stopped
    asyncio.run(run())


@pytest.mark.parametrize("disabled_scope", [False, True])
def test_enabled_budget_requires_scope_before_llm_http(disabled_scope):
    async def run():
        calls = []
        async def handler(_request):
            calls.append(1)
            return httpx.Response(200)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(provider_budget_enabled=True), client=client)
            with provider_budget_scope(ProviderBudget(enabled=False) if disabled_scope else None):
                with pytest.raises(ProviderBudgetExceeded):
                    _ = [event async for event in service.stream_generate("query", documents())]
        assert not calls
    asyncio.run(run())


@pytest.mark.parametrize("missing", ["done", "finish", "usage", "invalid_usage", "overrun", "truncated", "none"])
def test_budget_requires_complete_stream_and_valid_usage(missing):
    async def run():
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            chunks = [b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n']
            if missing != "finish":
                reason = 'length' if missing == 'truncated' else 'stop'
                chunks.append(f'data: {{"choices":[{{"delta":{{}},"finish_reason":"{reason}"}}]}}\n\n'.encode())
            if missing != "usage":
                value = 'true' if missing == 'invalid_usage' else ('100000' if missing == 'overrun' else '3')
                chunks.append(f'data: {{"choices":[],"usage":{{"prompt_tokens":2,"completion_tokens":{value},"total_tokens":5}}}}\n\n'.encode())
            if missing != "done":
                chunks.append(b'data: [DONE]\n\n')
            return httpx.Response(200, content=b''.join(chunks))
        budget = ProviderBudget(enabled=True, provider_call_limit=5, llm_output_limit=10000)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            with provider_budget_scope(budget):
                _ = [event async for event in service.stream_generate("query", documents())]
                assert budget.snapshot().stopped == (missing != "none")
                if missing != "none":
                    with pytest.raises(ProviderBudgetExceeded):
                        _ = [event async for event in service.stream_generate("query", documents())]
        assert calls == 1
    asyncio.run(run())


@pytest.mark.parametrize("mode", ["normal", "cross_deadline", "deadline_before_close", "read_deadline_before_close"])
def test_provider_close_error_classification_and_context(mode, caplog):
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        owner = ContextVar("owner", default=None)

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                self.token = owner.set("worker")
                self.task = asyncio.current_task()
                yield b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n'
                if mode in {"deadline_before_close", "read_deadline_before_close"}:
                    await asyncio.Event().wait()
                yield b'data: [DONE]\n\n'

            async def aclose(self):
                assert asyncio.current_task() is self.task
                started.set()
                await release.wait()
                owner.reset(self.token)
                raise RuntimeError("close failure")

        settings = deepseek_settings(llm_total_timeout_seconds=1 if mode == "read_deadline_before_close" else 0.06, llm_read_timeout_seconds=0.06 if mode == "read_deadline_before_close" else 1)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Stream()))) as client:
            service = OpenAICompatibleLLMService(settings, client=client)
            async def consume():
                return [event async for event in service.stream_generate("query", documents())]
            task = asyncio.create_task(consume())
            await asyncio.wait_for(started.wait(), 1)
            if mode == "cross_deadline":
                await asyncio.sleep(0.1)
            release.set()
            events = await asyncio.wait_for(task, 1)
            assert events[-1].finish_reason == ("interrupted_provider_error" if mode == "normal" else "interrupted_timeout")

    asyncio.run(run())
    if mode != "normal":
        assert "response close failed with RuntimeError" in caplog.text


@pytest.mark.parametrize("deadline_first", [False, True])
def test_provider_close_failure_never_swallows_external_cancellation(deadline_first):
    async def run():
        started = asyncio.Event()

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n'
                if deadline_first:
                    await asyncio.Event().wait()
                yield b'data: [DONE]\n\n'

            async def aclose(self):
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError as exc:
                    raise RuntimeError("close failure") from exc

        settings = deepseek_settings(llm_total_timeout_seconds=0.05)
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=Stream()))) as client:
            service = OpenAICompatibleLLMService(settings, client=client)
            async def consume():
                return [event async for event in service.stream_generate("query", documents())]
            task = asyncio.create_task(consume())
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError) as exc:
                await asyncio.wait_for(task, 1)
            assert isinstance(exc.value.__cause__, RuntimeError)

    asyncio.run(run())


def test_prompt_builder_numbers_and_limits_evidence() -> None:
    builder = EvidencePromptBuilder(max_documents=1, max_chars_per_document=12)
    prompt = builder.build("大佛有多高", documents())

    assert len(prompt.evidence) == 1
    assert prompt.evidence[0].evidence_id == "证据1"
    assert len(prompt.evidence[0].content) == 12
    assert "[证据1]" in prompt.messages[1]["content"]
    assert "官方景点资料.docx" in prompt.messages[1]["content"]
    assert "【回答依据】" in prompt.messages[0]["content"]
    assert "清岚" in prompt.messages[0]["content"]


def test_service_streams_content_usage_and_finish() -> None:
    sse = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"高88米"},"finish_reason":null}]}',
            "",
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
            "",
            'data: {"choices":[],"usage":{"prompt_tokens":20,"completion_tokens":4,"total_tokens":24,"prompt_tokens_details":{"cached_tokens":3}}}',
            "",
            "data: [DONE]",
            "",
        ]
    )

    async def run():
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url == "https://api.deepseek.com/chat/completions"
            assert request.headers["authorization"] == "Bearer test-key"
            payload = __import__("json").loads(request.content)
            assert payload["stream_options"] == {"include_usage": True}
            assert "[证据1]" in payload["messages"][1]["content"]
            return httpx.Response(200, text=sse, headers={"Content-Type": "text/event-stream"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            return [event async for event in service.stream_generate("大佛有多高", documents())]

    events = asyncio.run(run())

    assert [event.type for event in events] == ["content", "usage", "finish"]
    assert events[0].text == "高88米"
    assert events[2].finish_reason == "stop"
    assert events[1].usage.total_tokens == 24
    assert events[1].usage.cached_tokens == 3


def test_service_falls_back_to_numbered_evidence_on_http_error() -> None:
    async def run():
        async def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error": {"message": "invalid key"}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            return [event async for event in service.stream_generate("大佛有多高", documents())]

    events = asyncio.run(run())

    assert events[0].type == "content"
    assert "AI讲解服务暂时不可用" in events[0].text
    assert "[证据1]" in events[0].text
    assert "灵山大佛高88米" in events[0].text
    assert events[-1].finish_reason == "fallback_http_401"


def test_service_with_missing_configuration_does_not_make_request() -> None:
    settings = deepseek_settings(llm_api_key="")
    service = OpenAICompatibleLLMService(settings)

    async def run():
        return [event async for event in service.stream_generate("大佛有多高", documents())]

    events = asyncio.run(run())

    assert "[证据1]" in events[0].text
    assert events[-1].finish_reason == "fallback_configuration_error"


def test_service_does_not_append_full_fallback_after_partial_stream_failure() -> None:
    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield (
                'data: {"choices":[{"delta":{"content":"部分回答"},"finish_reason":null}]}\n\n'
            ).encode("utf-8")
            raise httpx.ReadError("stream interrupted")

    async def run():
        async def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                stream=BrokenStream(),
                headers={"Content-Type": "text/event-stream"},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            return [event async for event in service.stream_generate("大佛有多高", documents())]

    events = asyncio.run(run())
    answer = "".join(event.text for event in events if event.type == "content")

    assert answer.startswith("部分回答")
    assert "连接中断" in answer
    assert "先为你展示检索到的官方资料" not in answer
    assert events[-1].finish_reason == "interrupted_network"


def test_service_injects_audience_and_memory_into_system_prompt() -> None:
    """分众化与跨会话记忆必须烘进 system prompt，而不是拼进用户问题文本。"""
    captured: dict[str, str] = {}
    sse = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"好的"},"finish_reason":"stop"}]}',
            "",
            "data: [DONE]",
            "",
        ]
    )

    async def run():
        async def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            captured["system"] = payload["messages"][0]["content"]
            captured["user"] = payload["messages"][1]["content"]
            return httpx.Response(200, text=sse, headers={"Content-Type": "text/event-stream"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = OpenAICompatibleLLMService(deepseek_settings(), client=client)
            return [
                event
                async for event in service.stream_generate(
                    "大佛有多高",
                    documents(),
                    audience="child",
                    memory="【游客记忆】\n已经游览过：灵山大佛。",
                )
            ]

    asyncio.run(run())

    system = captured["system"]
    assert "小朋友" in system
    assert "【游客记忆】" in system
    # 顺序：受众块 → 记忆块 → 证据规则
    assert system.index("小朋友") < system.index("【游客记忆】") < system.index("【回答依据】")
    # 指令不得污染用户问题文本
    assert "小朋友" not in captured["user"]
    assert "【游客记忆】" not in captured["user"]
