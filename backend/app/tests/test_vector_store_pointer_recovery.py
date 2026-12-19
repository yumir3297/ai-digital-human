from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager

import pytest

import rebuild_rag
from app.core.deps import get_db_session
from app.core.exceptions import AppError
from app.services.rag.vector_store import VectorStoreRecord
from app.tests.test_knowledge_index_admin import _client
from app.tests.test_vector_store_generations import _record, _store

CORRUPT_POINTERS = [
    b"",
    b"   \n",
    b"\xff\xfe\x00",
    b'{"collection": "knowledge_stage_old", "generation":',
    b'{"collection": "knowledge_stage_old", "generation": "1"}',
    b'{"collection": "bad collection", "generation": 1}',
    b'{"collection": "knowledge", "generation": 1, "extra": true}',
    b"[]",
    b"bad/name",
]


@pytest.mark.parametrize("payload", CORRUPT_POINTERS)
def test_corrupt_pointer_fails_closed_for_all_read_side_operations(tmp_path, payload) -> None:
    store, client = _store(tmp_path)
    store.replace_all([_record("old", "old document")])
    active_before = store.collection_name
    store.pointer_path.write_bytes(payload)
    before = set(client.collections)

    for operation in (
        lambda: store.collection_name,
        lambda: store.count(),
        lambda: store.query([0.1, 0.2], top_k=1),
        lambda: store.query([0.1, 0.2], top_k=1, generation=1),
        lambda: store.is_current(1),
        lambda: store.upsert([_record("new", "new document")]),
        lambda: store.upsert([]),
        lambda: store.delete_ids(["old"]),
    ):
        with pytest.raises(AppError) as exc_info:
            operation()
        assert exc_info.value.error_code == "rag_pointer_invalid"

    assert set(client.collections) == before
    assert client.collections[active_before].count() == 1


@pytest.mark.parametrize("payload", [b"", b"\xff\xfe\x00", b'{"collection": "x", "generation":'])
def test_managed_rebuild_recovers_corrupt_pointer_without_deleting_old_collections(
    tmp_path, monkeypatch, payload
) -> None:
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    old_collection = store.collection_name
    orphan_name = "knowledge_stage_unrelated_orphan"
    client_collections = store._client.collections
    store._client.get_or_create_collection(name=orphan_name)
    store.pointer_path.write_bytes(payload)

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 200
    assert not store.pending_path.exists()
    assert store.pointer_path.read_text(encoding="utf-8").startswith("{")
    assert store.collection_name != old_collection
    assert store.count(generation=1) == 1
    assert list(store._client.get_collection(store.collection_name).records) == ["new"]
    # Corrupt pointer has no trustworthy old generation: keep old and orphan collections.
    assert old_collection in client_collections
    assert orphan_name in client_collections
    assert client.get("/api/admin/knowledge-index-status", headers=headers).json()["current"] is True


def test_managed_rebuild_failure_on_corrupt_pointer_keeps_old_data_and_uncertain_staging(
    tmp_path, monkeypatch
) -> None:
    client, _db_path, headers, store = _client(tmp_path, monkeypatch, change_knowledge_during_build=True)
    old_collection = store.collection_name
    orphan_name = "knowledge_stage_unrelated_orphan"
    store._client.get_or_create_collection(name=orphan_name)
    payload = b'{"collection": "knowledge_stage_old", "generation":'
    store.pointer_path.write_bytes(payload)

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 409
    assert store.pointer_path.read_bytes() == payload
    assert not store.pending_path.exists()
    # Corrupt pointer cannot prove which collection is active; keep unknown
    # staging rather than risking deletion.
    assert {old_collection, orphan_name} <= set(store._client.collections)
    assert any(name.startswith("knowledge_stage_") for name in store._client.collections)


def test_managed_rebuild_commit_failure_on_corrupt_pointer_keeps_fence_and_old_data(
    tmp_path, monkeypatch
) -> None:
    client, _db_path, headers, store = _client(tmp_path, monkeypatch, fail_commit=True)
    old_collection = store.collection_name
    orphan_name = "knowledge_stage_unrelated_orphan"
    store._client.get_or_create_collection(name=orphan_name)
    payload = b""
    store.pointer_path.write_bytes(payload)

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 500
    assert store.pointer_path.read_bytes() == payload
    assert store.pending_path.exists()
    assert {old_collection, orphan_name} <= set(store._client.collections)
    assert any(name.startswith("knowledge_stage_") for name in store._client.collections)
    with pytest.raises(AppError):
        store.count(generation=1)


