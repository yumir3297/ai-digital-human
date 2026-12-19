"""Real ASGI-boundary disconnect and cleanup tests for chat SSE streams."""

from __future__ import annotations

import asyncio
import json
from contextlib import aclosing
from contextvars import ContextVar

import pytest
import httpx
from fastapi import FastAPI
from starlette.responses import ClientDisconnect

from app.api import chat as chat_api
from app.api.auth import create_admin_token
from app.api.guide_loop import router as guide_loop_router
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session_factory
from app.db import session as db_session
from app.services.capacity import CapacityLimiter
from app.services.qa.stream_events import (
    StreamEvent,
    run_protected_cleanup,
    sse_producer_cleanup,
)
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.tests.test_pipeline import _build_test_pipeline, FakeStreamingTTSService


class _RecordingSession:
    def __init__(self, session_id: str, log: list[tuple]) -> None:
        self.session_id = session_id
        self.log = log
        self.entered = False
        self.exited = False
        self.closed = False
        self.close_calls = 0

    async def __aenter__(self):
        self.entered = True
        self.log.append(("session-enter", self.session_id))
        return self

    async def __aexit__(self, exc_type, _exc, _tb):
        self.exited = True
        self.log.append(
            ("session-exit", self.session_id, exc_type.__name__ if exc_type else None)
        )
        await self.close()
        return False

    async def close(self) -> None:
        self.close_calls += 1
        if not self.closed:
            self.closed = True
            self.log.append(("session-close", self.session_id))


class _RecordingFactory:
    def __init__(self, log: list[tuple]) -> None:
        self.log = log
        self.sessions: list[_RecordingSession] = []

    def __call__(self) -> _RecordingSession:
        session = _RecordingSession(f"session-{len(self.sessions) + 1}", self.log)
        self.sessions.append(session)
        return session


class _ReceiveChannel:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.body_sent = False
        self.disconnect = asyncio.Event()
        self.receive_error: BaseException | None = None
        self.receive_error_trigger: asyncio.Event | None = None

    async def __call__(self):
        if not self.body_sent:
            self.body_sent = True
            return {"type": "http.request", "body": self.body, "more_body": False}
        if self.receive_error is not None:
            if self.receive_error_trigger is not None:
                await self.receive_error_trigger.wait()
            raise self.receive_error
        await self.disconnect.wait()
        return {"type": "http.disconnect"}


class _FinalizingPipeline:
    def __init__(
        self,
        log: list[tuple],
        *,
        started: asyncio.Event | None = None,
        waiting: asyncio.Event | None = None,
        cleanup_delay: float = 0.02,
        finalize_started: asyncio.Event | None = None,
        finalize_release: asyncio.Event | None = None,
    ) -> None:
        self.log = log
        self.started = started
        self.waiting = waiting
        self.cleanup_delay = cleanup_delay
        self.finalize_started = finalize_started
        self.finalize_release = finalize_release

    async def stream_chat(self, _payload):
        self.log.append(("pipeline-start",))
        try:
            if self.started is not None:
                self.started.set()
            yield StreamEvent(type="text", data={"text": "部分", "is_complete": False})
            if self.waiting is not None:
                self.waiting.set()
            await asyncio.Event().wait()
        finally:
            self.log.append(("pipeline-finally-start",))
            if self.finalize_started is not None:
                self.finalize_started.set()
            if self.finalize_release is not None:
                await self.finalize_release.wait()
            else:
                await asyncio.sleep(self.cleanup_delay)
            self.log.append(("pipeline-finally-done",))


class _FakePipeline:
    def __init__(self, log: list[tuple]) -> None:
        self.log = log

    async def stream_chat(self, _payload):
        self.log.append(("pipeline-start",))
        try:
            yield StreamEvent(type="text", data={"text": "测试回答", "is_complete": True})
            yield StreamEvent(type="done", data={"chat_log_id": 1})
        finally:
            self.log.append(("pipeline-finally-done",))


def _scope(path: str, spec_version: str, body: bytes) -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"host", b"testserver"),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "state": {},
    }


def _settings(**overrides) -> Settings:
    return Settings(llm_provider="stub", tts_provider="stub", **overrides)


