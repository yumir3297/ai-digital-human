from __future__ import annotations

import asyncio
from contextvars import ContextVar
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from app.api import chat as chat_api
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session_factory
from app.services.qa.stream_events import StreamEvent, SSEClosing, sse_producer_cleanup, run_protected_cleanup
from app.services.capacity import CapacityLimiter


class _FakePipeline:
    async def stream_chat(self, _payload):
        yield StreamEvent(type="text", data={"text": "测试回答", "is_complete": True})
        yield StreamEvent(type="done", data={"chat_log_id": 1})


class _FakeSession:
    def __init__(self):
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        await self.close()
        return False

    async def close(self):
        self.closed = True


def _build_client(monkeypatch, *, fail_build: bool = False) -> TestClient:
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")

    def override_session_factory():
        return _FakeSession

    def override_settings() -> Settings:
        return Settings(llm_provider="stub", tts_provider="stub")

    async def fake_build_pipeline(*_args, **_kwargs):
        if fail_build:
            raise RuntimeError("build failed")
        return _FakePipeline()

    app.dependency_overrides[get_db_session_factory] = override_session_factory
    app.dependency_overrides[get_app_settings] = override_settings
    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)
    return TestClient(app)


def test_stream_sends_status_before_answer(monkeypatch) -> None:
    response = _build_client(monkeypatch).post(
        "/api/chat/stream",
        json={"query": "介绍灵山", "session_id": "stream-order", "text_only": True},
    )

    assert response.status_code == 200
    body = response.text
    assert body.index("event: status") < body.index("event: text") < body.index("event: done")
    assert "正在准备导览知识" in body


def test_tourist_stream_rejects_guide_loop_context(monkeypatch) -> None:
    client = _build_client(monkeypatch)
    client.app.dependency_overrides[get_app_settings] = lambda: Settings(
        app_env="development", guide_loop_pilot_enabled=True, llm_provider="stub", tts_provider="stub"
    )
    response = client.post(
        "/api/chat/stream",
        json={"query": "测试问题", "session_id": "pilot", "text_only": True,
              "guide_loop": {"poi_id": "bathing"}},
    )
    assert response.status_code == 403
    assert "event: text" not in response.text


def test_stream_converts_pipeline_failure_to_sse_error(monkeypatch) -> None:
    response = _build_client(monkeypatch, fail_build=True).post(
        "/api/chat/stream",
        json={"query": "介绍灵山", "session_id": "stream-error", "text_only": True},
    )

    assert response.status_code == 200
    assert "event: status" in response.text
    assert "event: error" in response.text
    assert "导览服务处理回答时发生错误" in response.text


def test_stream_does_not_print_private_user_question(monkeypatch, capsys) -> None:
    response = _build_client(monkeypatch).post(
        "/api/chat/stream", json={"query": "私密问题甲乙", "session_id": "private-session", "text_only": True}
    )
    assert response.status_code == 200
    assert "私密问题甲乙" not in capsys.readouterr().out


def test_heartbeat_keeps_stream_open_without_cancelling_slow_generator() -> None:
    async def run():
        async def slow():
            yield b"first\n\n"
            await asyncio.sleep(0.04)
            yield b"last\n\n"

        return [chunk async for chunk in chat_api.with_sse_heartbeat(slow(), interval=0.01)]

    chunks = asyncio.run(run())
    assert chunks[0] == b"first\n\n"
    assert chunks[-1] == b"last\n\n"
    assert any(chunk.startswith(b":") for chunk in chunks[1:-1])


def test_heartbeat_closes_pending_producer_on_client_stop() -> None:
    async def run():
        cancelled = asyncio.Event()

        async def producer():
            try:
                yield b"first\n\n"
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        stream = chat_api.with_sse_heartbeat(producer(), interval=0.01)
        assert await anext(stream) == b"first\n\n"
        assert (await anext(stream)).startswith(b":")
        await stream.aclose()
        assert cancelled.is_set()

    asyncio.run(run())


def test_heartbeat_keeps_source_generator_in_one_context_across_yields() -> None:
    async def run():
        request_state = ContextVar("heartbeat_request_state", default=None)

        async def source():
            token = request_state.set("active-request")
            try:
                yield b"first\n\n"
                await asyncio.sleep(0.02)
                assert request_state.get() == "active-request"
                yield b"last\n\n"
            finally:
                request_state.reset(token)

        return [chunk async for chunk in chat_api.with_sse_heartbeat(source(), interval=0.005)]

    chunks = asyncio.run(run())
    assert chunks[0] == b"first\n\n"
    assert chunks[-1] == b"last\n\n"