def test_cli_recovers_corrupt_pointer_after_failed_switch_and_keeps_old_collections(
    tmp_path, monkeypatch, capsys
) -> None:
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    test_session = asynccontextmanager(client.app.dependency_overrides[get_db_session])
    monkeypatch.setattr(rebuild_rag, "AsyncSessionLocal", test_session)
    old_collection = store.collection_name
    orphan_name = "knowledge_stage_unrelated_orphan"
    store._client.get_or_create_collection(name=orphan_name)
    payload = b"\xfftruncated"
    store.pointer_path.write_bytes(payload)
    switch = store._switch_pointer

    def fail_switch(_manifest):
        raise OSError("pointer unavailable")

    monkeypatch.setattr(store, "_switch_pointer", fail_switch)
    assert rebuild_rag.main() == 1
    assert store.pointer_path.read_bytes() == payload
    assert store.pending_path.exists()
    assert old_collection in store._client.collections
    assert orphan_name in store._client.collections
    capsys.readouterr()

    monkeypatch.setattr(store, "_switch_pointer", switch)
    assert rebuild_rag.main() == 0
    assert not store.pending_path.exists()
    assert store.count(generation=1) == 1
    assert list(store._client.get_collection(store.collection_name).records) == ["new"]
    assert old_collection in store._client.collections
    assert orphan_name in store._client.collections
    assert store.collection_name in capsys.readouterr().out


def test_pointer_permission_error_is_not_treated_as_corruption(tmp_path, monkeypatch) -> None:
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("requires POSIX non-root permission enforcement")
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    old_collection = store.collection_name
    payload = b'{"collection": "knowledge_stage_old", "generation":'
    store.pointer_path.write_bytes(payload)
    store.pointer_path.chmod(0o000)
    try:
        response = client.post("/api/admin/build-rag-index", headers=headers)
        assert response.status_code == 500
        assert set(store._client.collections) == {old_collection}
        assert not store.pending_path.exists()
        with pytest.raises(PermissionError):
            store.count()
    finally:
        store.pointer_path.chmod(0o600)
    assert store.pointer_path.read_bytes() == payload


def test_discard_leaves_prepared_orphan_when_pointer_cannot_be_read(tmp_path) -> None:
    if os.name != "posix" or os.geteuid() == 0:
        pytest.skip("requires POSIX non-root permission enforcement")
    store, client = _store(tmp_path)
    store.replace_all([_record("old", "old")])
    prepared = store.prepare_all([_record("new", "new")])
    pointer_before = store.pointer_path.read_bytes()
    store.pointer_path.chmod(0o000)
    try:
        store.discard_prepared(prepared)
    finally:
        store.pointer_path.chmod(0o600)
    assert store.pointer_path.read_bytes() == pointer_before
    assert prepared in client.collections


def test_stale_prepared_from_corrupt_baseline_cannot_overwrite_concurrent_switch(tmp_path) -> None:
    store, client = _store(tmp_path)
    payload = b'{"collection": "knowledge", "generation":'
    store.pointer_path.write_bytes(payload)
    stale = store.prepare_all([_record("stale", "stale")])
    other = "knowledge_stage_other"
    client.get_or_create_collection(name=other)
    switched = json.dumps({"collection": other, "generation": 2}).encode("utf-8")
    store.pointer_path.write_bytes(switched)

    with pytest.raises(AppError, match="superseded") as exc_info:
        store.fence_publication(stale, 1)
    assert exc_info.value.error_code == "rag_generation_conflict"
    assert store.pointer_path.read_bytes() == switched
    assert not store.pending_path.exists()
    assert stale in client.collections

    store.discard_prepared(stale)
    assert stale not in client.collections
    assert other in client.collections


