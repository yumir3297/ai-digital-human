from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.core.config import Settings
from app.services.asr.bailian import BailianASRService


def asr_settings(**overrides) -> Settings:
    values = {
        "asr_provider": "bailian",
        "asr_api_key": "test-asr-key",
        "asr_model": "fun-asr",
        "asr_base_url": "https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription",
        "asr_task_url": "https://dashscope.aliyuncs.com/api/v1/tasks",
        "asr_vocabulary_id": "vocab-lingshan",
        "asr_timeout_seconds": 3,
        "asr_poll_interval_seconds": 0.01,
    }
    values.update(overrides)
    return Settings(**values)


def test_bailian_asr_submits_task_and_reads_transcription_url() -> None:
    async def run():
        async def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                assert request.url == "https://dashscope.aliyuncs.com/api/v1/services/audio/asr/transcription"
                assert request.headers["authorization"] == "Bearer test-asr-key"
                assert request.headers["x-dashscope-async"] == "enable"
                payload = json.loads(request.content)
                assert payload["model"] == "fun-asr"
                assert payload["input"]["file_urls"] == ["https://public.example.com/audio.webm"]
                assert payload["parameters"]["vocabulary_id"] == "vocab-lingshan"
                return httpx.Response(200, json={"output": {"task_id": "task-1"}})

            if str(request.url).endswith("/api/v1/tasks/task-1"):
                return httpx.Response(
                    200,
                    json={
                        "output": {
                            "task_status": "SUCCEEDED",
                            "results": [
                                {
                                    "transcription_url": "https://result.example.com/task-1.json",
                                }
                            ],
                        }
                    },
                )

            if str(request.url) == "https://result.example.com/task-1.json":
                return httpx.Response(
                    200,
                    json={"transcripts": [{"text": "灵山大佛有八十八米高"}]},
                )

            raise AssertionError(f"Unexpected request: {request.method} {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = BailianASRService(asr_settings(), client=client)
            return await service.transcribe("https://public.example.com/audio.webm")

    result = asyncio.run(run())

    assert result.provider == "bailian"
    assert result.text == "灵山大佛有八十八米高"
    assert result.confidence == 0.78
    assert result.confidence_source == "heuristic"
    assert result.needs_confirmation is True


def test_bailian_asr_reports_unavailable_for_raw_bytes() -> None:
    service = BailianASRService(asr_settings())

    async def run():
        return await service.transcribe(b"local-webm-bytes")

    result = asyncio.run(run())

    assert result.provider == "bailian_unavailable"
    assert result.confidence_source == "unavailable"
    assert result.needs_confirmation is True
    assert "公网访问" in result.error_message


@pytest.mark.parametrize("field", ["asr_api_key", "asr_model", "asr_base_url", "asr_task_url"])
def test_bailian_asr_configuration_matches_readiness_predicate(field: str) -> None:
    settings = asr_settings(**{field: "   "})
    service = BailianASRService(settings)

    assert settings.bailian_asr_ready is False
    assert service._is_configured() is False
    result = asyncio.run(service.transcribe("https://public.example.com/audio.webm"))
    assert result.provider == "bailian_unavailable"
    assert result.error_message == "百炼 ASR 配置不完整。"


@pytest.mark.parametrize("status", ["FAILED", "CANCELED", "CANCELLED"])
def test_bailian_asr_task_failure_does_not_expose_upstream_message(status, caplog) -> None:
    marker = "synthetic-secret-upstream-diagnostic"

    async def handler(request):
        if request.method == "POST":
            return httpx.Response(200, json={"output": {"task_id": "task-1"}})
        return httpx.Response(200, json={"output": {"task_status": status, "message": marker}, "message": marker})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await BailianASRService(asr_settings(), client=client).transcribe("https://audio.invalid/test")

    result = asyncio.run(run())
    assert result.provider == "bailian_unavailable"
    assert result.error_message == "百炼 ASR 暂时不可用。"
    assert marker not in caplog.text


def test_bailian_asr_exception_details_and_type_are_not_exposed(caplog) -> None:
    class SyntheticSecretException(Exception):
        pass

    async def handler(request):
        raise SyntheticSecretException("synthetic-secret-exception")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await BailianASRService(asr_settings(), client=client).transcribe("https://audio.invalid/test")

    result = asyncio.run(run())
    assert result.error_message == "百炼 ASR 暂时不可用。"
    assert "synthetic-secret" not in caplog.text
    assert "SyntheticSecretException" not in caplog.text


@pytest.mark.parametrize("failure, expected", [
    ("http", "百炼 ASR 返回 HTTP 503。"),
    ("timeout", "百炼 ASR 请求超时。"),
    ("network", "百炼 ASR 网络请求失败。"),
])
def test_bailian_asr_preserves_actionable_errors(failure, expected) -> None:
    async def handler(request):
        if failure == "http":
            return httpx.Response(503, text="synthetic-secret")
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic-secret", request=request)
        raise httpx.ConnectError("synthetic-secret", request=request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await BailianASRService(asr_settings(), client=client).transcribe("https://audio.invalid/test")

    assert asyncio.run(run()).error_message == expected


def test_bailian_asr_propagates_cancellation() -> None:
    async def handler(request):
        raise asyncio.CancelledError()

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await BailianASRService(asr_settings(), client=client).transcribe("https://audio.invalid/test")

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run())
