from __future__ import annotations

import json
import threading
import time
import pytest

from app.core.exceptions import AppError
from app.services.rag.vector_store import VectorStoreRecord
from app.tests.test_knowledge_index_admin import _client
from app.tests.test_vector_store_generations import _record, _store


def _manifest(collection: str, generation: int = 1) -> str:
    return json.dumps({"collection": collection, "generation": generation})


def test_rebuild_keeps_valid_pointer_to_collection_owned_by_another_index(tmp_path, monkeypatch) -> None:
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    other_collection = "other_index"
    other = store._client.get_or_create_collection(name=other_collection)
    other.add(ids=["other"], embeddings=[[0.5]], documents=["other"], metadatas=[{}])
    store.pointer_path.write_text(_manifest(other_collection, 1), encoding="utf-8")

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 200
    assert other_collection in store._client.collections
    assert store._client.get_collection(other_collection).count() == 1
    assert store.collection_name != other_collection


def test_standalone_activation_keeps_valid_pointer_to_unowned_collection(tmp_path) -> None:
    store, client = _store(tmp_path)
    other_collection = "other_index"
    other = client.get_or_create_collection(name=other_collection)
    other.add(ids=["other"], embeddings=[[0.5]], documents=["other"], metadatas=[{}])
    store.pointer_path.write_text(other_collection, encoding="utf-8")

    store.replace_all([_record("new", "new document")])

    assert other_collection in client.collections
    assert client.get_collection(other_collection).count() == 1
    assert store.collection_name != other_collection


@pytest.mark.parametrize("bad_generation", [True, 1.0])
def test_publish_rejects_non_integer_pending_generation_before_switch(tmp_path, bad_generation) -> None:
    store, _client_state = _store(tmp_path)
    store.replace_all([_record("old", "old document")])
    prepared = store.prepare_all([_record("new", "new document")])
    store.fence_publication(prepared, 1)
    pointer_before = store.pointer_path.read_bytes()
    store.pending_path.write_text(
        json.dumps({"collection": prepared, "generation": bad_generation}),
        encoding="utf-8",
    )

    with pytest.raises(AppError) as exc_info:
        store.publish_committed(prepared, 1)

    assert exc_info.value.error_code == "rag_generation_conflict"
    assert store.pointer_path.read_bytes() == pointer_before
    assert store.pending_path.exists()
    assert prepared in _client_state.collections


def test_publish_rebuilds_manifest_from_validated_pending_arguments(tmp_path) -> None:
    store, _client_state = _store(tmp_path)
    store.replace_all([_record("old", "old document")])
    prepared = store.prepare_all([_record("new", "new document")])
    store.fence_publication(prepared, 1)
    store.pending_path.write_text(
        '{"generation": 1, "collection": ' + json.dumps(prepared) + "}",
        encoding="utf-8",
    )

    store.publish_committed(prepared, 1)

    assert store.pointer_path.read_text(encoding="utf-8") == _manifest(prepared, 1)


def test_missing_managed_collection_rejects_incremental_write_and_is_not_current(tmp_path, monkeypatch) -> None:
    from app.tests.test_rag_index_builder import _FakeChromaClient, _chroma_store

    client = _FakeChromaClient()
    store = _chroma_store(tmp_path, monkeypatch, client)
    prepared = store.prepare_all(
        [
            VectorStoreRecord("a", "a", {}, [0.1]),
            VectorStoreRecord("b", "b", {}, [0.2]),
        ]
    )
    store.fence_publication(prepared, 1)
    store.publish_committed(prepared, 1)
    assert store.is_current(1) is True
    client.delete_collection(prepared)

    with pytest.raises(AppError) as exc_info:
        store.upsert([VectorStoreRecord("c", "c", {}, [0.3])])

    assert exc_info.value.error_code == "rag_collection_missing"
    assert prepared not in client.collections
    assert store.is_current(1) is False
    with pytest.raises(AppError) as exc_info:
        store.delete_ids(["a"])
    assert exc_info.value.error_code == "rag_collection_missing"