def _fail_global_default_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_default_factory(*_args, **_kwargs):
        raise AssertionError("global AsyncSessionLocal must not be called")

    monkeypatch.setattr(db_session, "AsyncSessionLocal", fail_default_factory)


def _build_chat_app(factory: _RecordingFactory, *, settings: Settings | None = None) -> FastAPI:
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")
    app.dependency_overrides[get_db_session_factory] = lambda: factory
    app.dependency_overrides[get_app_settings] = lambda: settings or _settings()
    app.state.guide_capacity = CapacityLimiter({"chat": 1})
    return app


def _assert_all_sessions_clean(factory: _RecordingFactory) -> None:
    assert factory.sessions
    for session in factory.sessions:
        assert session.entered, session.session_id
        assert session.closed, session.session_id
        assert session.exited, session.session_id
        assert session.close_calls == 1, session.session_id


def _assert_lease_released(app: FastAPI) -> None:
    lease = app.state.guide_capacity.try_acquire("chat")
    assert lease is not None
    lease.release()


def _log_index(log: list[tuple], predicate) -> int:
    return next(index for index, entry in enumerate(log) if predicate(entry))


def _assert_pipeline_finalized_before_stream_session_exit(log: list[tuple], session_id: str) -> None:
    finally_index = _log_index(log, lambda entry: entry == ("pipeline-finally-done",))
    exit_index = _log_index(
        log,
        lambda entry: entry[0] == "session-exit" and entry[1] == session_id,
    )
    assert finally_index < exit_index


def _assert_no_dangling_tasks() -> None:
    current = asyncio.current_task()
    pending = [task for task in asyncio.all_tasks() if task is not current and not task.done()]
    assert pending == []