def test_heartbeat_unmarked_natural_cleanup_is_not_guaranteed() -> None:
    async def run():
        started = asyncio.Event()
        interrupted = asyncio.Event()

        async def source():
            try:
                yield b"first"
            finally:
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    interrupted.set()
                    raise

        stream = chat_api.with_sse_heartbeat(source())
        assert await anext(stream) == b"first"
        await started.wait()
        await asyncio.wait_for(stream.aclose(), 0.15)
        assert interrupted.is_set()

    asyncio.run(run())


def test_protected_cleanup_preserves_cancellation_when_close_fails() -> None:
    async def run():
        started, release = asyncio.Event(), asyncio.Event()

        async def close():
            started.set()
            await release.wait()
            raise RuntimeError("close failed")

        waiter = asyncio.create_task(run_protected_cleanup(close()))
        await started.wait()
        waiter.cancel()
        await asyncio.sleep(0)
        release.set()
        try:
            await waiter
        except asyncio.CancelledError as exc:
            assert isinstance(exc.__cause__, RuntimeError)
        else:
            raise AssertionError("cancellation was lost")

    asyncio.run(run())


def test_heartbeat_marked_cleanup_keeps_context_and_survives_repeated_cancel() -> None:
    async def run():
        state = ContextVar("cleanup_context", default=None)
        started, release, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()

        async def source():
            token = state.set("producer")
            try:
                yield b"first"
            finally:
                with sse_producer_cleanup():
                    started.set()
                    await release.wait()
                    assert state.get() == "producer"
                    state.reset(token)
                    cleaned.set()

        stream = chat_api.with_sse_heartbeat(source())
        assert await anext(stream) == b"first"
        await started.wait()
        closer = asyncio.create_task(stream.aclose())
        await asyncio.sleep(0)
        closer.cancel()
        await asyncio.sleep(0)
        closer.cancel()
        await asyncio.sleep(0)
        assert not closer.done()
        release.set()
        try:
            await closer
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("cancellation must propagate")
        assert cleaned.is_set()

    asyncio.run(run())


def test_heartbeat_nested_iterator_close_on_natural_completion() -> None:
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        state = ContextVar("nested_close_context", default=None)
        cleaned = []

        class Source:
            def __aiter__(self):
                return self

            async def __anext__(self):
                raise StopAsyncIteration

            async def aclose(self):
                assert state.get() == "producer"
                started.set()
                await release.wait()
                cleaned.append(True)

        async def source():
            token = state.set("producer")
            try:
                async with SSEClosing(Source()) as nested:
                    async for item in nested:
                        yield item
            finally:
                state.reset(token)

        stream = chat_api.with_sse_heartbeat(source(), interval=0.01)
        assert (await anext(stream)).startswith(b":")
        await started.wait()
        closer = asyncio.create_task(stream.aclose())
        await asyncio.sleep(0)
        assert not closer.done()
        release.set()
        await closer
        assert cleaned == [True]

    asyncio.run(run())


def test_child_task_cleanup_marker_does_not_hide_parent_business_wait() -> None:
    async def run():
        started, release = asyncio.Event(), asyncio.Event()
        children = []

        async def child():
            with sse_producer_cleanup():
                started.set()
                await release.wait()

        async def source():
            task = asyncio.create_task(child())
            children.append(task)
            try:
                yield b"first"
                await asyncio.Event().wait()
            finally:
                release.set()
                await task

        stream = chat_api.with_sse_heartbeat(source())
        assert await anext(stream) == b"first"
        await started.wait()
        await asyncio.wait_for(stream.aclose(), 0.15)
        assert children[0].done()

    asyncio.run(run())


def test_chat_rejects_over_capacity_before_starting_stream(monkeypatch) -> None:
    client = _build_client(monkeypatch)
    limiter = CapacityLimiter({"chat": 1})
    lease = limiter.try_acquire("chat")
    client.app.state.guide_capacity = limiter
    try:
        response = client.post("/api/chat/stream", json={"query": "问题", "session_id": "s"})
        assert response.status_code == 429
        assert "服务繁忙" in response.json()["detail"]
    finally:
        lease.release()


