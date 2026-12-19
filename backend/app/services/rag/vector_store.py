from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import threading
from typing import Any, Protocol, Sequence

from app.core.exceptions import AppError


MetadataValue = str | int | float | bool


@dataclass(slots=True)
class VectorStoreRecord:
    id: str
    document: str
    metadata: dict[str, MetadataValue]
    embedding: list[float]


@dataclass(slots=True)
class VectorSearchResult:
    id: str
    document: str
    metadata: dict[str, Any]
    score: float


@dataclass(frozen=True, slots=True)
class _PointerSnapshot:
    raw: bytes | None
    collection: str | None
    generation: int | None
    valid: bool
    error_message: str | None = None
    error_status: int = 500


@dataclass(frozen=True, slots=True)
class _PreparedGeneration:
    baseline: _PointerSnapshot
    expected_count: int


def _valid_collection_name(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 63
        and all(char.isalnum() or char in "._-" for char in value)
    )


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _strict_json_object(text: str) -> dict[str, Any]:
    parsed = json.loads(
        text,
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=lambda _value: (_ for _ in ()).throw(ValueError("Invalid JSON constant.")),
    )
    if not isinstance(parsed, dict):
        raise ValueError("JSON pointer value must be an object.")
    return parsed


class _ReadGuard:
    __slots__ = ("invalidated",)

    def __init__(self) -> None:
        self.invalidated = False


class _ThreadPointerState:
    __slots__ = ("read_handle", "read_depth", "write_handle", "write_depth", "upgraded", "guards")

    def __init__(self) -> None:
        self.read_handle: Any | None = None
        self.read_depth = 0
        self.write_handle: Any | None = None
        self.write_depth = 0
        self.upgraded = False
        self.guards: list[_ReadGuard] = []


_thread_pointer_state = threading.local()


def _thread_pointer_states() -> dict[str, _ThreadPointerState]:
    states = getattr(_thread_pointer_state, "states", None)
    if states is None:
        states = {}
        _thread_pointer_state.states = states
    return states