def test_publish_rechecks_raw_pointer_before_atomic_switch(tmp_path, monkeypatch) -> None:
    store, client = _store(tmp_path)
    payload = b'{"collection": "knowledge", "generation":'
    store.pointer_path.write_bytes(payload)
    prepared = store.prepare_all([_record("new", "new")])
    store.fence_publication(prepared, 1)
    other = "knowledge_stage_other"
    client.get_or_create_collection(name=other)
    switched = json.dumps({"collection": other, "generation": 2}).encode("utf-8")
    original_validate = store._validate_prepared
    switched_during_validation = False

    def racing_validate(name):
        nonlocal switched_during_validation
        result = original_validate(name)
        if not switched_during_validation:
            switched_during_validation = True
            store.pointer_path.write_bytes(switched)
        return result

    monkeypatch.setattr(store, "_validate_prepared", racing_validate)
    switch_called = False
    original_switch = store._switch_pointer

    def observed_switch(contents):
        nonlocal switch_called
        switch_called = True
        original_switch(contents)

    monkeypatch.setattr(store, "_switch_pointer", observed_switch)
    with pytest.raises(AppError, match="superseded") as exc_info:
        store.publish_committed(prepared, 1)
    assert exc_info.value.error_code == "rag_generation_conflict"
    assert not switch_called
    assert store.pointer_path.read_bytes() == switched
    assert store.pending_path.exists()


def test_prepared_validation_rejects_missing_or_mutated_new_generation(tmp_path) -> None:
    store, client = _store(tmp_path)
    store.replace_all([_record("old", "old")])
    pointer_before = store.pointer_path.read_bytes()
    prepared = store.prepare_all([_record("new", "new")])
    client.collections[prepared].records["extra"] = {
        "embedding": [0.1],
        "document": "extra",
        "metadata": {},
    }

    with pytest.raises(AppError, match="Incomplete staged") as exc_info:
        store.fence_publication(prepared, 1)
    assert exc_info.value.error_code == "rag_index_incomplete"
    assert store.pointer_path.read_bytes() == pointer_before
    assert not store.pending_path.exists()

    store.discard_prepared(prepared)
    assert prepared not in client.collections
    missing = store.prepare_all([_record("new", "new")])
    client.delete_collection(missing)
    with pytest.raises(AppError, match="Prepared RAG generation is missing") as exc_info:
        store.fence_publication(missing, 1)
    assert exc_info.value.error_code == "rag_generation_conflict"
    assert store.pointer_path.read_bytes() == pointer_before
    assert not store.pending_path.exists()


def test_discard_never_deletes_active_generation(tmp_path) -> None:
    store, client = _store(tmp_path)
    store.pointer_path.write_bytes(b"initial corrupt")
    prepared = store.prepare_all([_record("new", "new")])
    store.fence_publication(prepared, 1)
    # Simulate the switch succeeding while cleanup still has the in-flight entry.
    store._switch_pointer(store.pending_path.read_text(encoding="utf-8"))
    store.discard_prepared(prepared)
    assert prepared in client.collections
    assert store.collection_name == prepared


def test_discard_leaves_orphan_when_pointer_changed_to_different_corrupt_bytes(tmp_path) -> None:
    store, client = _store(tmp_path)
    store.pointer_path.write_bytes(b"initial corrupt")
    prepared = store.prepare_all([_record("new", "new")])
    store.pointer_path.write_bytes(b"different corrupt")
    store.discard_prepared(prepared)
    assert prepared in client.collections


def test_managed_rebuild_does_not_treat_io_error_on_pointer_as_corruption(tmp_path, monkeypatch) -> None:
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    old_collection = store.collection_name
    payload = b'{"collection": "knowledge_stage_old", "generation":'
    store.pointer_path.write_bytes(payload)

    def raise_io_error(self):
        if self == store.pointer_path:
            raise OSError("pointer read I/O failure")
        return original_read_bytes(self)

    original_read_bytes = type(store.pointer_path).read_bytes
    monkeypatch.setattr(type(store.pointer_path), "read_bytes", raise_io_error)
    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 500
    assert original_read_bytes(store.pointer_path) == payload
    assert set(store._client.collections) == {old_collection}
    assert not store.pending_path.exists()
