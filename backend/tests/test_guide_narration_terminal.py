"""Narration must only be spoken/cached after a reliable terminal event.

These tests drive ``app.api.guide._generate`` through a fake pipeline so the
fast-path and LLM event shapes can be exercised without starting FastAPI or a
real model.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

# Keep the import lightweight: narration tests only need build_pipeline, and
# the real chat module pulls in the whole RAG/LLM stack. The stub only lives
# while guide.py is imported, so other test modules still see the real module.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")


def _import_guide():
    """Load guide.py under a private name so the shared module cache stays clean."""
    guide_path = Path(__file__).resolve().parents[1] / "app" / "api" / "guide.py"
    spec = importlib.util.spec_from_file_location("_guide_narration_under_test", guide_path)
    assert spec is not None and spec.loader is not None
    guide_module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = guide_module

    inserted_stub = "app.api.chat" not in sys.modules
    chat_stub = None
    if inserted_stub:
        chat_stub = types.ModuleType("app.api.chat")

        async def _unpatched_build_pipeline(*args, **kwargs):
            raise AssertionError("tests must patch guide.build_pipeline")

        chat_stub.build_pipeline = _unpatched_build_pipeline
        sys.modules["app.api.chat"] = chat_stub
    try:
        spec.loader.exec_module(guide_module)
    finally:
        if inserted_stub:
            sys.modules.pop("app.api.chat", None)
            api_package = sys.modules.get("app.api")
            if api_package is not None and getattr(api_package, "chat", None) is chat_stub:
                delattr(api_package, "chat")
    return guide_module


guide = _import_guide()


def _event(event_type: str, **data):
    return SimpleNamespace(type=event_type, data=data)


def _text(text: str, *, complete: bool):
    return _event("text", text=text, is_complete=complete)


def _done(*, completion: str | None = "complete", degraded: bool = False, hit_level: str = "faq_exact"):
    data = {
        "chat_log_id": 1,
        "hit_level": hit_level,
        "total_ms": 10,
        "degraded": degraded,
        "provider": "local",
    }
    if completion is not None:
        data["completion"] = completion
    return _event("done", **data)


class _FakeTTS:
    def __init__(self, *, base64_audio: str = "YXVkaW8=", error: Exception | None = None):
        self.base64_audio = base64_audio
        self.error = error
        self.calls: list[str] = []

    async def synthesize(self, text: str):
        self.calls.append(text)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(
            base64_audio=self.base64_audio,
            duration_ms=1234 if self.base64_audio else 0,
            provider="stub",
        )


class _FakePipeline:
    def __init__(self, events, tts: _FakeTTS | None = None):
        self.events = events
        self.tts_service = tts or _FakeTTS()
        self.requests: list[object] = []

    async def stream_chat(self, request):
        self.requests.append(request)
        for item in self.events:
            if isinstance(item, BaseException):
                raise item
            yield item


class _FakeSession:
    async def get(self, model, primary_key):
        return SimpleNamespace(generation=1, indexed_generation=1)


class NarrationTerminalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        guide._NARRATION_CACHE.clear()
        guide._LOCK_REGISTRY.clear()
        self.session = _FakeSession()
        self.settings = SimpleNamespace(tts_voice="gentle-female", llm_model="test-model")

    def _builder(self, *pipelines):
        calls = {"count": 0}

        async def build(*args, **kwargs):
            index = min(calls["count"], len(pipelines) - 1)
            calls["count"] += 1
            return pipelines[index]

        return build, calls

    async def _narrate(self):
        return await guide.create_narration(
            guide.NarrationRequest(attraction="云台山"),
            session=self.session,
            settings=self.settings,
        )

    async def test_complete_faq_terminal_is_spoken_and_cached(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [
                _text("云台山以云海和瀑布闻名。", complete=True),
                _done(hit_level="faq_exact"),
            ],
            tts,
        )
        build, calls = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            first = await self._narrate()
            second = await self._narrate()

        self.assertTrue(first["available"])
        self.assertEqual(first["text"], "云台山以云海和瀑布闻名。")
        self.assertEqual(first["base64_audio"], "YXVkaW8=")
        self.assertEqual(first["reason"], "")
        self.assertFalse(first["cached"])
        self.assertEqual(tts.calls, ["云台山以云海和瀑布闻名。"])

        self.assertTrue(second["cached"])
        self.assertTrue(second["available"])
        self.assertEqual(calls["count"], 1)
        self.assertEqual(len(tts.calls), 1)

    async def test_truncated_stream_without_done_is_degraded(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [_text("这是一段被上游截断的讲解文本。", complete=True)],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertFalse(result["available"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["base64_audio"], "")
        self.assertEqual(result["reason"], "llm_incomplete")
        self.assertEqual(tts.calls, [])

    async def test_incomplete_terminal_is_degraded(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [
                _text("讲解还没有写完。", complete=False),
                _done(completion="incomplete"),
            ],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertFalse(result["available"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["reason"], "llm_incomplete")
        self.assertEqual(tts.calls, [])

    async def test_terminal_without_explicit_success_marker_is_degraded(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [
                _text("这段文本看起来完整，但 terminal 没有成功标记。", complete=True),
                _done(completion=None),
            ],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertFalse(result["available"])
        self.assertEqual(result["reason"], "llm_incomplete")
        self.assertEqual(tts.calls, [])

    async def test_degraded_terminal_is_not_narrated(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [
                _text("抱歉，我暂时没有找到可靠的景点资料。", complete=True),
                _done(degraded=True, hit_level="rag_insufficient"),
            ],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertFalse(result["available"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["reason"], "llm_unavailable")
        self.assertEqual(tts.calls, [])

    async def test_error_event_after_text_is_degraded(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [
                _text("讲解文本已经出现。", complete=True),
                _event("error", message="知识内容已更新，请重新提问。"),
            ],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertFalse(result["available"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["reason"], "llm_unavailable")
        self.assertEqual(tts.calls, [])

    async def test_stream_exception_after_text_is_degraded(self):
        tts = _FakeTTS()
        pipeline = _FakePipeline(
            [
                _text("讲解文本已经出现。", complete=True),
                RuntimeError("upstream stream failed"),
            ],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertFalse(result["available"])
        self.assertEqual(result["text"], "")
        self.assertEqual(result["reason"], "llm_unavailable")
        self.assertEqual(tts.calls, [])

    async def test_tts_failure_keeps_reliable_text_without_audio(self):
        tts = _FakeTTS(error=RuntimeError("tts offline"))
        pipeline = _FakePipeline(
            [
                _text("云台山以云海和瀑布闻名。", complete=True),
                _done(hit_level="faq_exact"),
            ],
            tts,
        )
        build, _ = self._builder(pipeline)

        with patch.object(guide, "build_pipeline", new=build):
            result = await self._narrate()

        self.assertTrue(result["available"])
        self.assertEqual(result["text"], "云台山以云海和瀑布闻名。")
        self.assertEqual(result["base64_audio"], "")
        self.assertEqual(result["reason"], "tts_unavailable")
        self.assertEqual(tts.calls, ["云台山以云海和瀑布闻名。"])

    async def test_failed_generation_is_not_cached(self):
        tts = _FakeTTS()
        truncated = _FakePipeline([_text("被截断的文本。", complete=True)], tts)
        successful = _FakePipeline(
            [
                _text("重新生成的完整讲解。", complete=True),
                _done(hit_level="faq_exact"),
            ],
            tts,
        )
        build, calls = self._builder(truncated, successful)

        with patch.object(guide, "build_pipeline", new=build):
            first = await self._narrate()
            second = await self._narrate()

        self.assertFalse(first["available"])
        self.assertTrue(second["available"])
        self.assertFalse(second["cached"])
        self.assertEqual(second["text"], "重新生成的完整讲解。")
        self.assertEqual(calls["count"], 2)


if __name__ == "__main__":
    unittest.main()
