"""Isolation tests for the shared chat/SSE database-session factory.

The global ``AsyncSessionLocal`` is deliberately replaced with a callable that
raises: every request in these tests must obtain its session from the injected
``get_db_session_factory`` dependency instead of touching a real database.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient

from app.api import chat as chat_api
from app.api.auth import create_admin_token
from app.api.guide_loop import router as guide_loop_router
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session, get_db_session_factory
from app.db import session as db_session
from app.services.capacity import CapacityLimiter
from app.services.qa.stream_events import StreamEvent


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


def _fail_global_default_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_default_factory(*_args, **_kwargs):
        raise AssertionError("global AsyncSessionLocal must not be called")

    monkeypatch.setattr(db_session, "AsyncSessionLocal", fail_default_factory)


class _FakePipeline:
    def __init__(self, log: list[tuple]) -> None:
        self.log = log

    async def stream_chat(self, _payload):
        self.log.append(("pipeline-start",))
        try:
            yield StreamEvent(type="text", data={"text": "测试回答", "is_complete": True})
            yield StreamEvent(type="done", data={"chat_log_id": 1})
        finally:
            self.log.append(("pipeline-finally",))


class _GatedPipeline:
    def __init__(self, log: list[tuple], ready: asyncio.Event) -> None:
        self.log = log
        self.ready = ready

    async def stream_chat(self, _payload):
        self.log.append(("pipeline-start",))
        try:
            yield StreamEvent(type="text", data={"text": "部分", "is_complete": False})
            self.ready.set()
            await asyncio.Event().wait()
        finally:
            self.log.append(("pipeline-finally",))


def _settings(**overrides) -> Settings:
    return Settings(llm_provider="stub", tts_provider="stub", **overrides)


def _assert_session_lifecycle_clean(factory: _RecordingFactory) -> None:
    assert factory.sessions
    for session in factory.sessions:
        assert session.closed, session.session_id
        assert session.exited, session.session_id
        assert session.close_calls == 1, session.session_id


def _assert_lease_released(app: FastAPI) -> None:
    lease = app.state.guide_capacity.try_acquire("chat")
    assert lease is not None
    lease.release()


def test_inconsistent_get_db_session_override_is_rejected_without_stream_db(monkeypatch):
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    _fail_global_default_factory(monkeypatch)
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")
    app.dependency_overrides[get_app_settings] = lambda: _settings()
    app.state.guide_capacity = CapacityLimiter({"chat": 1})

    async def legacy_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = legacy_override
    pipeline_called = {"value": False}

    async def unexpected_build_pipeline(*_args, **_kwargs):
        pipeline_called["value"] = True
        raise AssertionError("pipeline must not run for inconsistent overrides")

    monkeypatch.setattr(chat_api, "build_pipeline", unexpected_build_pipeline)
    client = TestClient(app, raise_server_exceptions=True)

    with pytest.raises(RuntimeError, match="get_db_session_factory"):
        client.post(
            "/api/chat/stream",
            json={"query": "介绍灵山", "session_id": "inconsistent-override", "text_only": True},
        )

    assert pipeline_called["value"] is False
    _assert_session_lifecycle_clean(factory)
    _assert_lease_released(app)


def test_direct_stream_chat_requires_explicit_session_factory(monkeypatch):
    _fail_global_default_factory(monkeypatch)
    app = FastAPI()
    limiter = CapacityLimiter({"chat": 1})
    app.state.guide_capacity = limiter
    request = Request({"type": "http", "app": app, "headers": []})
    log: list[tuple] = []
    dependency_session = _RecordingSession("dependency", log)

    with pytest.raises(TypeError):
        chat_api._stream_chat(
            chat_api.ChatRequest(query="问题", session_id="direct", text_only=True),
            request,
            dependency_session,
            _settings(),
        )

    assert not dependency_session.closed
    lease = limiter.try_acquire("chat")
    assert lease is not None
    lease.release()


def test_stream_and_get_db_session_share_overridden_factory_without_global_default(monkeypatch):
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    _fail_global_default_factory(monkeypatch)
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")
    app.dependency_overrides[get_db_session_factory] = lambda: factory
    app.dependency_overrides[get_app_settings] = lambda: _settings()
    app.state.guide_capacity = CapacityLimiter({"chat": 1})

    @app.get("/probe")
    async def probe(session=Depends(get_db_session)):
        assert not session.closed
        return {"session_id": session.session_id}

    seen: dict[str, _RecordingSession] = {}

    async def fake_build_pipeline(session, _settings_arg, **_kwargs):
        seen["session"] = session
        return _FakePipeline(log)

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)
    client = TestClient(app)

    probe_response = client.get("/probe")
    assert probe_response.status_code == 200
    assert probe_response.json() == {"session_id": "session-1"}
    assert factory.sessions[0].closed

    response = client.post(
        "/api/chat/stream",
        json={"query": "介绍灵山", "session_id": "shared-factory", "text_only": True},
    )
    assert response.status_code == 200
    body = response.text
    assert body.index("event: status") < body.index("event: text") < body.index("event: done")
    assert "测试回答" in body

    # One request-dependency session plus one stream-owned session.
    assert len(factory.sessions) == 3
    assert seen["session"] is factory.sessions[2]
    assert seen["session"].session_id != "session-2"
    _assert_session_lifecycle_clean(factory)
    assert log.index(("pipeline-finally",)) < log.index(
        ("session-exit", "session-3", None)
    )
    _assert_lease_released(app)


def test_stream_failure_releases_injected_session_dependency_and_capacity(monkeypatch):
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    _fail_global_default_factory(monkeypatch)
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")
    app.dependency_overrides[get_db_session_factory] = lambda: factory
    app.dependency_overrides[get_app_settings] = lambda: _settings()
    app.state.guide_capacity = CapacityLimiter({"chat": 1})

    async def failing_build_pipeline(*_args, **_kwargs):
        raise RuntimeError("build failed")

    monkeypatch.setattr(chat_api, "build_pipeline", failing_build_pipeline)
    client = TestClient(app)

    response = client.post(
        "/api/chat/stream",
        json={"query": "介绍灵山", "session_id": "failure", "text_only": True},
    )

    assert response.status_code == 200
    assert "event: status" in response.text
    assert "event: error" in response.text
    assert len(factory.sessions) == 2
    _assert_session_lifecycle_clean(factory)
    _assert_lease_released(app)


def test_capacity_rejection_does_not_open_stream_session_or_global_default(monkeypatch):
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    _fail_global_default_factory(monkeypatch)
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")
    app.dependency_overrides[get_db_session_factory] = lambda: factory
    app.dependency_overrides[get_app_settings] = lambda: _settings()
    limiter = CapacityLimiter({"chat": 1})
    app.state.guide_capacity = limiter
    lease = limiter.try_acquire("chat")
    try:
        response = TestClient(app).post(
            "/api/chat/stream",
            json={"query": "问题", "session_id": "over-capacity"},
        )
        assert response.status_code == 429
        # Only the request-scoped dependency ran; no stream-owned session opened.
        assert len(factory.sessions) == 1
        _assert_session_lifecycle_clean(factory)
    finally:
        lease.release()
    _assert_lease_released(app)


def test_first_packet_arrives_while_build_blocked_and_aclose_cleans_everything(monkeypatch):
    _fail_global_default_factory(monkeypatch)

    async def scenario():
        app = FastAPI()
        limiter = CapacityLimiter({"chat": 1})
        app.state.guide_capacity = limiter
        request = Request({"type": "http", "app": app, "headers": []})
        log: list[tuple] = []
        factory = _RecordingFactory(log)
        dependency_session = _RecordingSession("dependency", log)
        build_started = asyncio.Event()

        async def blocking_build_pipeline(session, _settings_arg, **_kwargs):
            log.append(("build-start", session.session_id))
            build_started.set()
            await asyncio.Event().wait()

        original_build = chat_api.build_pipeline
        chat_api.build_pipeline = blocking_build_pipeline
        try:
            response = await chat_api.stream_chat(
                chat_api.ChatRequest(query="问题", session_id="first-packet", text_only=True),
                request,
                dependency_session,
                _settings(),
                session_factory=factory,
            )
            assert limiter.try_acquire("chat") is None
            iterator = response.body_iterator
            assert "event: status" in (await anext(iterator)).decode()
            await build_started.wait()
            assert len(factory.sessions) == 1
            await iterator.aclose()
            assert dependency_session.closed
            _assert_session_lifecycle_clean(factory)
            lease = limiter.try_acquire("chat")
            assert lease is not None
            lease.release()
        finally:
            chat_api.build_pipeline = original_build

    asyncio.run(scenario())


def test_cancel_during_active_stream_closes_pipeline_before_owned_session(monkeypatch):
    _fail_global_default_factory(monkeypatch)

    async def scenario():
        app = FastAPI()
        limiter = CapacityLimiter({"chat": 1})
        app.state.guide_capacity = limiter
        request = Request({"type": "http", "app": app, "headers": []})
        log: list[tuple] = []
        factory = _RecordingFactory(log)
        dependency_session = _RecordingSession("dependency", log)
        ready = asyncio.Event()
        pipeline = _GatedPipeline(log, ready)

        async def fake_build_pipeline(session, _settings_arg, **_kwargs):
            assert session is factory.sessions[0]
            return pipeline

        original_build = chat_api.build_pipeline
        chat_api.build_pipeline = fake_build_pipeline
        try:
            response = await chat_api._stream_chat(
                chat_api.ChatRequest(query="问题", session_id="cancel", text_only=True),
                request,
                dependency_session,
                _settings(),
                session_factory=factory,
            )
            iterator = response.body_iterator
            assert "event: status" in (await anext(iterator)).decode()
            assert b"event: text" in await anext(iterator)
            await ready.wait()

            pending = asyncio.create_task(anext(iterator))
            await asyncio.sleep(0)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending

            assert factory.sessions[0].closed
            assert dependency_session.closed
            assert log.index(("pipeline-finally",)) < log.index(
                ("session-exit", "session-1", "CancelledError")
            )
            lease = limiter.try_acquire("chat")
            assert lease is not None
            lease.release()
        finally:
            chat_api.build_pipeline = original_build

    asyncio.run(scenario())


def test_guide_loop_replay_uses_same_injected_factory_without_global_default(monkeypatch):
    log: list[tuple] = []
    factory = _RecordingFactory(log)
    _fail_global_default_factory(monkeypatch)
    secret = "test-guide-loop-secret-key"
    settings = _settings(
        app_env="test",
        guide_loop_pilot_enabled=True,
        admin_token_secret=secret,
    )
    app = FastAPI()
    app.include_router(guide_loop_router, prefix="/api/admin/guide-loop")
    app.dependency_overrides[get_db_session_factory] = lambda: factory
    app.dependency_overrides[get_app_settings] = lambda: settings
    app.state.guide_capacity = CapacityLimiter({"chat": 1})
    seen: dict[str, _RecordingSession] = {}

    async def fake_build_pipeline(session, _settings_arg, **_kwargs):
        seen["session"] = session
        return _FakePipeline(log)

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)
    client = TestClient(app)
    client.headers["Authorization"] = "Bearer " + create_admin_token(secret)

    response = client.post(
        "/api/admin/guide-loop/replay",
        json={
            "query": "莲花里是谁？",
            "session_id": "guide-loop-replay",
            "text_only": True,
            "guide_loop": {"poi_id": "bathing"},
        },
    )

    assert response.status_code == 200, response.text
    body = response.text.replace("\r\n", "\n")
    assert body.index("event: status") < body.index("event: text") < body.index("event: done")
    assert "测试回答" in body
    assert len(factory.sessions) == 2
    assert seen["session"] is factory.sessions[1]
    _assert_session_lifecycle_clean(factory)
    assert log.index(("pipeline-finally",)) < log.index(
        ("session-exit", "session-2", None)
    )
    _assert_lease_released(app)
