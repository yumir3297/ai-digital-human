import asyncio
import logging

import httpx
import pytest

from app.core.logging import configure_logging, private_provider_http_logs
from app.services.asr.bailian import BailianASRService
from app.services.tts.bailian import BailianTTSService
from app.tests.test_asr_bailian import asr_settings
from app.tests.test_tts_bailian import MP3_AUDIO
import app.services.tts.bailian as tts_module


MARKER = "synthetic-private-marker"


def response(status, **kwargs):
    return httpx.Response(status, extensions={"reason_phrase": MARKER.encode()}, **kwargs)


@pytest.mark.parametrize("failure", [False, True])
def test_asr_result_download_client_logs_are_private(caplog, failure):
    configure_logging()
    caplog.set_level(logging.DEBUG)

    async def handler(request):
        if request.method == "POST":
            return response(200, json={"output": {"task_id": MARKER}})
        if "/tasks/" in request.url.path:
            return response(200, json={"output": {"task_status": "SUCCEEDED", "results": [{"transcription_url": f"https://media.invalid/{MARKER}?token={MARKER}"}]}})
        return response(503 if failure else 200, json={"text": "synthetic transcript"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await BailianASRService(asr_settings(), client=client).transcribe("https://audio.invalid/input")

    result = asyncio.run(run())
    assert result.provider == ("bailian_unavailable" if failure else "bailian")
    if failure:
        assert "status=503" in caplog.text
    assert MARKER not in caplog.text


@pytest.mark.parametrize("mode", ["native_download", "native_download_failure", "native_failure", "compatible_failure"])
def test_tts_http_client_logs_are_private(monkeypatch, caplog, mode):
    configure_logging()
    caplog.set_level(logging.DEBUG)
    original = httpx.AsyncClient

    async def handler(request):
        if mode.startswith("native_download") and request.method == "POST":
            return response(200, json={"output": {"audio_url": f"https://media.invalid/{MARKER}?token={MARKER}"}})
        if mode.startswith("native_download"):
            return response(503 if mode.endswith("failure") else 200, content=MP3_AUDIO)
        return response(403, json={"message": MARKER})

    monkeypatch.setattr(tts_module.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handler)))
    service = BailianTTSService(api_key="synthetic", base_url="https://tts.invalid", use_compatible_api=mode == "compatible_failure")
    result = asyncio.run(service.synthesize("synthetic text"))
    assert result.provider == ("bailian" if mode == "native_download" else "bailian_unavailable")
    if mode != "native_download":
        assert f"status={503 if mode == 'native_download_failure' else 403}" in caplog.text
    assert MARKER not in caplog.text


def test_private_scope_is_concurrent_and_does_not_depend_on_root_handlers(caplog):
    caplog.set_level(logging.DEBUG)
    client_logger = logging.getLogger("httpx")
    core_logger = logging.getLogger("httpcore.http11")
    records = []

    class Capture(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    handler = Capture()
    client_logger.addHandler(handler)
    core_logger.addHandler(handler)
    previous = (client_logger.propagate, core_logger.propagate)
    client_logger.propagate = core_logger.propagate = False

    async def run():
        entered = asyncio.Event()
        finished = asyncio.Event()

        async def private():
            with private_provider_http_logs():
                entered.set()
                await finished.wait()
                client_logger.info(MARKER)
                core_logger.debug(MARKER)
                logging.getLogger("application").info("safe application event")

        async def ordinary():
            await entered.wait()
            client_logger.info("ordinary client event")
            core_logger.debug("ordinary core event")
            finished.set()

        await asyncio.gather(private(), ordinary())
        client_logger.info("after private event")

    try:
        asyncio.run(run())
    finally:
        client_logger.removeHandler(handler)
        core_logger.removeHandler(handler)
        client_logger.propagate, core_logger.propagate = previous

    assert records == ["ordinary client event", "ordinary core event", "after private event"]
    assert "safe application event" in caplog.text


def test_private_scope_restores_after_exception(caplog):
    caplog.set_level(logging.INFO)
    with pytest.raises(RuntimeError):
        with private_provider_http_logs():
            raise RuntimeError("synthetic")
    logging.getLogger("httpx").info("ordinary after exception")
    assert "ordinary after exception" in caplog.text
