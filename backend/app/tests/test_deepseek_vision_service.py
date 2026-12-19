from __future__ import annotations

import asyncio
import json
import multiprocessing
import os

import httpx

from app.core.config import Settings
from app.services.vision.deepseek import DeepSeekVisionService
from app.services.provider_budget import ProviderBudget, ProviderBudgetExceeded, provider_budget_scope
from app.services.persistent_budget import initialize_ledger
import sqlite3
import pytest
import app.services.vision.deepseek as vision_module


def deepseek_settings(**overrides) -> Settings:
    values = {
        "vision_provider": "deepseek",
        "vision_api_key": "test-deepseek-key",
        "vision_base_url": "https://api.deepseek.com",
        "vision_model": "deepseek-flash",
        "vision_connect_timeout_seconds": 1,
        "vision_read_timeout_seconds": 1,
        "vision_total_timeout_seconds": 3,
    }
    values.update(overrides)
    return Settings(**values)


def _vision_process_waiting_in_transport(path, signal):
    async def run():
        async def handler(_request):
            signal.send("request_started")
            await asyncio.Event().wait()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            await service.analyze(b"image")
    asyncio.run(run())


def test_adapter_pending_survives_process_kill_and_blocks_another_adapter(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 5)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_vision_process_waiting_in_transport, args=(path, child))
    process.start()
    child.close()
    try:
        assert parent.poll(10) and parent.recv() == "request_started"
        process.kill()
        process.join(10)
        assert not process.is_alive() and process.exitcode != 0

        async def retry():
            calls = 0
            async def handler(_request):
                nonlocal calls
                calls += 1
                return httpx.Response(200, json={})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
                result = await service.analyze(b"image")
                assert result.confidence == 0
            assert calls == 0
        asyncio.run(retry())
        with sqlite3.connect(path) as connection:
            assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 1)
            assert connection.execute("SELECT count(*) FROM pending_call").fetchone() == (1,)
    finally:
        if process.is_alive():
            process.kill()
            process.join(10)
        parent.close()


def test_deepseek_vision_service_sends_image_and_parses_json_result() -> None:
    async def run():
        async def handler(request: httpx.Request) -> httpx.Response:
            assert request.url == "https://api.deepseek.com/chat/completions"
            assert request.headers["authorization"] == "Bearer test-deepseek-key"
            payload = json.loads(request.content)
            assert payload["model"] == "deepseek-flash"
            assert payload["stream"] is False
            assert payload["thinking"] == {"type": "disabled"}
            assert payload["max_tokens"] == 256
            user_content = payload["messages"][1]["content"]
            assert user_content[0]["type"] == "text"
            assert user_content[0]["text"] == "这是什么景点"
            assert user_content[1]["type"] == "image_url"
            assert user_content[1]["image_url"]["url"].startswith("data:image/png;base64,")
            return httpx.Response(
                200,
                json={
                    "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20,
                              "prompt_cache_hit_tokens": 3, "untrusted": "do not retain"},
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": json.dumps(
                                    {
                                        "scene_summary": "画面中疑似灵山大佛广场。",
                                        "detected_text": "灵山胜境",
                                        "candidate_attractions": ["灵山大佛"],
                                        "visual_tags": ["佛像", "广场"],
                                        "query_hints": ["灵山大佛介绍"],
                                        "confidence": 0.82,
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(vision_max_tokens=256), client=client)
            return await service.analyze(
                b"fake-png-bytes",
                filename="buddha.png",
                mime_type="image/png",
                prompt="这是什么景点",
            )

    result = asyncio.run(run())

    assert result.provider == "deepseek"
    assert result.scene_summary == "画面中疑似灵山大佛广场。"
    assert result.detected_text == "灵山胜境"
    assert result.candidate_attractions == ("灵山大佛",)
    assert result.visual_tags == ("佛像", "广场")
    assert result.query_hints == ("灵山大佛介绍",)
    assert result.confidence == 0.82
    assert result.raw["usage"] == {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20, "prompt_cache_hit_tokens": 3}
    assert "这是什么景点" in result.as_retrieval_query("这是什么景点")


@pytest.mark.parametrize("mode", ["success", "timeout", "missing_usage", "invalid_usage", "missing_finish", "truncated"])
def test_experimental_ledger_guards_real_adapter_with_mock_transport(tmp_path, mode):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 3)
    async def run():
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            if mode == "timeout":
                raise httpx.ReadTimeout("unknown outcome")
            body = {"choices": [{"message": {"content": '{"scene_summary":"测试"}'}, "finish_reason": "stop"}]}
            if mode != "missing_usage":
                body["usage"] = {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}
            if mode == "invalid_usage":
                body["usage"]["total_tokens"] = True
            if mode == "missing_finish":
                del body["choices"][0]["finish_reason"]
            if mode == "truncated":
                body["choices"][0]["finish_reason"] = "length"
            return httpx.Response(200, json=body)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            await service.analyze(b"image")
            await service.analyze(b"image")
        assert calls == (2 if mode == "success" else 1)
    asyncio.run(run())
    with sqlite3.connect(path) as connection:
        calls, stopped = connection.execute("SELECT calls, stopped FROM budget").fetchone()
        pending = connection.execute("SELECT count(*) FROM pending_call").fetchone()[0]
    assert (calls, stopped, pending) == ((2, 0, 0) if mode == "success" else (1, 1, 1))