@pytest.mark.parametrize("failure", ["error", "cancel"])
def test_outer_app_dependency_failure_never_acquires_stream_capacity(monkeypatch, failure):
    from fastapi import Depends

    log = []
    factory = _RecordingFactory(log)

    async def outer_dependency():
        yield
        if failure == "cancel":
            raise asyncio.CancelledError()
        raise RuntimeError("outer teardown failed")

    app = FastAPI(dependencies=[Depends(outer_dependency)])
    app.include_router(chat_api.router, prefix="/api/chat")
    app.dependency_overrides[get_db_session_factory] = lambda: factory
    app.dependency_overrides[get_app_settings] = _settings
    app.state.guide_capacity = CapacityLimiter({"chat": 1})

    async def scenario():
        body = json.dumps({"query": "问题", "session_id": "outer", "text_only": True}).encode()
        messages = []

        async def send(message):
            messages.append(message)

        expected = asyncio.CancelledError if failure == "cancel" else RuntimeError
        with pytest.raises(expected):
            await app(_scope("/api/chat/stream", "2.4", body), _ReceiveChannel(body), send)
        assert not any(message.get("status") == 200 for message in messages)
        assert len(factory.sessions) == 1  # request dependency, no stream session
        _assert_lease_released(app)

    asyncio.run(scenario())


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
def test_asgi_normal_stream_completes_and_cleans_up(monkeypatch, spec_version):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return _FakePipeline(log)

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "介绍灵山", "session_id": "asgi-normal", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        await asyncio.wait_for(
            app(_scope("/api/chat/stream", spec_version, body), receive, send),
            timeout=1,
        )
        assert messages[0]["type"] == "http.response.start"
        assert messages[0]["status"] == 200
        payload = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        ).decode()
        assert payload.index("event: status") < payload.index("event: text") < payload.index(
            "event: done"
        )
        assert "测试回答" in payload
        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_23_blocked_send_disconnect_stops_producer_and_releases_resources(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    started = asyncio.Event()
    waiting = asyncio.Event()
    pipeline = _FinalizingPipeline(log, started=started, waiting=waiting)

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-23-disconnect", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        send_blocked = asyncio.Event()
        send_stopped = asyncio.Event()
        messages: list[dict] = []

        async def send(message):
            if message["type"] == "http.response.start":
                messages.append(message)
                return
            if message["type"] == "http.response.body":
                if not send_blocked.is_set():
                    send_blocked.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        send_stopped.set()
                messages.append(message)

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.3", body), receive, send)
        )
        await asyncio.wait_for(send_blocked.wait(), timeout=1)
        await asyncio.wait_for(started.wait(), timeout=1)
        await asyncio.wait_for(waiting.wait(), timeout=1)
        assert len(factory.sessions) == 2
        assert not factory.sessions[1].closed

        receive.disconnect.set()
        await asyncio.wait_for(task, timeout=1)

        assert send_stopped.is_set()
        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_24_body_broken_pipe_closes_producer_session_and_lease(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    started = asyncio.Event()
    waiting = asyncio.Event()
    pipeline = _FinalizingPipeline(log, started=started, waiting=waiting)

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-24-broken-pipe", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        body_messages = 0
        messages: list[dict] = []

        async def send(message):
            nonlocal body_messages
            if message["type"] == "http.response.start":
                messages.append(message)
                return
            if message["type"] == "http.response.body":
                body_messages += 1
                if body_messages == 1:
                    messages.append(message)
                    await asyncio.wait_for(started.wait(), timeout=1)
                    await asyncio.wait_for(waiting.wait(), timeout=1)
                    return
                raise BrokenPipeError("client disconnected while streaming body")
            raise AssertionError(message)

        with pytest.raises(ClientDisconnect):
            await asyncio.wait_for(
                app(_scope("/api/chat/stream", "2.4", body), receive, send),
                timeout=1,
            )

        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_first_response_header_failure_before_generator_releases_lease_and_session(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    pipeline_called = asyncio.Event()

    async def unexpected_build_pipeline(*_args, **_kwargs):
        pipeline_called.set()
        raise AssertionError("pipeline must not be built before response headers start")

    monkeypatch.setattr(chat_api, "build_pipeline", unexpected_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-header-failure", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)

        async def send(message):
            if message["type"] == "http.response.start":
                raise BrokenPipeError("failed to send response headers")
            raise AssertionError(message)

        with pytest.raises(ClientDisconnect):
            await asyncio.wait_for(
                app(_scope("/api/chat/stream", "2.4", body), receive, send),
                timeout=1,
            )

        assert not pipeline_called.is_set()
        # Only the request-scoped dependency session was created; no stream
        # session and no producer exist because the body iterator never started.
        assert len(factory.sessions) == 1
        assert factory.sessions[0].closed
        assert "pipeline-start" not in [entry[0] for entry in log]
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_cancellation_completes_pipeline_finally_await_and_cleanup(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    started = asyncio.Event()
    waiting = asyncio.Event()
    finalize_started = asyncio.Event()
    finalize_release = asyncio.Event()
    pipeline = _FinalizingPipeline(
        log,
        started=started,
        waiting=waiting,
        finalize_started=finalize_started,
        finalize_release=finalize_release,
    )

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-cancelled", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.4", body), receive, send)
        )
        await asyncio.wait_for(started.wait(), timeout=1)
        await asyncio.wait_for(waiting.wait(), timeout=1)
        task.cancel()
        await asyncio.wait_for(finalize_started.wait(), timeout=1)
        # A second cancellation while the pipeline finally awaits must not
        # interrupt the necessary asynchronous cleanup.
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        finalize_release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)

        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


