import asyncio
import base64
import logging

import httpx
import pytest

import app.services.tts.bailian as bailian
from app.services.tts.bailian import BailianTTSService
from app.services.tts.base import TTSAudio


# Two MPEG-2 Layer III silence frames at 24 kHz / 32 kbps (96 bytes each).
MP3_AUDIO = (b"\xff\xf3\x44\xc0" + bytes(92)) * 2
MP3_BASE64 = base64.b64encode(MP3_AUDIO).decode("ascii")
ID3_TAG = b"ID3\x04\x00\x00\x00\x00\x01\x11TIT2\x00\x00\x00\x05\x00\x00\x00test" + bytes(130)


class FakeResponse:
    def __init__(self, content: bytes):
        self.content = content

    def raise_for_status(self):
        return None


class FakeClient:
    def __init__(self, content: bytes = MP3_AUDIO):
        self.content = content
        self.requested_url = ""

    async def get(self, url: str):
        self.requested_url = url
        return FakeResponse(self.content)


@pytest.mark.parametrize(
    "audio",
    [MP3_BASE64, {"data": MP3_BASE64}, {"base64": MP3_BASE64}, f"data:audio/mp3;base64,{MP3_BASE64}"],
    ids=["plain", "data", "base64", "data-uri"],
)
def test_bailian_resolves_inline_audio_shapes(audio) -> None:
    service = BailianTTSService(api_key="test")
    encoded = asyncio.run(service._resolve_audio_data({"output": {"audio": audio}}, FakeClient()))
    assert encoded == MP3_BASE64


def test_bailian_accepts_wrapped_unpadded_inline_audio_with_duration(monkeypatch) -> None:
    original_client = httpx.AsyncClient
    encoded_audio = base64.b64encode(ID3_TAG + MP3_AUDIO).decode("ascii").rstrip("=")
    wrapped_audio = f"{encoded_audio[:60]}\n{encoded_audio[60:]}"

    async def handler(request):
        return httpx.Response(200, json={"output": {"audio": wrapped_audio, "duration_ms": 1234}})

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    service = BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid")
    result = asyncio.run(service.synthesize("text"))
    assert result.duration_ms == 1234 and result.provider == "bailian"
    assert base64.b64decode(result.base64_audio, validate=True) == ID3_TAG + MP3_AUDIO


def test_bailian_downloads_audio_url() -> None:
    service = BailianTTSService(api_key="test")
    client = FakeClient()

    encoded = asyncio.run(
        service._resolve_audio_data(
            {"output": {"audio": {"url": "https://example.test/audio.mp3"}}},
            client,
        )
    )

    assert client.requested_url == "https://example.test/audio.mp3"
    assert base64.b64decode(encoded) == MP3_AUDIO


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
    assert result == TTSAudio("", 0, "bailian_unavailable")
    assert marker not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("mode", ["compatible", "native", "native_download"])
@pytest.mark.parametrize(
    ("content_type", "body"),
    [
        ("application/json", b'{"message":"synthetic-secret-diagnostic"}'),
        ("audio/mpeg", b'{"message":"synthetic-secret-diagnostic"}'),
        ("audio/mpeg", b""),
        (None, b""),
        ("application/octet-stream", b"<html>synthetic-secret-diagnostic</html>"),
        ("audio/mpeg", ID3_TAG),
        ("audio/mpeg", MP3_AUDIO[:40]),
        ("audio/mpeg", MP3_AUDIO[:96]),
        ("audio/mpeg", MP3_AUDIO[:100]),
    ],
    ids=["json", "mislabeled-json", "empty-audio", "empty-no-type", "html", "id3-only",
         "truncated-frame", "single-frame", "truncated-second-frame"],
)
def test_bailian_rejects_success_responses_without_audio(monkeypatch, caplog, mode, content_type, body) -> None:
    marker = "synthetic-secret-diagnostic"
    download_url = f"https://audio.invalid/{marker}?token={marker}"
    caplog.set_level(logging.INFO)
    original_client = httpx.AsyncClient
    requests = []

    async def handler(request):
        requests.append(request.method)
        if mode == "native_download" and request.method == "POST":
            return httpx.Response(200, json={"output": {"audio": {"data": "", "url": download_url}}})
        headers = {"content-type": content_type} if content_type is not None else {}
        return httpx.Response(200, content=body, headers=headers)

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    service = BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid", use_compatible_api=mode == "compatible")
    result = asyncio.run(service.synthesize(marker))
    assert result == TTSAudio("", 0, "bailian_unavailable")
    assert requests == (["POST", "GET"] if mode == "native_download" else ["POST"])
    assert marker not in caplog.text
    assert "success" not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


@pytest.mark.parametrize("compatible", [False, True])
@pytest.mark.parametrize("content_type", ["audio/mpeg", "application/octet-stream", None])
def test_bailian_accepts_mp3_binary_responses(monkeypatch, caplog, compatible, content_type) -> None:
    caplog.set_level(logging.INFO)
    original_client = httpx.AsyncClient

    async def handler(request):
        headers = {"content-type": content_type} if content_type is not None else {}
        return httpx.Response(200, content=ID3_TAG + MP3_AUDIO, headers=headers)

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    service = BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid", use_compatible_api=compatible)
    result = asyncio.run(service.synthesize("text"))
    assert result.duration_ms == 800
    assert result.provider == "bailian"
    assert base64.b64decode(result.base64_audio) == ID3_TAG + MP3_AUDIO
    if compatible:
        assert "Bailian TTS (compatible) success." in caplog.text


@pytest.mark.parametrize("audio", ["not base64!", "YWJj", "data:audio/mpeg;base64,", None])
def test_bailian_rejects_invalid_inline_audio(monkeypatch, audio) -> None:
    original_client = httpx.AsyncClient

    async def handler(request):
        return httpx.Response(200, json={"output": {"audio": audio, "duration_ms": 1234}})

    monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(handler)))
    service = BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid")
    assert asyncio.run(service.synthesize("text")) == TTSAudio("", 0, "bailian_unavailable")


@pytest.mark.parametrize("mode", ["compatible", "native", "native_download"])
def test_bailian_tts_propagates_cancellation(monkeypatch, caplog, mode) -> None:
    original_client = httpx.AsyncClient

    async def run():
        entered = asyncio.Event()

        async def handler(request):
            if mode == "native_download" and request.method == "POST":
                return httpx.Response(200, json={"output": {"audio_url": "https://audio.invalid/cancel.mp3"}})
            entered.set()
            await asyncio.Future()

        client = original_client(transport=httpx.MockTransport(handler))
        monkeypatch.setattr(bailian.httpx, "AsyncClient", lambda **kwargs: client)
        service = BailianTTSService(api_key="synthetic-key", base_url="https://tts.invalid", use_compatible_api=mode == "compatible")
        task = asyncio.create_task(service.synthesize("text"))
        await asyncio.wait_for(entered.wait(), timeout=1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client.is_closed

    asyncio.run(run())
    assert not caplog.records
