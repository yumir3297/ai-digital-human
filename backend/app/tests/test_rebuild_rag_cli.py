from contextlib import asynccontextmanager

import pytest

import rebuild_rag
from app.core.deps import get_db_session
from app.tests.test_knowledge_index_admin import _client


def _cli(tmp_path, monkeypatch, **options):
    client, _, headers, store = _client(tmp_path, monkeypatch, **options)
    test_session = asynccontextmanager(client.app.dependency_overrides[get_db_session])
    monkeypatch.setattr(rebuild_rag, "AsyncSessionLocal", test_session)
    return client, headers, store


def test_cli_rebuilds_managed_index_and_recovers_interrupted_publication(tmp_path, monkeypatch, capsys):
    client, headers, store = _cli(tmp_path, monkeypatch)
    assert client.post("/api/admin/build-rag-index", headers=headers).status_code == 200
    previous = store.collection_name
    switch = store._switch_pointer

    def fail_switch(_manifest):
        raise OSError("pointer unavailable")

    monkeypatch.setattr(store, "_switch_pointer", fail_switch)
    assert rebuild_rag.main() == 1
    assert "发布完成" not in capsys.readouterr().out
    assert store.pending_path.exists()
    assert store.collection_name == previous
    assert not client.get("/api/admin/knowledge-index-status", headers=headers).json()["current"]

    monkeypatch.setattr(store, "_switch_pointer", switch)
    assert rebuild_rag.main() == 0
    assert store.collection_name != previous
    assert store.collection_name in capsys.readouterr().out
    assert not store.pending_path.exists()
    assert store.count(generation=1) == 1
    assert client.get("/api/admin/knowledge-index-status", headers=headers).json()["current"]


@pytest.mark.parametrize("failure", ["change_knowledge_during_build", "fail_commit"])
def test_cli_reports_failure_without_publishing(tmp_path, monkeypatch, capsys, caplog, failure):
    client, headers, store = _cli(tmp_path, monkeypatch, **{failure: True})
    previous = store.collection_name
    assert rebuild_rag.main() == 1
    assert "发布完成" not in capsys.readouterr().out
    assert "/api/admin/build-rag-index" in caplog.text
    assert store.collection_name == previous
    assert not client.get("/api/admin/knowledge-index-status", headers=headers).json()["current"]