@pytest.mark.parametrize("done_marker", [True, False])
def test_real_provider_natural_response_close_holds_capacity_on_disconnect(monkeypatch, done_marker):
    _fail_global_default_factory(monkeypatch)
    factory = _RecordingFactory([])
    app = _build_chat_app(factory)

    async def scenario():
        started, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        owner = ContextVar("provider_owner", default=None)

        class SlowStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                self.token = owner.set("llm-worker")
                self.worker = asyncio.current_task()
                yield b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n' + (b'data: [DONE]\n\n' if done_marker else b'')

            async def aclose(self):
                assert asyncio.current_task() is self.worker
                assert owner.get() == "llm-worker"
                started.set()
                await release.wait()
                assert owner.get() == "llm-worker"
                owner.reset(self.token)
                completed.set()

        transport = httpx.MockTransport(lambda _request: httpx.Response(200, stream=SlowStream()))
        async with httpx.AsyncClient(transport=transport) as client:
            settings = Settings(llm_provider="openai", tts_provider="stub", llm_api_key="test-only", llm_base_url="https://example.invalid/v1", llm_model="test")
            pipeline = _build_test_pipeline(llm_service=OpenAICompatibleLLMService(settings, client=client))

            async def build(*_args, **_kwargs):
                return pipeline

            monkeypatch.setattr(chat_api, "build_pipeline", build)
            body = json.dumps({"query": "介绍景点", "session_id": "provider-close", "text_only": True}).encode()
            async def send(_message):
                pass
            task = asyncio.create_task(app(_scope("/api/chat/stream", "2.4", body), _ReceiveChannel(body), send))
            try:
                await asyncio.wait_for(started.wait(), 2)
                task.cancel()
                await asyncio.sleep(0.05)
                assert not task.done()
                assert app.state.guide_capacity.try_acquire("chat") is None
                assert not factory.sessions[1].closed
                task.cancel()
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 1)
                assert completed.is_set()
                _assert_all_sessions_clean(factory)
                _assert_lease_released(app)
            finally:
                release.set()
                if not task.done():
                    await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


