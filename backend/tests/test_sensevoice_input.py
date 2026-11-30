import asyncio
import io
import wave

import numpy as np

from app.core.config import Settings
from app.services.asr.local_sensevoice import LocalSenseVoiceASRService


def wav(samples):
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(np.asarray(samples, dtype="<i2").tobytes())
    return output.getvalue()


def test_silence_does_not_reach_recognizer(monkeypatch):
    service = LocalSenseVoiceASRService(Settings())
    def reject_call(_):
        raise AssertionError("silence reached recognizer")
    monkeypatch.setattr(service, "_transcribe_wav", reject_call)
    result = asyncio.run(service.transcribe(wav(np.zeros(16000))))
    assert result.text == ""
    assert result.needs_confirmation
    assert "未检测到有效语音" in result.error_message


def test_punctuation_only_does_not_become_a_transcript(monkeypatch):
    service = LocalSenseVoiceASRService(Settings())
    monkeypatch.setattr(service, "_transcribe_wav", lambda _: {"text": "。", "event": "Speech"})
    result = asyncio.run(service.transcribe(wav(np.ones(16000) * 500)))
    assert result.text == ""
    assert result.needs_confirmation


def test_short_speech_keeps_existing_confirmation_behavior(monkeypatch):
    service = LocalSenseVoiceASRService(Settings())
    monkeypatch.setattr(service, "_transcribe_wav", lambda _: {"text": "嗯", "event": "Speech"})
    result = asyncio.run(service.transcribe(wav(np.ones(16000) * 500)))
    assert result.text == "嗯"
    assert result.needs_confirmation