def test_query_final_snapshot_is_protected_against_same_generation_switch(tmp_path, monkeypatch) -> None:
    store, client = _store(tmp_path)
    first = store.prepare_all([_record("first", "first document")])
    store.fence_publication(first, 1)
    store.publish_committed(first, 1)
    second = store.prepare_all([_record("second", "second document")])
    # Do not fence yet: the reader must be able to start on generation 1 first.
    pointer_before = store.pointer_path.read_bytes()
    after_collection_read = threading.Event()
    switch_thread_started = threading.Event()
    switch_thread_finished = threading.Event()
    original_read_pointer = store._read_pointer_snapshot
    original_collection_query = client.collections[first].query
    final_hook_ran = False

    def observed_collection_query(**kwargs):
        result = original_collection_query(**kwargs)
        after_collection_read.set()
        return result

    def observed_read_pointer():
        nonlocal final_hook_ran
        snapshot = original_read_pointer()
        # Interleave a same-generation publication exactly while the final
        # snapshot is being taken by the reader.
        if after_collection_read.is_set() and not final_hook_ran:
            final_hook_ran = True
            switch_thread_started.set()
            switch_thread_finished.wait(0.2)
        return snapshot

    def switch():
        assert switch_thread_started.wait(2)
        store.fence_publication(second, 1)
        store.publish_committed(second, 1)
        switch_thread_finished.set()

    client.collections[first].query = observed_collection_query
    monkeypatch.setattr(store, "_read_pointer_snapshot", observed_read_pointer)
    worker = threading.Thread(target=switch, daemon=True)
    result = {}
    completion_order: list[str] = []

    def run_query():
        result["rows"] = store.query([0.1], 1, generation=1)
        completion_order.append("query")

    def run_switch():
        switch()
        completion_order.append("switch")

    worker = threading.Thread(target=run_switch, daemon=True)
    query_thread = threading.Thread(target=run_query, daemon=True)
    query_thread.start()
    worker.start()

    query_thread.join(timeout=3)
    assert not query_thread.is_alive(), "query hung during concurrent switch"
    worker.join(timeout=3)
    assert not worker.is_alive(), "switch hung behind reader"

    if completion_order.index("switch") < completion_order.index("query"):
        # The switch completed before the query returned, so the final snapshot
        # must have observed it and dropped the stale results.
        assert result["rows"] == []
    else:
        # The read lock made the query complete before the switch; the result is
        # from the collection that was active for the whole read.
        assert [row.id for row in result["rows"]] == ["first"]
        assert store.query([0.1], 1, generation=1)[0].id == "second"
    assert store.pointer_path.read_bytes() != pointer_before


def test_query_drops_results_when_same_generation_switch_happens_during_final_snapshot(
    tmp_path, monkeypatch
) -> None:
    store, _client_state = _store(tmp_path)
    first = store.prepare_all([_record("first", "first document")])
    store.fence_publication(first, 1)
    store.publish_committed(first, 1)
    second = store.prepare_all([_record("second", "second document")])
    original_snapshot = store._snapshot
    calls = 0

    def interleaved_snapshot(generation):
        nonlocal calls
        result = original_snapshot(generation)
        calls += 1
        if calls == 2:
            # Same-generation publication interleaved right at the final snapshot.
            store.fence_publication(second, 1)
            store.publish_committed(second, 1)
        return result

    monkeypatch.setattr(store, "_snapshot", interleaved_snapshot)

    assert store.query([0.1], 1, generation=1) == []
    assert store.collection_name == second
    assert store.query([0.1], 1, generation=1)[0].id == "second"


def test_deep_json_pointer_is_fail_closed_and_managed_rebuild_recovers(tmp_path, monkeypatch) -> None:
    deep_payload = b'{"a":' * 100000 + b"1" + b"}" * 100000
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    old_collection = store.collection_name
    store.pointer_path.write_bytes(deep_payload)

    with pytest.raises(AppError) as exc_info:
        store.count()
    assert exc_info.value.error_code == "rag_pointer_invalid"

    response = client.post("/api/admin/build-rag-index", headers=headers)

    assert response.status_code == 200
    assert store.count(generation=1) == 1
    assert list(store._client.get_collection(store.collection_name).records) == ["new"]
    assert old_collection in store._client.collections


def test_deep_json_pending_fails_closed_without_blocking_managed_recovery(tmp_path, monkeypatch) -> None:
    deep_payload = '{"a":' * 100000 + "1" + "}" * 100000
    client, _db_path, headers, store = _client(tmp_path, monkeypatch)
    store.replace_all([_record("old", "old")])
    prepared = store.prepare_all([_record("new", "new")])
    store.fence_publication(prepared, 1)
    store.pending_path.write_text(deep_payload, encoding="utf-8")

    with pytest.raises(AppError) as exc_info:
        store.publish_committed(prepared, 1)
    assert exc_info.value.error_code == "rag_generation_conflict"

    response = client.post("/api/admin/build-rag-index", headers=headers)
    assert response.status_code == 200
    assert store.count(generation=1) == 1


def test_discard_keeps_staging_when_pointer_disappears_after_switch(tmp_path) -> None:
    store, client = _store(tmp_path)
    prepared = store.prepare_all([_record("new", "new document")])
    store.fence_publication(prepared, 1)
    # Simulate the pointer having switched to this generation and then vanishing
    # before cleanup runs.
    store._switch_pointer(store.pending_path.read_text(encoding="utf-8"))
    store.pointer_path.unlink()

    store.discard_prepared(prepared)

    assert prepared in client.collections