@pytest.mark.parametrize("done_marker", [True, False])
@pytest.mark.parametrize("disconnect", [True, False])
def test_real_provider_timeout_during_close_does_not_release_capacity(monkeypatch, done_marker, disconnect):
    _fail_global_default_factory(monkeypatch)
    factory = _RecordingFactory([])
    app = _build_chat_app(factory)

    async def scenario():
        started, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
        owner = ContextVar("timeout_provider_owner", default=None)

        class SlowStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                self.token = owner.set("llm-worker")
                self.worker = asyncio.current_task()
                yield b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n' + (b'data: [DONE]\n\n' if done_marker else b'')

            async def aclose(self):
                assert asyncio.current_task() is self.worker
                started.set()
                await release.wait()
                owner.reset(self.token)
                completed.set()

        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _request: httpx.Response(200, stream=SlowStream()))) as client:
            settings = Settings(llm_provider="openai", tts_provider="stub", llm_api_key="test-only", llm_base_url="https://example.invalid/v1", llm_model="test", llm_total_timeout_seconds=0.05, llm_read_timeout_seconds=0.05)
            pipeline = _build_test_pipeline(llm_service=OpenAICompatibleLLMService(settings, client=client))

            async def build(*_args, **_kwargs):
                return pipeline

            monkeypatch.setattr(chat_api, "build_pipeline", build)
            body = json.dumps({"query": "介绍景点", "session_id": "provider-timeout", "text_only": True}).encode()
            messages = []
            async def send(message):
                messages.append(message)
            task = asyncio.create_task(app(_scope("/api/chat/stream", "2.4", body), _ReceiveChannel(body), send))
            try:
                await asyncio.wait_for(started.wait(), 1)
                await asyncio.sleep(0.12)
                assert not task.done()
                assert app.state.guide_capacity.try_acquire("chat") is None
                assert not factory.sessions[1].closed
                if disconnect:
                    task.cancel()
                    await asyncio.sleep(0)
                    task.cancel()
                    await asyncio.sleep(0)
                    assert not task.done()
                    assert app.state.guide_capacity.try_acquire("chat") is None
                release.set()
                if disconnect:
                    with pytest.raises(asyncio.CancelledError):
                        await asyncio.wait_for(task, 1)
                else:
                    await asyncio.wait_for(task, 1)
                assert completed.is_set()
                if not disconnect:
                    assert b'"completion": "incomplete"' in b"".join(m.get("body", b"") for m in messages)
                _assert_all_sessions_clean(factory)
                _assert_lease_released(app)
            finally:
                release.set()
                if not task.done():
                    await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_real_pipeline_natural_producer_close_holds_capacity_on_disconnect(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    started, release, completed = asyncio.Event(), asyncio.Event(), asyncio.Event()
    tts = FakeStreamingTTSService()

    async def slow_close():
        started.set()
        await release.wait()
        completed.set()

    tts.session.close = slow_close
    pipeline = _build_test_pipeline(streaming_tts_service=tts)

    async def build(*_args, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", build)

    async def scenario():
        body = json.dumps({"query": "介绍景点", "session_id": "natural-close", "text_only": False}).encode()
        receive = _ReceiveChannel(body)

        async def send(_message):
            pass

        task = asyncio.create_task(app(_scope("/api/chat/stream", "2.4", body), receive, send))
        try:
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            await asyncio.sleep(0.05)
            assert not task.done()
            assert app.state.guide_capacity.try_acquire("chat") is None
            assert not factory.sessions[1].closed
            task.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 1)
            assert completed.is_set()
            _assert_all_sessions_clean(factory)
            _assert_lease_released(app)
            _assert_no_dangling_tasks()
        finally:
            release.set()
            if not task.done():
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def _build_backpressured_qapipeline(
    log: list[tuple],
    *,
    second_event: asyncio.Event,
    cleanup_done: asyncio.Event,
):
    """Wrap the real QAPipeline.stream_chat ContextVar token lifecycle."""
    pipeline = _build_test_pipeline()
    errors: list[BaseException] = []

    async def controlled_stream_chat(request):
        log.append(("pipeline-start",))
        try:
            yield StreamEvent(type="context", data={"synthetic": True})
            second_event.set()
            yield StreamEvent(type="emotion", data={"label": "neutral"})
            await asyncio.Event().wait()
        finally:
            log.append(("pipeline-finally-start",))
            await asyncio.sleep(0.02)
            log.append(("pipeline-finally-done",))
            cleanup_done.set()

    pipeline._stream_chat = controlled_stream_chat

    class _ObservedPipeline:
        async def stream_chat(self, request):
            try:
                async with aclosing(pipeline.stream_chat(request)) as events:
                    async for event in events:
                        yield event
            except BaseException as exc:
                if not isinstance(exc, (GeneratorExit, asyncio.CancelledError)):
                    errors.append(exc)
                raise

    return _ObservedPipeline(), errors


def test_asgi_23_backpressure_blocked_queue_put_closes_real_qapipeline_in_producer_context(
    monkeypatch,
):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    second_event = asyncio.Event()
    cleanup_done = asyncio.Event()
    pipeline, errors = _build_backpressured_qapipeline(
        log,
        second_event=second_event,
        cleanup_done=cleanup_done,
    )
    build_session_ids: list[str] = []

    async def fake_build_pipeline(session, _settings_arg, **_kwargs):
        build_session_ids.append(session.session_id)
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-23-backpressure", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        send_blocked = asyncio.Event()
        send_stopped = asyncio.Event()

        async def send(message):
            if message["type"] == "http.response.start":
                return
            if message["type"] == "http.response.body":
                if not send_blocked.is_set():
                    send_blocked.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        send_stopped.set()

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.3", body), receive, send)
        )
        await asyncio.wait_for(send_blocked.wait(), timeout=1)
        # The producer has yielded the second pipeline event and is blocked on
        # queue.put because the consumer is stuck in send.
        await asyncio.wait_for(second_event.wait(), timeout=1)
        await asyncio.sleep(0)
        assert not cleanup_done.is_set()

        receive.disconnect.set()
        # Backpressure cancellation must be prompt, not wait for the graceful
        # natural-finalization window.
        await asyncio.wait_for(task, timeout=0.18)

        assert send_stopped.is_set()
        assert errors == []
        assert cleanup_done.is_set()
        assert build_session_ids == ["session-2"]
        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_24_backpressure_broken_pipe_closes_real_qapipeline_in_producer_context(
    monkeypatch,
):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    second_event = asyncio.Event()
    cleanup_done = asyncio.Event()
    pipeline, errors = _build_backpressured_qapipeline(
        log,
        second_event=second_event,
        cleanup_done=cleanup_done,
    )
    build_session_ids: list[str] = []

    async def fake_build_pipeline(session, _settings_arg, **_kwargs):
        build_session_ids.append(session.session_id)
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-24-backpressure", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        first_body = True

        async def send(message):
            nonlocal first_body
            if message["type"] == "http.response.start":
                return
            if message["type"] == "http.response.body" and first_body:
                first_body = False
                # Hold the consumer until the queue is full and the producer is
                # blocked on queue.put, then fail the body write.
                await asyncio.wait_for(second_event.wait(), timeout=1)
                await asyncio.sleep(0)
                raise BrokenPipeError("client disconnected under backpressure")
            raise AssertionError(message)

        with pytest.raises(ClientDisconnect):
            await asyncio.wait_for(
                app(_scope("/api/chat/stream", "2.4", body), receive, send),
                timeout=0.18,
            )

        assert errors == []
        assert cleanup_done.is_set()
        assert build_session_ids == ["session-2"]
        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_23_receive_exception_is_propagated_and_cleanup_runs(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    started = asyncio.Event()
    waiting = asyncio.Event()
    pipeline = _FinalizingPipeline(log, started=started, waiting=waiting)

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "asgi-23-receive-error", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        receive.receive_error = RuntimeError("receive failed")
        receive.receive_error_trigger = asyncio.Event()
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.3", body), receive, send)
        )
        await asyncio.wait_for(started.wait(), timeout=1)
        await asyncio.wait_for(waiting.wait(), timeout=1)
        receive.receive_error_trigger.set()
        with pytest.raises(RuntimeError, match="receive failed"):
            await asyncio.wait_for(task, timeout=1)

        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_run_protected_cleanup_preserves_same_turn_cancellation():
    async def scenario():
        started = asyncio.Event()
        release = asyncio.Event()
        cleaned = {"value": False}

        async def cleanup():
            started.set()
            await release.wait()
            cleaned["value"] = True

        task = asyncio.create_task(run_protected_cleanup(cleanup()))
        await asyncio.wait_for(started.wait(), timeout=1)
        # Complete the cleanup and cancel the waiter in the same loop turn.
        release.set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)
        assert cleaned["value"] is True
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


