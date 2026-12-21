from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import admin
from app.api.auth import create_admin_token
from app.core.config import get_settings
from app.core.deps import get_db_session
from app.core.exceptions import AppError, register_exception_handlers
from app.models.knowledge_chunk import KnowledgeChunk
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.services.rag import index_publication
from app.services.rag.vector_store import VectorStoreRecord
from app.tests.async_db import open_test_session
from app.tests.test_rag_index_builder import FakeEmbedder, _FakeChromaClient, _chroma_store


def _client(tmp_path, monkeypatch, *, fail_build=False, change_knowledge_during_build=False, fail_commit=False,
            on_commit=None, reopening=False):
    db_path = str(tmp_path / "index-admin.db")
    store = _chroma_store(tmp_path, monkeypatch, _FakeChromaClient())
    if not reopening:
        store.replace_all([VectorStoreRecord("old", "previous", {}, [1.0])])
    old_name = store.collection_name
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(admin.router, prefix="/api/admin")

    async def override_db_session():
        engine, session = await open_test_session(db_path)
        if fail_commit or on_commit:
            commit = session.commit

            async def observed_commit():
                assert store.collection_name == old_name
                if fail_commit:
                    raise RuntimeError("simulated commit failure")
                await on_commit(store, session, commit)
            monkeypatch.setattr(session, "commit", observed_commit)
        try:
            yield session
        finally:
            await session.close()
            await engine.dispose()

    async def list_chunks(repo):
        if fail_build:
            raise RuntimeError("simulated snapshot failure")
        if change_knowledge_during_build:
            await KnowledgeGenerationRepository(repo.session).bump(commit=True)
        return [KnowledgeChunk(chunk_id="new", source_entry_id=1, revision_id="r1", chunk_index=1,
                               title="标题", category="景点", content="内容", source="资料")]

    monkeypatch.setattr(admin.KnowledgeChunkRepository, "list_all", list_chunks)
    monkeypatch.setattr(index_publication, "get_cached_embedder", lambda *_args, **_kwargs: FakeEmbedder())
    monkeypatch.setattr(index_publication, "ChromaVectorStore", lambda *_args: store)
    monkeypatch.setattr(admin, "ChromaVectorStore", lambda *_args: store)
    app.dependency_overrides[get_db_session] = override_db_session
    settings = get_settings()
    token = create_admin_token(settings.admin_token_secret)
    return TestClient(app, raise_server_exceptions=False), db_path, {"Authorization": f"Bearer {token}"}, store


def test_successful_rebuild_marks_only_the_built_knowledge_generation(tmp_path, monkeypatch) -> None:
    client, db_path, headers, store = _client(tmp_path, monkeypatch)

    stale_status = client.get("/api/admin/knowledge-index-status", headers=headers)
    assert stale_status.status_code == 200
    assert stale_status.json()["current"] is False

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 200
    assert response.json()["report"]["collection_name"] == store.collection_name
    assert list(store._client.collections) == [store.collection_name]
    assert list(store._client.get_collection(store.collection_name).records) == ["new"]
    current_status = client.get("/api/admin/knowledge-index-status", headers=headers)
    assert current_status.json() == {
        "knowledge_generation": 1,
        "indexed_generation": 1,
        "current": True,
    }
    async def read_state():
        engine, session = await open_test_session(db_path)
        try:
            state = await KnowledgeGenerationRepository(session).get()
            return state.generation, state.indexed_generation
        finally:
            await session.close()
            await engine.dispose()

    assert asyncio.run(read_state()) == (1, 1)


def test_failed_index_build_leaves_index_generation_stale_and_retryable(tmp_path, monkeypatch) -> None:
    client, _db_path, headers, _store_state = _client(tmp_path, monkeypatch, fail_build=True)

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 500
    status_response = client.get("/api/admin/knowledge-index-status", headers=headers)
    assert status_response.status_code == 200
    assert status_response.json() == {
        "knowledge_generation": 1,
        "indexed_generation": 0,
        "current": False,
    }


def test_rebuild_refuses_to_mark_a_generation_if_knowledge_changes_during_build(tmp_path, monkeypatch) -> None:
    client, _db_path, headers, _store_state = _client(
        tmp_path,
        monkeypatch,
        change_knowledge_during_build=True,
    )

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 409
    status_response = client.get("/api/admin/knowledge-index-status", headers=headers)
    assert status_response.json() == {
        "knowledge_generation": 2,
        "indexed_generation": 0,
        "current": False,
    }


def test_superseded_rebuild_does_not_publish_prepared_vector_generation(tmp_path, monkeypatch) -> None:
    client, _db_path, headers, store = _client(
        tmp_path,
        monkeypatch,
        change_knowledge_during_build=True,
    )
    previous = store.collection_name
    monkeypatch.setattr(store, "_switch_pointer", lambda _: pytest.fail("stale generation published"))
    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 409
    assert store.collection_name == previous
    assert list(store._client.collections) == [previous]