def _open_pointer_lock_handle(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    if handle.seek(0, os.SEEK_END) == 0:
        handle.write(b"\0")
        handle.flush()
    return handle


def _acquire_os_pointer_lock(handle, *, exclusive: bool) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        mode = msvcrt.LK_LOCK if exclusive else msvcrt.LK_RLCK
        msvcrt.locking(handle.fileno(), mode, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)


def _release_os_pointer_lock(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _downgrade_os_pointer_lock(handle) -> None:
    if os.name == "nt":
        _release_os_pointer_lock(handle)
        _acquire_os_pointer_lock(handle, exclusive=False)
        return
    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_SH)


class BaseVectorStore(Protocol):
    collection_name: str

    def write_guard(self):
        """Serialize publication and index replacement for the shared store."""

    def count(self) -> int:
        """Return the number of records in the current collection."""

    def replace_all(self, records: Sequence[VectorStoreRecord]) -> int:
        """Build separately and atomically switch readers to the complete replacement."""

    def prepare_all(self, records: Sequence[VectorStoreRecord]) -> str:
        """Write and verify a complete replacement without changing readers."""

    def activate_prepared(self, generation_name: str) -> None:
        """Publish a prepared collection."""

    def discard_prepared(self, generation_name: str) -> None:
        """Discard an unpublished replacement."""

    def upsert(self, records: Sequence[VectorStoreRecord]) -> int:
        """Insert or replace only the supplied records."""

    def delete_ids(self, ids: Sequence[str]) -> None:
        """Remove specific records from the collection."""

    def query(
        self,
        query_embedding: Sequence[float],
        top_k: int,
        where: dict[str, Any] | None = None,
    ) -> list[VectorSearchResult]:
        """Return top vector matches for an embedded query."""


class ChromaVectorStore:
    def __init__(self, persist_dir: Path, collection_name: str) -> None:
        self.persist_dir = persist_dir
        self.collection_name = collection_name
        self.persist_dir.mkdir(parents=True, exist_ok=True)

        try:
            import chromadb
        except ImportError as exc:
            raise AppError(
                "ChromaDB is not installed. Install chromadb before building the RAG index.",
                error_code="rag_dependency_missing",
                status_code=503,
            ) from exc

        # Chroma initializes a database shared by every collection in this
        # directory. Serialize construction across cooperating processes, not
        # merely per collection, before any publication lock can be taken.
        handle = _open_pointer_lock_handle(self.persist_dir / ".chroma-init.lock")
        try:
            _acquire_os_pointer_lock(handle, exclusive=True)
            try:
                self._client = chromadb.PersistentClient(path=str(self.persist_dir))
            finally:
                _release_os_pointer_lock(handle)
        finally:
            handle.close()

    @property
    def collection_name(self) -> str:
        return self._pointer()[0]

    def _pointer_lock_path(self) -> Path:
        return self.persist_dir / f"{self.base_collection_name}.pointer.lock"

    @contextmanager
    def _pointer_read_lock(self):
        path_key = str(self._pointer_lock_path().absolute())
        states = _thread_pointer_states()
        state = states.get(path_key)
        if state is None:
            state = _ThreadPointerState()
            states[path_key] = state
        guard = _ReadGuard()
        if state.write_depth > 0:
            state.guards.append(guard)
            try:
                yield guard
            finally:
                if guard in state.guards:
                    state.guards.remove(guard)
            return
        if state.read_depth > 0:
            state.read_depth += 1
            state.guards.append(guard)
            try:
                yield guard
            finally:
                if guard in state.guards:
                    state.guards.remove(guard)
                state.read_depth -= 1
            return
        handle = _open_pointer_lock_handle(Path(path_key))
        try:
            _acquire_os_pointer_lock(handle, exclusive=False)
        except BaseException:
            handle.close()
            states.pop(path_key, None)
            raise
        state.read_handle = handle
        state.read_depth = 1
        state.guards.append(guard)
        try:
            yield guard
        finally:
            if guard in state.guards:
                state.guards.remove(guard)
            state.read_depth -= 1
            if state.read_depth == 0 and state.write_depth == 0:
                try:
                    _release_os_pointer_lock(handle)
                finally:
                    handle.close()
                    state.read_handle = None
                    if not state.guards:
                        states.pop(path_key, None)

    @contextmanager
    def _pointer_exclusive_lock(self):
        path_key = str(self._pointer_lock_path().absolute())
        states = _thread_pointer_states()
        state = states.get(path_key)
        if state is None:
            state = _ThreadPointerState()
            states[path_key] = state
        if state.write_depth > 0:
            state.write_depth += 1
            try:
                yield
            finally:
                state.write_depth -= 1
            return
        if state.read_handle is not None:
            # A reentrant same-thread writer (for example a deterministic hook
            # inside a read snapshot) must not deadlock. Invalidate active read
            # guards so the reader fails closed instead of returning stale rows.
            for guard in state.guards:
                guard.invalidated = True
            handle = state.read_handle
            _acquire_os_pointer_lock(handle, exclusive=True)
            state.write_depth = 1
            state.upgraded = True
            try:
                yield
            finally:
                state.write_depth = 0
                state.upgraded = False
                _downgrade_os_pointer_lock(handle)
            return
        handle = _open_pointer_lock_handle(Path(path_key))
        try:
            _acquire_os_pointer_lock(handle, exclusive=True)
        except BaseException:
            handle.close()
            states.pop(path_key, None)
            raise
        state.write_handle = handle
        state.write_depth = 1
        try:
            yield
        finally:
            state.write_depth = 0
            try:
                _release_os_pointer_lock(handle)
            finally:
                handle.close()
                state.write_handle = None
                if state.read_depth == 0 and not state.guards:
                    states.pop(path_key, None)

    @staticmethod
    def _invalid_pointer(raw: bytes, *, generation: bool = False) -> _PointerSnapshot:
        if generation:
            return _PointerSnapshot(
                raw=raw,
                collection=None,
                generation=None,
                valid=False,
                error_message="Invalid RAG generation.",
                error_status=503,
            )
        return _PointerSnapshot(
            raw=raw,
            collection=None,
            generation=None,
            valid=False,
            error_message="Invalid active RAG index pointer.",
            error_status=500,
        )

    def _parse_pointer(self, raw: bytes | None) -> _PointerSnapshot:
        if raw is None:
            return _PointerSnapshot(None, self.base_collection_name, None, True)
        try:
            active = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            return self._invalid_pointer(raw)
        if not active:
            return self._invalid_pointer(raw)
        generation = None
        if active.startswith("{"):
            try:
                manifest = _strict_json_object(active)
            except (json.JSONDecodeError, ValueError, RecursionError):
                return self._invalid_pointer(raw)
            if set(manifest) != {"collection", "generation"}:
                return self._invalid_pointer(raw)
            generation = manifest.get("generation")
            if type(generation) is not int or generation < 1:
                return self._invalid_pointer(raw, generation=True)
            active = manifest.get("collection")
        if not _valid_collection_name(active):
            return self._invalid_pointer(raw)
        return _PointerSnapshot(raw, active, generation, True)

    def _read_pointer_snapshot(self) -> _PointerSnapshot:
        try:
            raw = self.pointer_path.read_bytes()
        except FileNotFoundError:
            raw = None
        # Permission and other I/O failures must propagate as-is: they are not
        # evidence that the pointer content is corrupt and must never be
        # repaired by overwriting it.
        return self._parse_pointer(raw)

    @staticmethod
    def _reject_invalid_pointer(snapshot: _PointerSnapshot) -> None:
        if not snapshot.valid:
            raise AppError(
                snapshot.error_message or "Invalid active RAG index pointer.",
                error_code="rag_pointer_invalid",
                status_code=snapshot.error_status,
            )

    def _pointer_unlocked(self) -> tuple[str, int | None]:
        snapshot = self._read_pointer_snapshot()
        self._reject_invalid_pointer(snapshot)
        assert snapshot.collection is not None
        return snapshot.collection, snapshot.generation

    def _pointer(self) -> tuple[str, int | None]:
        with self._pointer_read_lock() as guard:
            name, generation = self._pointer_unlocked()
            if guard.invalidated:
                raise AppError(
                    "RAG generation changed during read.",
                    error_code="rag_generation_conflict",
                    status_code=409,
                )
            return name, generation

    @collection_name.setter
    def collection_name(self, value: str) -> None:
        self._prepared: dict[str, _PreparedGeneration] = {}
        self.base_collection_name = value
        self.pointer_path = self.persist_dir / f"{value}.active"
        self.pending_path = self.persist_dir / f"{value}.pending"

    def _require_ready(self) -> None:
        try:
            self.pending_path.stat()
        except FileNotFoundError:
            return
        raise AppError("RAG publication incomplete; rebuild required.", error_code="rag_pending", status_code=503)

    def _snapshot_unlocked(self, generation: int | None) -> str:
        self._require_ready()
        snapshot = self._read_pointer_snapshot()
        self._reject_invalid_pointer(snapshot)
        self._require_ready()
        if generation != snapshot.generation:
            raise AppError("RAG generation mismatch.", error_code="rag_generation_mismatch", status_code=503)
        assert snapshot.collection is not None
        return snapshot.collection

    def _snapshot(self, generation: int | None) -> str:
        with self._pointer_read_lock() as guard:
            name = self._snapshot_unlocked(generation)
            if guard.invalidated:
                raise AppError(
                    "RAG generation changed during read.",
                    error_code="rag_generation_conflict",
                    status_code=409,
                )
            return name

    def is_current(self, generation: int) -> bool:
        with self._pointer_read_lock() as guard:
            try:
                name = self._snapshot(generation)
            except AppError as exc:
                if exc.error_code == "rag_generation_conflict":
                    return False
                raise
            if guard.invalidated:
                return False
            if not self._collection_exists(name):
                return False
            if guard.invalidated:
                return False
            try:
                current = self._snapshot(generation)
            except AppError as exc:
                if exc.error_code == "rag_generation_conflict":
                    return False
                raise
            return current == name and not guard.invalidated

    def write_guard(self):
        from app.services.rag.index_write_lock import index_lock_path, index_write_lock
        return index_write_lock(index_lock_path(self.persist_dir, self.base_collection_name))

    def publication_identity(self) -> str:
        """Stable target identity; caller must hold the shared writer guard."""
        with self._pointer_read_lock() as guard:
            self._require_ready()
            snapshot = self._read_pointer_snapshot()
            self._reject_invalid_pointer(snapshot)
            if guard.invalidated:
                raise AppError("RAG generation changed during write.", error_code="rag_generation_conflict", status_code=409)
            return json.dumps({"directory": str(self.persist_dir.resolve()), "base": self.base_collection_name,
                               "pointer": snapshot.raw.hex() if snapshot.raw is not None else None}, sort_keys=True)

    def count(self, *, generation: int | None = None) -> int:
        with self._pointer_read_lock() as guard:
            try:
                name = self._snapshot(generation)
            except AppError as exc:
                if exc.error_code == "rag_generation_conflict":
                    return 0
                raise
            if guard.invalidated:
                return 0
            result = self._client.get_collection(name).count() if self._collection_exists(name) else 0
            if guard.invalidated:
                return 0
            try:
                current = self._snapshot(generation)
            except AppError as exc:
                if exc.error_code == "rag_generation_conflict":
                    return 0
                raise
            if current != name:
                return 0
            return result if not guard.invalidated else 0

    def replace_all(self, records: Sequence[VectorStoreRecord]) -> int:
        name = self.prepare_all(records)
        try:
            self.activate_prepared(name)
        except BaseException:
            self.discard_prepared(name)
            raise
        return len(records)

    def prepare_all(self, records: Sequence[VectorStoreRecord]) -> str:
        staged_bytes = sum(
            len(record.document.encode("utf-8"))
            + len(json.dumps(record.metadata, ensure_ascii=False).encode("utf-8"))
            + len(record.embedding) * 4
            + 256
            for record in records
        )
        required_free = staged_bytes + 10 * 1024 * 1024
        if shutil.disk_usage(self.persist_dir).free < required_free:
            raise AppError(
                "Vector index storage is low on free space. Rebuild was stopped before switching collections.",
                error_code="insufficient_storage",
                status_code=507,
            )
        # Capture the raw old pointer while the caller holds the writer guard.
        # Corrupt bytes are a valid recovery baseline, but permission/I/O errors
        # propagate and are never treated as corruption. The old collection is
        # only known when the snapshot itself is valid; never guess on corruption.
        with self._pointer_read_lock() as guard:
            baseline = self._read_pointer_snapshot()
            if guard.invalidated:
                raise AppError(
                    "RAG generation changed during preparation.",
                    error_code="rag_generation_conflict",
                    status_code=409,
                )
        staging_name = f"{self.base_collection_name[:38]}_stage_{os.urandom(8).hex()}"
        create_collection = getattr(self._client, "create_collection", None)
        if create_collection is not None:
            collection = create_collection(name=staging_name)
        else:
            collection = self._client.get_or_create_collection(name=staging_name)
        try:
            if records:
                for offset in range(0, len(records), 5000):
                    batch = records[offset : offset + 5000]
                    collection.add(
                        ids=[record.id for record in batch],
                        embeddings=[record.embedding for record in batch],
                        documents=[record.document for record in batch],
                        metadatas=[record.metadata for record in batch],
                    )
            if collection.count() != len(records):
                raise AppError("Incomplete staged RAG index.", error_code="rag_index_incomplete", status_code=500)
        except BaseException:
            self._cleanup(staging_name)
            raise
        self._prepared[staging_name] = _PreparedGeneration(baseline=baseline, expected_count=len(records))
        return staging_name

    def _sync_directory(self) -> None:
        fd = os.open(self.persist_dir, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _write_atomic(self, path: Path, contents: str) -> None:
        temp_pointer = path.with_name(f"{path.name}.{os.urandom(6).hex()}.tmp")
        try:
            with temp_pointer.open("x", encoding="utf-8") as stream:
                stream.write(contents)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_pointer, path)
            self._sync_directory()
        finally:
            try:
                temp_pointer.unlink(missing_ok=True)
            except OSError:
                pass

    def _switch_pointer(self, contents: str) -> None:
        with self._pointer_exclusive_lock():
            self._write_atomic(self.pointer_path, contents)

    def _cleanup(self, name: str) -> None:
        try:
            self._client.delete_collection(name)
        except Exception:
            # Cleanup must not invalidate an already published generation.
            pass

    def _owns_collection(self, name: str) -> bool:
        if name == self.base_collection_name:
            return True
        prefix = f"{self.base_collection_name[:38]}_stage_"
        if not name.startswith(prefix):
            return False
        suffix = name[len(prefix):]
        return len(suffix) == 16 and all(char in "0123456789abcdef" for char in suffix)

    def discard_prepared(self, generation_name: str) -> None:
        prepared = self._prepared.get(generation_name)
        if prepared is None:
            return
        try:
            with self._pointer_read_lock() as guard:
                current = self._read_pointer_snapshot()
                invalidated = guard.invalidated
        except OSError:
            # Cannot prove which collection is active; leave the orphan instead
            # of risking deletion of the published generation.
            return
        if invalidated or not current.valid or current.raw is None:
            # Missing or corrupt pointer cannot prove the staging collection is
            # not the active generation (for example, it switched and vanished).
            return
        if current.collection == generation_name:
            return
        if not self._owns_collection(generation_name):
            return
        del self._prepared[generation_name]
        self._cleanup(generation_name)

    def _assert_baseline_unchanged(self, prepared: _PreparedGeneration) -> None:
        if self._read_pointer_snapshot().raw != prepared.baseline.raw:
            raise AppError("Unknown or superseded RAG generation.", error_code="rag_generation_conflict", status_code=409)

    def _cleanup_old(self, baseline: _PointerSnapshot, new_name: str) -> None:
        if not baseline.valid or baseline.collection is None:
            # Corrupt pointer: the old collection is unknown. Keep orphans
            # instead of guessing and deleting the wrong collection.
            return
        if not self._owns_collection(baseline.collection):
            # A valid pointer alone does not prove this collection belongs to
            # this index (it may name another index or shared collection).
            return
        if baseline.collection != new_name:
            self._cleanup(baseline.collection)

    def activate_prepared(self, generation_name: str) -> None:
        # Standalone indexes cannot bypass an interrupted or managed publication.
        self._snapshot(None)
        prepared = self._validate_prepared(generation_name)
        with self._pointer_exclusive_lock():
            self._assert_baseline_unchanged(prepared)
            self._switch_pointer(generation_name)
            del self._prepared[generation_name]
        self._cleanup_old(prepared.baseline, generation_name)

    def _validate_prepared(self, generation_name: str) -> _PreparedGeneration:
        prepared = self._prepared.get(generation_name)
        if prepared is None:
            raise AppError("Unknown or superseded RAG generation.", error_code="rag_generation_conflict", status_code=409)
        self._assert_baseline_unchanged(prepared)
        if not self._collection_exists(generation_name):
            raise AppError("Prepared RAG generation is missing.", error_code="rag_generation_conflict", status_code=409)
        try:
            collection = self._client.get_collection(name=generation_name)
        except (LookupError, ValueError) as exc:
            raise AppError(
                "Prepared RAG generation is unavailable.",
                error_code="rag_generation_conflict",
                status_code=409,
            ) from exc
        if collection.count() != prepared.expected_count:
            raise AppError("Incomplete staged RAG index.", error_code="rag_index_incomplete", status_code=500)
        return prepared

    def fence_publication(self, name: str, generation: int) -> None:
        """Persist before DB commit. Only a verified rebuild may clear this fence."""
        if type(generation) is not int or generation < 1:
            raise AppError("Invalid RAG generation.", error_code="rag_pointer_invalid", status_code=503)
        prepared = self._validate_prepared(name)
        with self._pointer_exclusive_lock():
            self._assert_baseline_unchanged(prepared)
            self._write_atomic(self.pending_path, json.dumps({"collection": name, "generation": generation}))

    def publish_committed(self, name: str, generation: int) -> None:
        if type(generation) is not int or generation < 1:
            raise AppError("Invalid RAG generation.", error_code="rag_pointer_invalid", status_code=503)
        prepared = self._validate_prepared(name)
        try:
            raw_manifest = self.pending_path.read_bytes()
        except FileNotFoundError as exc:
            raise AppError("RAG publication incomplete; rebuild required.", error_code="rag_pending", status_code=503) from exc
        try:
            manifest_text = raw_manifest.decode("utf-8")
            decoded_manifest = _strict_json_object(manifest_text)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise AppError("RAG publication superseded.", error_code="rag_generation_conflict", status_code=409) from exc
        if set(decoded_manifest) != {"collection", "generation"}:
            raise AppError("RAG publication superseded.", error_code="rag_generation_conflict", status_code=409)
        if type(decoded_manifest.get("collection")) is not str or decoded_manifest.get("collection") != name:
            raise AppError("RAG publication superseded.", error_code="rag_generation_conflict", status_code=409)
        if type(decoded_manifest.get("generation")) is not int or decoded_manifest.get("generation") != generation:
            raise AppError("RAG publication superseded.", error_code="rag_generation_conflict", status_code=409)
        canonical_manifest = json.dumps({"collection": name, "generation": generation})
        with self._pointer_exclusive_lock():
            self._assert_baseline_unchanged(prepared)
            self._switch_pointer(canonical_manifest)
            self.pending_path.unlink()
            self._sync_directory()
            del self._prepared[name]
        self._cleanup_old(prepared.baseline, name)

    def _resolve_incremental_collection(self) -> tuple[str, bool]:
        self._require_ready()
        snapshot = self._read_pointer_snapshot()
        self._reject_invalid_pointer(snapshot)
        assert snapshot.collection is not None
        exists = self._collection_exists(snapshot.collection)
        if not exists and snapshot.raw is not None:
            raise AppError(
                "RAG collection is missing; run a full index rebuild.",
                error_code="rag_collection_missing",
                status_code=503,
            )
        return snapshot.collection, exists

    def upsert(self, records: Sequence[VectorStoreRecord]) -> int:
        with self._pointer_read_lock() as guard:
            name, exists = self._resolve_incremental_collection()
            if guard.invalidated:
                raise AppError(
                    "RAG generation changed during write.",
                    error_code="rag_generation_conflict",
                    status_code=409,
                )
            if not records:
                return 0
            if exists:
                collection = self._client.get_collection(name=name)
            else:
                collection = self._client.get_or_create_collection(name=name)
            collection.upsert(
                ids=[record.id for record in records],
                embeddings=[record.embedding for record in records],
                documents=[record.document for record in records],
                metadatas=[record.metadata for record in records],
            )
            if guard.invalidated:
                raise AppError(
                    "RAG generation changed during write.",
                    error_code="rag_generation_conflict",
                    status_code=409,
                )
            return len(records)

    def delete_ids(self, ids: Sequence[str]) -> None:
        with self._pointer_read_lock() as guard:
            name, exists = self._resolve_incremental_collection()
            if guard.invalidated:
                raise AppError(
                    "RAG generation changed during write.",
                    error_code="rag_generation_conflict",
                    status_code=409,
                )
            if ids and exists:
                self._client.get_collection(name).delete(ids=list(ids))
                if guard.invalidated:
                    raise AppError(
                        "RAG generation changed during write.",
                        error_code="rag_generation_conflict",
                        status_code=409,
                    )

    def query(
        self,
        query_embedding: Sequence[float],
        top_k: int,
        where: dict[str, Any] | None = None,
        *,
        generation: int | None = None,
    ) -> list[VectorSearchResult]:
        with self._pointer_read_lock() as guard:
            try:
                name = self._snapshot(generation)
            except AppError as exc:
                if exc.error_code == "rag_generation_conflict":
                    return []
                raise
            if guard.invalidated:
                return []
            if top_k <= 0 or not self._collection_exists(name):
                return []

            collection = self._client.get_collection(name=name)
            record_count = collection.count()
            if record_count == 0:
                return []

            query_args: dict[str, Any] = {
                "query_embeddings": [list(query_embedding)],
                "n_results": min(top_k, record_count),
            }
            if where:
                query_args["where"] = where
            result = collection.query(**query_args)

            ids = result.get("ids", [[]])[0]
            documents = result.get("documents", [[]])[0]
            metadatas = result.get("metadatas", [[]])[0]
            distances = result.get("distances", [[]])[0]

            matches: list[VectorSearchResult] = []
            for index, item_id in enumerate(ids):
                distance = distances[index] if index < len(distances) else None
                score = 0.0 if distance is None else 1 / (1 + float(distance))
                matches.append(
                    VectorSearchResult(
                        id=str(item_id),
                        document=str(documents[index] if index < len(documents) else ""),
                        metadata=dict(metadatas[index] if index < len(metadatas) and metadatas[index] else {}),
                        score=score,
                    )
                )
            try:
                current = self._snapshot(generation)
            except AppError as exc:
                if exc.error_code == "rag_generation_conflict":
                    return []
                raise
            if guard.invalidated or current != name:
                return []
            return matches

    def _collection_exists(self, name: str) -> bool:
        existing = self._client.list_collections()
        names = {item if isinstance(item, str) else item.name for item in existing}
        return name in names