def test_experimental_ledger_retains_pending_after_cancel(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 3)
    async def run():
        started = asyncio.Event()
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            started.set()
            await asyncio.Event().wait()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            task = asyncio.create_task(service.analyze(b"image"))
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            await service.analyze(b"image")
        assert calls == 1
    asyncio.run(run())
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 1)
        assert connection.execute("SELECT count(*) FROM pending_call").fetchone() == (1,)


@pytest.mark.parametrize("ledger_state", ["missing", "invalid"])
def test_experimental_ledger_unavailable_never_sends(tmp_path, ledger_state):
    path = tmp_path / "budget.sqlite"
    if ledger_state == "invalid":
        path.write_bytes(b"not a database")

    async def run():
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            result = await service.analyze(b"image")
        assert result.confidence == 0
        assert calls == 0
    asyncio.run(run())
    assert path.exists() == (ledger_state == "invalid")


def test_concurrent_experimental_vision_stops_before_second_http(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 5)

    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            started.set()
            await release.wait()
            return httpx.Response(200, json={
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
                "choices": [{"message": {"content": '{"scene_summary":"测试"}'}, "finish_reason": "stop"}],
            })
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            first = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            second = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            task = asyncio.create_task(first.analyze(b"first"))
            try:
                await asyncio.wait_for(started.wait(), 1)
                assert (await second.analyze(b"second")).confidence == 0
            finally:
                release.set()
                await task
            assert calls == 1
            await second.analyze(b"third")
            assert calls == 1
    asyncio.run(run())
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 1)
        assert connection.execute("SELECT count(*) FROM pending_call").fetchone() == (0,)


def test_replaced_valid_ledger_can_bypass_experimental_stop(tmp_path):
    """Document a release blocker: a fresh valid file is indistinguishable by path."""
    path = tmp_path / "budget.sqlite"
    replacement = tmp_path / "replacement.sqlite"
    initialize_ledger(path, 5)
    initialize_ledger(replacement, 5)

    async def run():
        calls = 0
        async def handler(_request):
            nonlocal calls
            calls += 1
            raise httpx.ReadTimeout("unknown outcome")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            await service.analyze(b"first")
            await service.analyze(b"blocked")
            assert calls == 1
            os.replace(replacement, path)
            await service.analyze(b"after replacement")
            assert calls == 2
    asyncio.run(run())


@pytest.mark.parametrize("after_commit", [False, True])
def test_experimental_vision_completion_write_uncertain_is_not_globally_latched(tmp_path, monkeypatch, after_commit):
    """Demonstrate the unsafe post-commit/lost-response window in this prototype."""
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 5)
    original_complete = vision_module.complete_guarded_call
    calls = 0

    def uncertain_complete(ledger_path, token):
        if after_commit:
            original_complete(ledger_path, token)
        raise OSError("simulated lost completion response")

    monkeypatch.setattr(vision_module, "complete_guarded_call", uncertain_complete)

    async def run():
        nonlocal calls
        async def handler(_request):
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={
                "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
                "choices": [{"message": {"content": '{"scene_summary":"测试"}'}, "finish_reason": "stop"}],
            })
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client, experimental_ledger_path=path)
            assert (await service.analyze(b"first")).confidence == 0
            await service.analyze(b"second")
    asyncio.run(run())
    # Before commit, pending blocks the next request. After commit, the ledger
    # cannot distinguish the lost response from a cleanly completed operation.
    assert calls == (2 if after_commit else 1)


def test_vision_usage_does_not_invent_missing_or_invalid_counts() -> None:
    service = DeepSeekVisionService(deepseek_settings())
    body = {"choices": [{"finish_reason": "stop", "message": {"content": '{"scene_summary":"测试"}'}}]}
    usage = {"prompt_tokens": True, "completion_tokens": -1, "total_tokens": "2"}
    result = service._parse_response({**body, "usage": usage}, filename=None, mime_type=None)
    assert result.raw["usage"] == {}
    result = service._parse_response(body, filename=None, mime_type=None)
    assert "usage" not in result.raw


@pytest.mark.parametrize(("reason", "content"), [
    ("length", '{"scene_summary":"截断"}'),
    (None, '{"scene_summary":"缺少终态"}'),
    ("stop", "   "),
    ("stop", '{"confidence": 0.99}'),
])
def test_vision_rejects_incomplete_response_without_budget_scope(reason, content):
    async def run():
        body = {"choices": [{"finish_reason": reason, "message": {"content": content}}]}
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
        async with httpx.AsyncClient(transport=transport) as client:
            result = await DeepSeekVisionService(deepseek_settings(), client=client).analyze(b"image")
        assert result.confidence == 0
        assert result.raw["error_type"] == "ValueError"

    asyncio.run(run())


