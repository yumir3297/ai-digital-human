import asyncio
import base64

import httpx
import pytest

import app.services.tts.bailian as bailian
from app.services.tts.bailian import BailianTTSService


class FakeResponse:
    def __init__(self, content: bytes):
        self.content = content

    def raise_for_status(self):
        return None


class FakeClient:
    def __init__(self, content: bytes = b"audio-bytes"):
        self.content = content
        self.requested_url = ""

    async def get(self, url: str):
        self.requested_url = url
        return FakeResponse(self.content)


def test_bailian_resolves_inline_audio_shapes() -> None:
    service = BailianTTSService(api_key="test")
    client = FakeClient()

    plain = asyncio.run(
        service._resolve_audio_data({"output": {"audio": "YWJj"}}, client)
    )
    nested = asyncio.run(
        service._resolve_audio_data(
            {"output": {"audio": {"data": "ZGVm"}}},
            client,
        )
    )
    data_uri = asyncio.run(
        service._resolve_audio_data(
            {"output": {"audio": "data:audio/mp3;base64,Z2hp"}},
            client,
        )
    )

    assert plain == "YWJj"
    assert nested == "ZGVm"
    assert data_uri == "Z2hp"


def test_bailian_downloads_audio_url() -> None:
    service = BailianTTSService(api_key="test")
    client = FakeClient(content=b"downloaded-audio")

    encoded = asyncio.run(
        service._resolve_audio_data(
            {"output": {"audio": {"url": "https://example.test/audio.mp3"}}},
            client,
        )
    )

    assert client.requested_url == "https://example.test/audio.mp3"
    assert base64.b64decode(encoded) == b"downloaded-audio"


def test_bailian_extracts_duration_when_available() -> None:
    assert BailianTTSService._extract_duration_ms(
        {"output": {"duration_ms": 1234}}
    ) == 1234
    assert BailianTTSService._extract_duration_ms(
        {"output": {"duration": 1.5}}
    ) == 1500


def test_bailian_uses_current_speech_synthesizer_endpoint() -> None:
    service = BailianTTSService(api_key="test")

    assert service.base_url.endswith("/services/audio/tts/SpeechSynthesizer")
    assert service.model == "cosyvoice-v3-flash"
    assert service.voice == "longwan_v3"


@pytest.mark.parametrize("compatible", [False, True])
@pytest.mark.parametrize("failure", ["json", "text", "exception", "download"])
def test_bailian_tts_failures_do_not_log_upstream_details(monkeypatch, caplog, compatible, failure) -> None:
    marker = "synthetic-secret-diagnostic"
    original_client = httpx.AsyncClient

    async def handler(request):
        if failure == "exception":
            raise RuntimeError(marker)
        if failure == "download" and request.method == "POST":
            return httpx.Response(200, json={"output": {"audio_url": f"https://audio.invalid/{marker}"}})
        if failure == "download":
            raise httpx.ConnectError(marker, request=request)
        if failure == "json":
            return httpx.Response(403, json={"code": marker, "message": marker, "request_id": marker})
        return httpx.Response(502, text=marker)

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    service = BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid", use_compatible_api=compatible)
    result = asyncio.run(service.synthesize("synthetic text"))
    if compatible and failure == "download":
        assert result.provider == "bailian"
    else:
        assert result.provider == "bailian_unavailable"
    assert marker not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_bailian_tts_no_audio_does_not_log_upstream_fields(monkeypatch, caplog) -> None:
    marker = "synthetic-secret-diagnostic"
    original_client = httpx.AsyncClient

    async def handler(request):
        return httpx.Response(200, json={"code": marker, "message": marker, "request_id": marker})

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    result = asyncio.run(BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid").synthesize("text"))
    assert result.provider == "bailian_unavailable"
    assert marker not in caplog.text


@pytest.mark.parametrize("compatible", [False, True])
def test_bailian_tts_propagates_cancellation(monkeypatch, compatible) -> None:
    original_client = httpx.AsyncClient

    async def handler(request):
        raise asyncio.CancelledError()

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid", use_compatible_api=compatible).synthesize("text"))
