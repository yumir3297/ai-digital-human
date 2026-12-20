from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import chat as chat_api
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.services.qa.stream_events import StreamEvent


class _FakePipeline:
    async def stream_chat(self, _payload):
        yield StreamEvent(type="text", data={"text": "测试回答", "is_complete": True})
        yield StreamEvent(type="done", data={"chat_log_id": 1})


class _FakeSessionContext:
    async def __aenter__(self):
        return object()

    async def __aexit__(self, *_args):
        return False


def _build_client(
    monkeypatch,
    *,
    fail_build: bool = False,
    session_factory=None,
    pipeline=None,
    build_pipeline=None,
) -> TestClient:
    app = FastAPI()
    app.include_router(chat_api.router, prefix="/api/chat")

    def override_settings() -> Settings:
        return Settings(llm_provider="stub", tts_provider="stub")

    async def fake_build_pipeline(*args, **kwargs):
        if fail_build:
            raise RuntimeError("build failed")
        if build_pipeline is not None:
            return await build_pipeline(*args, **kwargs)
        return pipeline if pipeline is not None else _FakePipeline()

    app.dependency_overrides[get_app_settings] = override_settings
    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)
    # Never bind endpoint tests to the developer/acceptance database.
    monkeypatch.setattr(
        chat_api,
        "AsyncSessionLocal",
        session_factory or (lambda: _FakeSessionContext()),
    )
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


def test_answer_cache_namespace_changes_with_guideloop_mode() -> None:
    from app.api.chat import build_answer_cache_namespace

    assist = Settings(llm_provider="stub", tts_provider="stub", guide_loop_mode="assist")
    shadow = Settings(llm_provider="stub", tts_provider="stub", guide_loop_mode="shadow")

    assert build_answer_cache_namespace(assist) != build_answer_cache_namespace(shadow)


def test_stream_converts_pipeline_failure_to_sse_error(monkeypatch) -> None:
    response = _build_client(monkeypatch, fail_build=True).post(
        "/api/chat/stream",
        json={"query": "介绍灵山", "session_id": "stream-error", "text_only": True},
    )

    assert response.status_code == 200
    assert "event: status" in response.text
    assert "event: error" in response.text
    assert "导览服务处理回答时发生错误" in response.text


def test_stream_checks_out_and_checks_in_its_own_session(monkeypatch, tmp_path) -> None:
    import asyncio

    from sqlalchemy import event, text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.schemas.chat import ChatRequest

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'stream.db'}")
    stats = {"checkout": 0, "checkin": 0}

    @event.listens_for(engine.sync_engine, "checkout")
    def _on_checkout(*_args, **_kwargs) -> None:
        stats["checkout"] += 1

    @event.listens_for(engine.sync_engine, "checkin")
    def _on_checkin(*_args, **_kwargs) -> None:
        stats["checkin"] += 1

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    sessions = []

    class _QueryingPipeline:
        async def stream_chat(self, _payload):
            yield StreamEvent(type="text", data={"text": "测试回答", "is_complete": True})
            yield StreamEvent(type="done", data={"chat_log_id": 1})

    async def build_pipeline(session, *_args, **_kwargs):
        sessions.append(session)
        # Simulate real pipeline startup querying the DB and leaving a transaction
        # open while the SSE generator is suspended between yields.
        await session.execute(text("SELECT 1"))
        return _QueryingPipeline()

    monkeypatch.setattr(chat_api, "build_pipeline", build_pipeline)
    monkeypatch.setattr(chat_api, "AsyncSessionLocal", factory)

    async def scenario():
        response = await chat_api.stream_chat(
            ChatRequest(query="介绍灵山", session_id="stream-session", text_only=True),
            Settings(llm_provider="stub", tts_provider="stub"),
        )
        body = b"".join([chunk async for chunk in response.body_iterator])
        assert b"event: done" in body
        assert stats["checkout"] >= 1
        assert stats["checkin"] == stats["checkout"]
        assert engine.pool.checkedout() == 0
        assert sessions
        await engine.dispose()

    asyncio.run(scenario())


def test_stream_closes_session_when_consumer_cancels_mid_stream(monkeypatch, tmp_path) -> None:
    import asyncio

    from sqlalchemy import event, text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.schemas.chat import ChatRequest

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'cancel.db'}")
    stats = {"checkout": 0, "checkin": 0}

    @event.listens_for(engine.sync_engine, "checkout")
    def _on_checkout(*_args, **_kwargs) -> None:
        stats["checkout"] += 1

    @event.listens_for(engine.sync_engine, "checkin")
    def _on_checkin(*_args, **_kwargs) -> None:
        stats["checkin"] += 1

    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    wait_forever = asyncio.Event()

    class _HangingPipeline:
        async def stream_chat(self, _payload):
            yield StreamEvent(type="text", data={"text": "部分回答", "is_complete": False})
            await wait_forever.wait()

    async def fake_build_pipeline(session, *_args, **_kwargs):
        await session.execute(text("SELECT 1"))
        return _HangingPipeline()

    monkeypatch.setattr(chat_api, "build_pipeline", fake_build_pipeline)
    monkeypatch.setattr(chat_api, "AsyncSessionLocal", factory)

    async def scenario():
        response = await chat_api.stream_chat(
            ChatRequest(query="介绍灵山", session_id="stream-cancel", text_only=True),
            Settings(llm_provider="stub", tts_provider="stub"),
        )
        iterator = response.body_iterator
        status = await anext(iterator)
        assert b"event: status" in status
        partial = await anext(iterator)
        assert b"event: text" in partial
        assert engine.pool.checkedout() == 1
        await iterator.aclose()
        await asyncio.sleep(0)
        assert stats["checkout"] >= 1
        assert stats["checkin"] == stats["checkout"]
        assert engine.pool.checkedout() == 0
        wait_forever.set()
        await engine.dispose()

    try:
        asyncio.run(scenario())
    finally:
        # Engine disposal is handled inside the scenario; this is a safety net
        # for failures before disposal.
        pass