class _NaturalFinallyPipeline:
    def __init__(
        self,
        log: list[tuple],
        *,
        finally_started: asyncio.Event,
        cleaned: asyncio.Event,
        cleanup_delay: float = 0.05,
    ) -> None:
        self.log = log
        self.finally_started = finally_started
        self.cleaned = cleaned
        self.cleanup_delay = cleanup_delay

    async def stream_chat(self, _payload):
        self.log.append(("pipeline-start",))
        try:
            yield StreamEvent(type="text", data={"text": "尾包", "is_complete": True})
        finally:
            with sse_producer_cleanup():
                self.log.append(("pipeline-finally-start",))
                self.finally_started.set()
                await asyncio.sleep(self.cleanup_delay)
                self.log.append(("pipeline-finally-done",))
                self.cleaned.set()


def test_asgi_23_disconnect_during_natural_pipeline_finally_await_completes_cleanup(
    monkeypatch,
):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    finally_started = asyncio.Event()
    cleaned = asyncio.Event()
    pipeline = _NaturalFinallyPipeline(
        log,
        finally_started=finally_started,
        cleaned=cleaned,
        cleanup_delay=0.4,
    )

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "natural-finally-23", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        send_blocked = asyncio.Event()
        send_stopped = asyncio.Event()

        async def send(message):
            if message["type"] == "http.response.start":
                return
            if message["type"] == "http.response.body":
                if not send_blocked.is_set():
                    send_blocked.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        send_stopped.set()

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.3", body), receive, send)
        )
        await asyncio.wait_for(send_blocked.wait(), timeout=1)
        # The pipeline finished naturally; the producer is awaiting the
        # pipeline finally's asynchronous cleanup.
        await asyncio.wait_for(finally_started.wait(), timeout=1)
        assert not cleaned.is_set()

        receive.disconnect.set()
        await asyncio.sleep(0.25)
        assert not task.done()
        assert not cleaned.is_set()
        assert not factory.sessions[1].closed
        assert app.state.guide_capacity.try_acquire("chat") is None
        await asyncio.wait_for(task, timeout=1)

        assert send_stopped.is_set()
        assert cleaned.is_set()
        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_asgi_24_repeated_cancel_during_natural_pipeline_finally_await_completes_cleanup(
    monkeypatch,
):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    app = _build_chat_app(factory)
    finally_started = asyncio.Event()
    cleaned = asyncio.Event()
    pipeline = _NaturalFinallyPipeline(
        log,
        finally_started=finally_started,
        cleaned=cleaned,
    )

    async def fake_build_pipeline(_session, _settings_arg, **_kwargs):
        return pipeline

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "natural-finally-24", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.4", body), receive, send)
        )
        await asyncio.wait_for(finally_started.wait(), timeout=1)
        assert not cleaned.is_set()

        task.cancel()
        await asyncio.sleep(0)
        # A second cancellation while natural cleanup is still awaiting must
        # neither interrupt cleanup nor swallow cancellation.
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)

        assert cleaned.is_set()
        _assert_all_sessions_clean(factory)
        _assert_pipeline_finalized_before_stream_session_exit(log, "session-2")
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