def test_chat_capacity_is_released_after_success_and_failure(monkeypatch) -> None:
    client = _build_client(monkeypatch, fail_build=True)
    client.app.state.guide_capacity = CapacityLimiter({"chat": 1})
    payload = {"query": "问题", "session_id": "s"}
    first = client.post("/api/chat/stream", json=payload)
    second = client.post("/api/chat/stream", json=payload)
    assert first.status_code == second.status_code == 200
    assert "event: error" in first.text


def test_chat_capacity_released_when_client_closes_stream() -> None:
    async def scenario():
        app = FastAPI()
        limiter = CapacityLimiter({"chat": 1})
        app.state.guide_capacity = limiter
        request = Request({"type": "http", "app": app, "headers": []})
        session = _FakeSession()
        response = await chat_api.stream_chat(
            chat_api.ChatRequest(query="问题", session_id="s"),
            request,
            session,
            Settings(),
            session_factory=_FakeSession,
        )
        assert limiter.try_acquire("chat") is None
        await anext(response.body_iterator)
        await response.body_iterator.aclose()
        assert session.closed
        lease = limiter.try_acquire("chat")
        assert lease is not None
        lease.release()
    asyncio.run(scenario())


def test_stream_owns_and_closes_its_session_and_releases_capacity_on_cancel() -> None:
    async def scenario():
        app = FastAPI()
        limiter = CapacityLimiter({"chat": 1})
        app.state.guide_capacity = limiter
        request = Request({"type": "http", "app": app, "headers": []})
        dependency_session = _FakeSession()
        states = {"entered": 0, "exited": 0}

        class _OwnedSessionContext:
            async def __aenter__(self):
                states["entered"] += 1
                return object()

            async def __aexit__(self, *_args):
                states["exited"] += 1
                return False

        async def fake_build_pipeline(_session, *_args, **_kwargs):
            return _FakePipeline()

        import app.api.chat as chat_module
        original_build = chat_module.build_pipeline
        chat_module.build_pipeline = fake_build_pipeline
        try:
            response = await chat_module.stream_chat(
                chat_module.ChatRequest(query="问题", session_id="s", text_only=True),
                request,
                dependency_session,
                Settings(),
                session_factory=lambda: _OwnedSessionContext(),
            )
            iterator = response.body_iterator
            assert "event: status" in (await anext(iterator)).decode()
            await iterator.aclose()
            assert states["entered"] == states["exited"]
            assert dependency_session.closed
            lease = limiter.try_acquire("chat")
            assert lease is not None
            lease.release()
        finally:
            chat_module.build_pipeline = original_build

    asyncio.run(scenario())


def test_stream_closes_pipeline_before_owned_session_on_cancel() -> None:
    import app.api.chat as chat_module

    async def scenario():
        app = FastAPI()
        request = Request({"type": "http", "app": app, "headers": []})
        order = []
        pipeline_closed = asyncio.Event()
        pipeline_ready = asyncio.Event()

        class _OwnedSessionContext:
            async def __aenter__(self):
                order.append("session-enter")
                return object()

            async def __aexit__(self, *_args):
                order.append("session-exit")
                return False

        class _GatedPipeline:
            async def stream_chat(self, _payload):
                try:
                    pipeline_ready.set()
                    yield StreamEvent(type="text", data={"text": "部分", "is_complete": False})
                    await asyncio.Event().wait()
                finally:
                    order.append("pipeline-finally")
                    pipeline_closed.set()

        async def fake_build_pipeline(_session, *_args, **_kwargs):
            order.append("build")
            return _GatedPipeline()

        original_build = chat_module.build_pipeline
        chat_module.build_pipeline = fake_build_pipeline
        try:
            response = await chat_module._stream_chat(
                chat_module.ChatRequest(query="问题", session_id="s", text_only=True),
                request,
                _FakeSession(),
                Settings(),
                session_factory=lambda: _OwnedSessionContext(),
            )
            iterator = response.body_iterator
            assert "event: status" in (await anext(iterator)).decode()
            text_chunk = await anext(iterator)
            assert b"event: text" in text_chunk
            await pipeline_ready.wait()
            # Consumer cancellation/backpressure: closing the stream must finish
            # the pipeline generator before the owned DB session exits.
            await iterator.aclose()
            assert pipeline_closed.is_set()
            assert order == ["session-enter", "build", "pipeline-finally", "session-exit"]
        finally:
            chat_module.build_pipeline = original_build

    asyncio.run(scenario())