@pytest.mark.parametrize('mode', ['missing_usage', 'invalid_usage', 'overrun', 'missing_finish', 'truncated'])
def test_process_budget_stops_on_uncertain_vision_response_without_ledger(mode):
    async def run():
        calls = []
        settings = deepseek_settings(provider_budget_enabled=True, vision_max_tokens=32)
        async def handler(_request):
            calls.append(1)
            body = {'usage': {'prompt_tokens': 2, 'completion_tokens': 1, 'total_tokens': 3},
                    'choices': [{'finish_reason': 'stop', 'message': {'content': '{"scene_summary":"测试"}'}}]}
            if mode == 'missing_usage':
                del body['usage']
            elif mode == 'invalid_usage':
                body['usage']['completion_tokens'] = True
            elif mode == 'overrun':
                body['usage']['completion_tokens'] = 33
            elif mode == 'missing_finish':
                del body['choices'][0]['finish_reason']
            else:
                body['choices'][0]['finish_reason'] = 'length'
            return httpx.Response(200, json=body)
        budget = ProviderBudget(enabled=True, provider_call_limit=5, vision_request_limit=5, vision_output_limit=100)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(settings, client=client)
            with provider_budget_scope(budget):
                assert (await service.analyze(b'first')).confidence == 0
                with pytest.raises(ProviderBudgetExceeded):
                    await service.analyze(b'second')
        assert budget.snapshot().stopped and len(calls) == 1
    asyncio.run(run())


@pytest.mark.parametrize("disabled_scope", [False, True])
def test_enabled_budget_requires_scope_before_vision_http(disabled_scope):
    async def run():
        calls = []
        async def handler(_request):
            calls.append(1)
            return httpx.Response(200)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(provider_budget_enabled=True), client=client)
            with provider_budget_scope(ProviderBudget(enabled=False) if disabled_scope else None):
                with pytest.raises(ProviderBudgetExceeded):
                    await service.analyze(b"image")
        assert not calls
    asyncio.run(run())


def test_deepseek_vision_service_ignores_empty_detected_text_array() -> None:
    async def run():
        async def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": json.dumps(
                                    {
                                        "scene_summary": "图片中有大型佛像和山体背景。",
                                        "detected_text": [],
                                        "candidate_attractions": ["灵山大佛"],
                                        "visual_tags": ["佛像"],
                                        "query_hints": ["灵山大佛 正面"],
                                        "confidence": 0.9,
                                    },
                                    ensure_ascii=False,
                                )
                            }
                        }
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client)
            return await service.analyze(b"fake-image", filename="buddha.jpg")

    result = asyncio.run(run())

    assert result.detected_text == ""
    assert "[]" not in result.as_retrieval_query("这张图是什么景点")
    assert "灵山大佛" in result.as_retrieval_query("这张图是什么景点")


def test_deepseek_vision_service_falls_back_when_configuration_missing() -> None:
    service = DeepSeekVisionService(deepseek_settings(vision_api_key=""))

    async def run():
        return await service.analyze(b"fake-image", filename="unknown.jpg")

    result = asyncio.run(run())

    assert result.provider == "deepseek"
    assert result.confidence == 0.0
    assert "配置不完整" in result.scene_summary
    assert "unknown.jpg" in result.as_retrieval_query()


def test_deepseek_vision_service_fallback_records_provider_error() -> None:
    async def run():
        async def handler(_: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("slow provider")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client)
            return await service.analyze(b"fake-image", filename="slow.jpg")

    result = asyncio.run(run())

    assert result.provider == "deepseek"
    assert result.confidence == 0.0
    assert "暂时不可用" in result.scene_summary
    assert result.raw["error_type"] == "ReadTimeout"
    assert result.raw["error_message"] == "DeepSeek vision request timed out."


def test_timeout_latches_budget_and_blocks_next_call():
    async def run():
        calls = 0
        async def handler(_):
            nonlocal calls
            calls += 1
            raise httpx.ReadTimeout("unknown outcome")

        budget = ProviderBudget(enabled=True, provider_call_limit=5, vision_request_limit=5,
                                vision_output_limit=2048, llm_output_limit=512)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = DeepSeekVisionService(deepseek_settings(), client=client)
            with provider_budget_scope(budget):
                result = await service.analyze(b"image")
                assert result.confidence == 0
                with pytest.raises(ProviderBudgetExceeded):
                    await service.analyze(b"image")
                with pytest.raises(ProviderBudgetExceeded):
                    budget.reserve_llm(1)
        assert calls == 1
        assert budget.snapshot().stopped
    asyncio.run(run())