class _TeardownModeFactory(_RecordingFactory):
    def __init__(self, log: list[tuple]) -> None:
        super().__init__(log)
        self.mode = "normal"
        self.teardown_started = asyncio.Event()

    def __call__(self):
        session = super().__call__()
        mode = self.mode
        teardown_started = self.teardown_started

        class _TeardownContext:
            async def __aenter__(self):
                return await session.__aenter__()

            async def __aexit__(self, exc_type, exc, tb):
                if mode == "cancel":
                    teardown_started.set()
                    await asyncio.Event().wait()
                result = await session.__aexit__(exc_type, exc, tb)
                if mode == "error":
                    raise RuntimeError("request dependency teardown failed")
                return result

        return _TeardownContext()


def test_fastapi_dependency_exit_exception_before_response_call_releases_lease(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _TeardownModeFactory(log)
    factory.mode = "error"
    app = _build_chat_app(factory)
    pipeline_builds: list[str] = []

    async def unexpected_build_pipeline(*_args, **_kwargs):
        pipeline_builds.append("called")
        raise AssertionError("response body must not start after dependency teardown failure")

    monkeypatch.setattr(chat_api, "build_pipeline", unexpected_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "teardown-error", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        with pytest.raises(RuntimeError, match="request dependency teardown failed"):
            await asyncio.wait_for(
                app(_scope("/api/chat/stream", "2.4", body), receive, send),
                timeout=1,
            )
        assert pipeline_builds == []
        assert not any(message["type"] == "http.response.start" and message["status"] == 200 for message in messages)
        _assert_lease_released(app)

        # A following normal request must not hit 429 from a leaked lease.
        factory.mode = "normal"
        messages.clear()

        async def normal_build_pipeline(_session, _settings_arg, **_kwargs):
            return _FakePipeline(log)

        chat_api.build_pipeline = normal_build_pipeline
        receive_normal = _ReceiveChannel(body)
        await asyncio.wait_for(
            app(_scope("/api/chat/stream", "2.4", body), receive_normal, send),
            timeout=1,
        )
        assert messages[0]["type"] == "http.response.start"
        assert messages[0]["status"] == 200
        payload = b"".join(
            message.get("body", b"")
            for message in messages
            if message["type"] == "http.response.body"
        ).decode()
        assert "测试回答" in payload
        _assert_all_sessions_clean(factory)
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())


def test_fastapi_dependency_exit_cancellation_before_response_call_releases_lease(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    log: list[tuple] = []
    factory = _TeardownModeFactory(log)
    factory.mode = "cancel"
    app = _build_chat_app(factory)
    pipeline_builds: list[str] = []

    async def unexpected_build_pipeline(*_args, **_kwargs):
        pipeline_builds.append("called")
        raise AssertionError("response body must not start after dependency teardown cancel")

    monkeypatch.setattr(chat_api, "build_pipeline", unexpected_build_pipeline)

    async def scenario():
        body = json.dumps(
            {"query": "问题", "session_id": "teardown-cancel", "text_only": True}
        ).encode()
        receive = _ReceiveChannel(body)
        messages: list[dict] = []

        async def send(message):
            messages.append(message)

        task = asyncio.create_task(
            app(_scope("/api/chat/stream", "2.4", body), receive, send)
        )
        await asyncio.wait_for(factory.teardown_started.wait(), timeout=1)
        assert messages == []
        task.cancel()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)

        assert pipeline_builds == []
        assert messages == []
        _assert_lease_released(app)
        _assert_no_dangling_tasks()

    asyncio.run(scenario())