def test_failed_commit_keeps_prior_pointer_but_blocks_uncertain_reads(tmp_path, monkeypatch):
    client, _, headers, store = _client(tmp_path, monkeypatch, fail_commit=True)
    previous = store.collection_name
    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 500
    assert "simulated commit failure" not in response.text
    body = response.json()
    assert body["error"] == "internal_server_error"
    assert body["request_id"]
    assert store.collection_name == previous
    assert list(store._client.collections) == [previous]
    assert list(store._client.get_collection(previous).records) == ["old"]
    with pytest.raises(AppError, match="publication incomplete"):
        store.count()
    assert client.get("/api/admin/knowledge-index-status", headers=headers).json()["current"] is False


def test_independent_reader_blocked_before_and_after_commit_until_published(tmp_path, monkeypatch):
    observations = []

    async def observe(store, session, commit):
        reader = _chroma_store(tmp_path, monkeypatch, store._client)
        for phase in ("before", "after"):
            if phase == "after":
                await commit()
            assert reader.collection_name == previous
            with pytest.raises(AppError, match="publication incomplete"):
                reader.query([1.0], 1, generation=1)
            observations.append(phase)

    client, _, headers, store = _client(tmp_path, monkeypatch, on_commit=observe)
    previous = store.collection_name
    assert client.post("/api/admin/build-rag-index", headers=headers).status_code == 200
    assert observations == ["before", "after"]
    assert store.collection_name != previous
    assert store.count(generation=1) == 1
    with pytest.raises(AppError, match="generation mismatch"):
        store.count(generation=2)


def test_generation_bump_after_commit_prevents_pointer_switch(tmp_path, monkeypatch):
    async def bump(store, session, commit):
        await commit()
        await KnowledgeGenerationRepository(session).bump()
        await commit()

    client, _, headers, store = _client(tmp_path, monkeypatch, on_commit=bump)
    previous = store.collection_name
    assert client.post("/api/admin/build-rag-index", headers=headers).status_code == 409
    assert store.collection_name == previous
    with pytest.raises(AppError, match="publication incomplete"):
        store.count(generation=1)
    assert client.get("/api/admin/knowledge-index-status", headers=headers).json() == {
        "knowledge_generation": 2, "indexed_generation": 1, "current": False,
    }


def _crash_worker(directory, phase):
    # No exception unwinding or rollback callbacks run in the dying process.
    patches = pytest.MonkeyPatch()

    async def interrupt(store, session, commit):
        if phase == "before_commit":
            os._exit(71)
        await commit()
        if phase == "after_commit":
            os._exit(71)

    client, _, headers, store = _client(Path(directory), patches, on_commit=interrupt)
    switch = store._switch_pointer

    def interrupt_switch(manifest):
        switch(manifest)
        os._exit(71)

    patches.setattr(store, "_switch_pointer", interrupt_switch)
    client.post("/api/admin/build-rag-index", headers=headers)


@pytest.mark.parametrize("phase", ["before_commit", "after_commit", "after_switch"])
def test_process_death_leaves_reopened_readers_fenced_until_rebuild(tmp_path, monkeypatch, phase):
    child = subprocess.run(
        [sys.executable, "-c", "from app.tests.test_knowledge_index_admin import _crash_worker; "
         "import sys; _crash_worker(*sys.argv[1:])", str(tmp_path), phase],
        cwd=Path(__file__).resolve().parents[2], timeout=30,
        env=dict(os.environ, DATABASE_URL="sqlite+aiosqlite:///:memory:"),
    )
    assert child.returncode == 71
    with sqlite3.connect(tmp_path / "index-admin.db") as db:
        row = db.execute("SELECT indexed_generation FROM knowledge_generations").fetchone()
    assert row == (None if phase == "before_commit" else (1,))
    reader = _chroma_store(tmp_path, monkeypatch, _FakeChromaClient())
    assert reader.pointer_path.read_text().startswith("{") == (phase == "after_switch")
    with pytest.raises(AppError, match="publication incomplete"):
        reader.query([1.0], 1, generation=1)
    with pytest.raises(AppError, match="publication incomplete"):
        reader.replace_all([])

    # A fresh process has no in-memory prepared state. Retry from a new snapshot.
    client, _, headers, store = _client(tmp_path, monkeypatch, reopening=True)
    assert client.get("/api/admin/knowledge-index-status", headers=headers).json()["current"] is False
    assert client.post("/api/admin/build-rag-index", headers=headers).status_code == 200
    assert store.count(generation=1) == 1
    assert not store.pending_path.exists()
