from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import PublicationItem, PublicationJob
from app.services.knowledge import jobs as jobs_module
from app.services.knowledge import publication as publication_module
from app.services.knowledge.publication import KnowledgePublicationService
from app.tests.async_db import open_test_session
from app.tests.test_knowledge_publication import FakeEmbedder, FakeVectorStore, _seed_drafts


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class BarrierVectorStore(FakeVectorStore):
    def __init__(self) -> None:
        super().__init__()
        self.pending = False
        self.upsert_calls = 0
        self.guard_locked = False

    def write_guard(self):
        from contextlib import asynccontextmanager

        @asynccontextmanager
        async def guard():
            self.guard_locked = True
            try:
                yield
            finally:
                self.guard_locked = False

        return guard()

    def _require_ready(self) -> None:
        if self.pending:
            raise AppError(
                "RAG publication incomplete; rebuild required.",
                error_code="rag_pending",
                status_code=503,
            )

    def upsert(self, records):
        if records:
            self.upsert_calls += 1
            self._require_ready()
            assert self.guard_locked
        return super().upsert(records)


class RaisingEmbedder(FakeEmbedder):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    def embed_texts(self, texts):
        self.calls += 1
        raise self.error


def test_rag_pending_preflight_defers_without_embedding_and_respects_queued_deadline(tmp_path):
    db_path = str(tmp_path / "publication-preflight-pending.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            store = BarrierVectorStore()
            store.pending = True
            embedder = FakeEmbedder()
            service = KnowledgePublicationService(session, embedder, store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="pending-preflight",
            )
            job_id = job.id
            before = datetime.now(UTC)
            await service.run_publication(job_id)

            deferred = await service.get_publication(job_id)
            assert deferred.state == "queued"
            assert deferred.lease_owner is None
            assert deferred.lease_until is not None
            retry_delay = _as_utc(deferred.lease_until) - before
            assert timedelta(seconds=25) <= retry_delay <= timedelta(seconds=35)
            assert "RAG publication incomplete" in (deferred.error or "")
            assert embedder.calls == 0
            assert store.upsert_calls == 0

            items = (await session.execute(
                select(PublicationItem).where(PublicationItem.job_id == job_id)
            )).scalars().all()
            assert len(items) == 1
            item = items[0]
            assert item.state == "queued"
            assert item.error is None
            assert (item.knowledge_entry_id, item.revision_id, item.expected_lock_version) == (
                entry_id, revision_id, 1,
            )
            entry = await session.get(KnowledgeEntry, entry_id)
            assert entry.published_revision_id is None
            assert entry.draft_revision_id == revision_id

            # The queued deadline hides the deferred job and blocks an early direct claim.
            assert await service.pending_job_ids() == []
            lease_before = deferred.lease_until
            await service.run_publication(job_id)
            assert embedder.calls == 0
            still_deferred = await service.get_publication(job_id)
            assert still_deferred.state == "queued"
            assert still_deferred.lease_owner is None
            assert still_deferred.lease_until == lease_before

            # Once the deadline passes and the barrier clears, the same snapshot recovers.
            still_deferred.lease_until = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            store.pending = False
            assert await service.pending_job_ids() == [job_id]
            await service.run_publication(job_id)
            assert (await service.get_publication(job_id)).state == "succeeded"
            assert embedder.calls == 1
            assert store.upsert_calls == 1
            refreshed = await session.get(KnowledgeEntry, entry_id)
            assert refreshed.published_revision_id == revision_id
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_rag_pending_inside_writer_lock_defers_after_embeddings_and_recovers(tmp_path):
    db_path = str(tmp_path / "publication-lock-pending.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            store = BarrierVectorStore()
            store.pending = False

            class BarrierAppearsDuringEmbedding(FakeEmbedder):
                def embed_texts(self, texts):
                    if self.calls == 0:
                        store.pending = True
                    return super().embed_texts(texts)

            embedder = BarrierAppearsDuringEmbedding()
            service = KnowledgePublicationService(session, embedder, store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="pending-during-upsert",
            )
            job_id = job.id
            await service.run_publication(job_id)

            deferred = await service.get_publication(job_id)
            assert deferred.state == "queued"
            assert deferred.lease_owner is None
            assert deferred.lease_until is not None
            assert _as_utc(deferred.lease_until) > datetime.now(UTC) + timedelta(seconds=20)
            assert embedder.calls == 1
            assert store.upsert_calls == 1
            assert store.records == {}
            item = (await session.execute(
                select(PublicationItem).where(PublicationItem.job_id == job_id)
            )).scalar_one()
            assert item.state == "queued"
            assert item.revision_id == revision_id
            entry = await session.get(KnowledgeEntry, entry_id)
            assert entry.published_revision_id is None
            assert entry.draft_revision_id == revision_id
            assert await service.pending_job_ids() == []

            deferred.lease_until = datetime.now(UTC) - timedelta(seconds=1)
            store.pending = False
            await session.commit()
            await service.run_publication(job_id)
            assert (await service.get_publication(job_id)).state == "succeeded"
            assert embedder.calls == 2
            assert len(store.records) == 1
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_only_rag_pending_is_deferred_other_errors_stay_failed(tmp_path):
    db_path = str(tmp_path / "publication-other-errors.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            errors = [
                AppError("RAG conflict", error_code="rag_generation_conflict", status_code=409),
                AppError("The selected drafts contain no indexable text.", error_code="empty_publication"),
                RuntimeError("unexpected worker error"),
            ]
            for index, error in enumerate(errors):
                service = KnowledgePublicationService(session, RaisingEmbedder(error), FakeVectorStore())
                job = await service.create_publication(
                    [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                    idempotency_key=f"other-error-{index}",
                )
                job_id = job.id
                await service.run_publication(job_id)
                failed = await service.get_publication(job_id)
                assert failed.state == "failed"
                assert failed.lease_owner is None
                assert failed.lease_until is None
                if isinstance(error, AppError):
                    expected_error = error.message if error.message == "RAG conflict" else ("RAG publication superseded." if error.error_code == "rag_generation_conflict" else error.message)
                    assert expected_error in (failed.error or "")
                else:
                    assert failed.error == "Publication failed due to an internal error."
                item = (await session.execute(
                    select(PublicationItem).where(PublicationItem.job_id == job_id)
                )).scalar_one()
                assert item.state == "failed"
                assert item.revision_id == revision_id
                assert await service.pending_job_ids() == []
                entry = await session.get(KnowledgeEntry, entry_id)
                assert entry.published_revision_id is None
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_stale_owner_cannot_defer_a_newer_claim(tmp_path):
    db_path = str(tmp_path / "publication-stale-owner.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedPendingStore(FakeVectorStore):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def upsert(self, records):
            if records:
                self.started.set()
                assert self.release.wait(3)
                raise AppError(
                    "RAG publication incomplete; rebuild required.",
                    error_code="rag_pending",
                    status_code=503,
                )
            return 0

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            store = GatedPendingStore()
            service = KnowledgePublicationService(session, FakeEmbedder(), store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="stale-owner-race",
            )
            job_id = job.id
            task = asyncio.create_task(service.run_publication(job_id))
            try:
                assert await asyncio.to_thread(store.started.wait, 2)
                new_lease = datetime.now(UTC) + timedelta(seconds=120)
                async with sessions() as newer:
                    await newer.execute(
                        update(PublicationJob)
                        .where(PublicationJob.id == job_id)
                        .values(
                            state="preparing",
                            lease_owner="new-owner",
                            lease_until=new_lease,
                            error=None,
                        )
                    )
                    await newer.execute(
                        update(PublicationItem)
                        .where(PublicationItem.job_id == job_id)
                        .values(state="preparing", error="new-owner-processing")
                    )
                    await newer.commit()
                store.release.set()
                await asyncio.wait_for(task, 3)

                async with sessions() as check:
                    current = await check.get(PublicationJob, job_id)
                    assert current.state == "preparing"
                    assert current.lease_owner == "new-owner"
                    assert current.lease_until is not None
                    assert _as_utc(current.lease_until) >= new_lease - timedelta(seconds=1)
                    item = (await check.execute(
                        select(PublicationItem).where(PublicationItem.job_id == job_id)
                    )).scalar_one()
                    assert item.state == "preparing"
                    assert item.error == "new-owner-processing"
            finally:
                store.release.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_active_preparing_lease_is_not_reclaimed_until_expired(tmp_path):
    db_path = str(tmp_path / "publication-active-lease.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            embedder = FakeEmbedder()
            service = KnowledgePublicationService(session, embedder, FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="active-lease",
            )
            job_id = job.id
            job.state = "preparing"
            job.lease_owner = "active-worker"
            job.lease_until = datetime.now(UTC) + timedelta(seconds=60)
            await session.commit()

            assert await service.pending_job_ids() == []
            assert await service.run_publication(job_id) is False
            still_active = await service.get_publication(job_id)
            assert still_active.state == "preparing"
            assert still_active.lease_owner == "active-worker"
            assert embedder.calls == 0

            still_active.lease_until = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            assert await service.pending_job_ids() == [job_id]
            assert await service.run_publication(job_id) is True
            assert (await service.get_publication(job_id)).state == "succeeded"
            assert embedder.calls == 1
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_manual_retry_clears_lease_and_keeps_snapshot_when_immediately_reclaimable(tmp_path):
    db_path = str(tmp_path / "publication-retry-clears-lease.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            failed_service = KnowledgePublicationService(
                session, RaisingEmbedder(RuntimeError("transient failure")), FakeVectorStore()
            )
            job = await failed_service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="retry-clears-lease",
            )
            job_id = job.id
            await failed_service.run_publication(job_id)
            assert (await failed_service.get_publication(job_id)).state == "failed"

            stored = await session.get(PublicationJob, job_id)
            stored.lease_owner = "stale-worker"
            stored.lease_until = datetime.now(UTC) + timedelta(hours=1)
            await session.execute(
                update(PublicationItem)
                .where(PublicationItem.job_id == job_id)
                .values(state="failed", error="old error")
            )
            await session.commit()

            retried = await failed_service.retry_publication(job_id)
            assert retried.state == "queued"
            assert retried.error is None
            assert retried.lease_owner is None
            assert retried.lease_until is None
            item = (await session.execute(
                select(PublicationItem).where(PublicationItem.job_id == job_id)
            )).scalar_one()
            assert item.state == "queued"
            assert item.error is None
            assert (item.knowledge_entry_id, item.revision_id, item.expected_lock_version) == (
                entry_id, revision_id, 1,
            )
            # A stale lease from the failed attempt must not delay manual retry.
            assert await failed_service.pending_job_ids() == [job_id]

            recovering = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            assert await recovering.run_publication(job_id) is True
            assert (await recovering.get_publication(job_id)).state == "succeeded"
            entry = await session.get(KnowledgeEntry, entry_id)
            assert entry.published_revision_id == revision_id
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_publication_worker_preflights_barrier_without_hot_loop_or_embeddings(tmp_path, monkeypatch):
    db_path = str(tmp_path / "publication-worker-pending.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class RecordingAsyncio:
        CancelledError = asyncio.CancelledError
        to_thread = staticmethod(asyncio.to_thread)

        def __init__(self) -> None:
            self.delays: list[float] = []
            self.slept = asyncio.Event()

        async def sleep(self, delay: float) -> None:
            self.delays.append(delay)
            self.slept.set()
            await asyncio.Event().wait()

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = BarrierVectorStore()
        store.pending = True
        embedder = FakeEmbedder()
        embedder_factory_calls = 0

        def fake_embedded(*_args, **_kwargs):
            nonlocal embedder_factory_calls
            embedder_factory_calls += 1
            return embedder

        class SessionContext:
            async def __aenter__(self):
                self._session = sessions()
                return self._session

            async def __aexit__(self, *args):
                await self._session.close()

        try:
            service = KnowledgePublicationService(session, embedder, store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="worker-pending-barrier",
            )
            job_id = job.id
            await session.close()

            from app.api import chat

            monkeypatch.setattr(jobs_module, "AsyncSessionLocal", SessionContext)
            monkeypatch.setattr(chat, "get_cached_embedder", fake_embedded)
            monkeypatch.setattr(chat, "get_cached_vector_store", lambda *_args: store)
            recorder = RecordingAsyncio()
            monkeypatch.setattr(jobs_module, "asyncio", recorder)
            settings = SimpleNamespace(
                embedding_model_name="fake-publication-embedder",
                model_cache_root=tmp_path,
                chroma_persist_root=tmp_path,
                rag_collection_name="publication-test",
            )
            task = asyncio.create_task(jobs_module.run_publication_worker(settings))
            try:
                await asyncio.wait_for(recorder.slept.wait(), 3)
                assert recorder.delays == [1]
                assert embedder.calls == 0
                assert store.upsert_calls == 0
                assert embedder_factory_calls == 1

                async with sessions() as check:
                    deferred = await check.get(PublicationJob, job_id)
                    assert deferred.state == "queued"
                    assert deferred.lease_owner is None
                    assert deferred.lease_until is not None
                    assert _as_utc(deferred.lease_until) > datetime.now(UTC) + timedelta(seconds=20)
                    assert await KnowledgePublicationService(check).pending_job_ids() == []
                await asyncio.sleep(0.05)
                assert recorder.delays == [1]
                assert embedder.calls == 0
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

            # After the deadline the worker reclaims and publishes the original snapshot.
            async with sessions() as expire:
                deferred = await expire.get(PublicationJob, job_id)
                deferred.lease_until = datetime.now(UTC) - timedelta(seconds=1)
                await expire.commit()
            store.pending = False
            recorder.delays.clear()
            recorder.slept.clear()
            task = asyncio.create_task(jobs_module.run_publication_worker(settings))
            try:
                await asyncio.wait_for(recorder.slept.wait(), 3)
                assert recorder.delays == [1]
                assert embedder.calls == 1
                assert store.upsert_calls == 1
                async with sessions() as check:
                    recovered = await check.get(PublicationJob, job_id)
                    assert recovered.state == "succeeded"
                    entry = await check.get(KnowledgeEntry, entry_id)
                    assert entry.published_revision_id == revision_id
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_claim_and_items_prepare_roll_back_together_on_failure(tmp_path):
    db_path = str(tmp_path / "publication-claim-atomic.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        from sqlalchemy import event

        engine, session = await open_test_session(db_path)
        failed_once = False

        def fail_items_update(_conn, _cursor, statement, _parameters, _context, _many):
            nonlocal failed_once
            if not failed_once and statement.lstrip().upper().startswith("UPDATE KNOWLEDGE_PUBLICATION_ITEMS"):
                failed_once = True
                raise RuntimeError("simulated failure while preparing items")

        event.listen(engine.sync_engine, "before_cursor_execute", fail_items_update)
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="claim-items-atomic",
            )
            job_id = job.id
            try:
                await service.run_publication(job_id)
                raise AssertionError("injected item update failure must propagate")
            except RuntimeError as exc:
                assert "simulated failure" in str(exc)
            await session.rollback()

            async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                persisted = await check.get(PublicationJob, job_id)
                assert persisted.state == "queued"
                assert persisted.lease_owner is None
                assert persisted.lease_until is None
                item = (await check.execute(
                    select(PublicationItem).where(PublicationItem.job_id == job_id)
                )).scalar_one()
                assert item.state == "queued"
                assert item.error is None
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", fail_items_update)
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_two_sessions_claim_same_queued_job_without_double_execution(tmp_path):
    db_path = str(tmp_path / "publication-two-claim-sessions.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="two-session-claim",
            )
            job_id = job.id
            await seed.close()

            store = FakeVectorStore()
            embedder_a, embedder_b = FakeEmbedder(), FakeEmbedder()

            async def run_with(embedder: FakeEmbedder):
                async with sessions() as worker_session:
                    return await KnowledgePublicationService(
                        worker_session, embedder, store
                    ).run_publication(job_id)

            results = await asyncio.wait_for(
                asyncio.gather(run_with(embedder_a), run_with(embedder_b)),
                5,
            )
            assert sorted(results) == [False, True]
            assert embedder_a.calls + embedder_b.calls == 1
            async with sessions() as check:
                persisted = await check.get(PublicationJob, job_id)
                assert persisted.state == "succeeded"
                item = (await check.execute(
                    select(PublicationItem).where(PublicationItem.job_id == job_id)
                )).scalar_one()
                assert item.state == "succeeded"
                entry = await check.get(KnowledgeEntry, entry_id)
                assert entry.published_revision_id == revision_id
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_stale_retry_cannot_requeue_a_job_that_already_succeeded(tmp_path, monkeypatch):
    db_path = str(tmp_path / "publication-stale-retry.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(
                seed, RaisingEmbedder(RuntimeError("initial failure")), FakeVectorStore()
            )
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="stale-retry-race",
            )
            job_id = job.id
            await service.run_publication(job_id)
            assert (await service.get_publication(job_id)).state == "failed"
            await seed.close()

            read_done, release = asyncio.Event(), asyncio.Event()
            async with sessions() as stale_session, sessions() as other_session:
                stale_service = KnowledgePublicationService(stale_session, FakeEmbedder(), FakeVectorStore())
                original_get = stale_service.get_publication

                async def gated_get(target_job_id: str):
                    result = await original_get(target_job_id)
                    read_done.set()
                    await release.wait()
                    return result

                monkeypatch.setattr(stale_service, "get_publication", gated_get)
                task = asyncio.create_task(stale_service.retry_publication(job_id))
                try:
                    await asyncio.wait_for(read_done.wait(), 2)
                    await other_session.execute(
                        update(PublicationJob)
                        .where(PublicationJob.id == job_id)
                        .values(state="succeeded", error=None, lease_owner=None, lease_until=None)
                    )
                    await other_session.execute(
                        update(PublicationItem)
                        .where(PublicationItem.job_id == job_id)
                        .values(state="succeeded", error=None)
                    )
                    await other_session.commit()
                    release.set()
                    with pytest.raises(AppError) as exc_info:
                        await asyncio.wait_for(task, 2)
                    assert exc_info.value.error_code == "publication_not_retryable"
                finally:
                    release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)

                async with sessions() as check:
                    persisted = await check.get(PublicationJob, job_id)
                    assert persisted.state == "succeeded"
                    assert persisted.lease_owner is None
                    item = (await check.execute(
                        select(PublicationItem).where(PublicationItem.job_id == job_id)
                    )).scalar_one()
                    assert item.state == "succeeded"
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_stale_owner_failure_cannot_mark_new_worker_job_failed(tmp_path):
    db_path = str(tmp_path / "publication-stale-failed.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedFailureEmbedder(FakeEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def embed_texts(self, texts):
            self.calls += 1
            self.started.set()
            assert self.release.wait(3)
            raise RuntimeError("old owner failure")

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="stale-failed-race",
            )
            job_id = job.id
            await seed.close()

            embedder = GatedFailureEmbedder()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, embedder, FakeVectorStore())
                task = asyncio.create_task(old_service.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(embedder.started.wait, 2)
                    new_lease = datetime.now(UTC) + timedelta(seconds=120)
                    async with sessions() as newer:
                        await newer.execute(
                            update(PublicationJob)
                            .where(PublicationJob.id == job_id)
                            .values(
                                state="preparing",
                                lease_owner="new-owner",
                                lease_until=new_lease,
                                error=None,
                            )
                        )
                        await newer.execute(
                            update(PublicationItem)
                            .where(PublicationItem.job_id == job_id)
                            .values(state="preparing", error="new-owner-processing")
                        )
                        await newer.commit()
                    embedder.release.set()
                    await asyncio.wait_for(task, 3)

                    async with sessions() as check:
                        persisted = await check.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_owner == "new-owner"
                        assert persisted.error is None
                        item = (await check.execute(
                            select(PublicationItem).where(PublicationItem.job_id == job_id)
                        )).scalar_one()
                        assert item.state == "preparing"
                        assert item.error == "new-owner-processing"
                finally:
                    embedder.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_heartbeat_renews_lease_during_long_embedding(tmp_path, monkeypatch):
    db_path = str(tmp_path / "publication-heartbeat.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedEmbedder(FakeEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def embed_texts(self, texts):
            self.calls += 1
            self.started.set()
            assert self.release.wait(3)
            return super().embed_texts(texts)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="heartbeat-long-task",
            )
            job_id = job.id
            await seed.close()

            monkeypatch.setattr(publication_module, "LEASE_SECONDS", 0.45)
            embedder = GatedEmbedder()
            async with sessions() as worker_session:
                worker = KnowledgePublicationService(worker_session, embedder, FakeVectorStore())
                task = asyncio.create_task(worker.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(embedder.started.wait, 2)
                    await asyncio.sleep(0.7)
                    async with sessions() as observer:
                        persisted = await observer.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_owner is not None
                        assert persisted.lease_until is not None
                        assert _as_utc(persisted.lease_until) > datetime.now(UTC) + timedelta(seconds=0.1)
                    embedder.release.set()
                    assert await asyncio.wait_for(task, 3) is True
                    assert (await worker.get_publication(job_id)).state == "succeeded"
                finally:
                    embedder.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_old_owner_stops_before_vector_write_after_lease_is_stolen(tmp_path):
    db_path = str(tmp_path / "publication-stolen-before-write.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedEmbedder(FakeEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def embed_texts(self, texts):
            self.calls += 1
            self.started.set()
            assert self.release.wait(3)
            return super().embed_texts(texts)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="stolen-before-vector-write",
            )
            job_id = job.id
            await seed.close()

            embedder = GatedEmbedder()
            store = BarrierVectorStore()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, embedder, store)
                task = asyncio.create_task(old_service.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(embedder.started.wait, 2)
                    new_lease = datetime.now(UTC) + timedelta(seconds=120)
                    async with sessions() as newer:
                        await newer.execute(
                            update(PublicationJob)
                            .where(PublicationJob.id == job_id)
                            .values(state="preparing", lease_owner="new-owner", lease_until=new_lease, error=None)
                        )
                        await newer.execute(
                            update(PublicationItem)
                            .where(PublicationItem.job_id == job_id)
                            .values(state="preparing", error="new-owner-processing")
                        )
                        await newer.commit()
                    embedder.release.set()
                    assert await asyncio.wait_for(task, 3) is True
                    assert store.upsert_calls == 0
                    assert store.records == {}
                    async with sessions() as check:
                        persisted = await check.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_owner == "new-owner"
                        assert persisted.error is None
                        entry = await check.get(KnowledgeEntry, entry_id)
                        assert entry.published_revision_id is None
                finally:
                    embedder.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_expired_old_owner_cannot_commit_or_mark_failed(tmp_path):
    db_path = str(tmp_path / "publication-expired-commit.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedStore(FakeVectorStore):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def upsert(self, records):
            if records:
                self.started.set()
                assert self.release.wait(3)
            return super().upsert(records)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="expired-owner-commit",
            )
            job_id = job.id
            await seed.close()

            store = GatedStore()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, FakeEmbedder(), store)
                old_service._lease_session_maker = lambda: None
                task = asyncio.create_task(old_service.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(store.started.wait, 2)
                    async with sessions() as other:
                        job_row = await other.get(PublicationJob, job_id)
                        old_owner = job_row.lease_owner
                        assert old_owner is not None
                        await other.execute(
                            update(PublicationJob)
                            .where(PublicationJob.id == job_id)
                            .values(lease_until=datetime.now(UTC) - timedelta(seconds=1))
                        )
                        await other.commit()
                    store.release.set()
                    assert await asyncio.wait_for(task, 3) is True
                    async with sessions() as check:
                        persisted = await check.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_owner == old_owner
                        assert persisted.lease_until is not None
                        assert _as_utc(persisted.lease_until) < datetime.now(UTC)
                        entry = await check.get(KnowledgeEntry, entry_id)
                        assert entry.published_revision_id is None
                finally:
                    store.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_old_owner_cannot_commit_or_fail_job_after_new_worker_claims_during_upsert(tmp_path):
    db_path = str(tmp_path / "publication-stolen-commit.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedStore(FakeVectorStore):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def upsert(self, records):
            if records:
                self.started.set()
                assert self.release.wait(3)
            return super().upsert(records)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="stolen-during-upsert-commit",
            )
            job_id = job.id
            await seed.close()

            store = GatedStore()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, FakeEmbedder(), store)
                task = asyncio.create_task(old_service.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(store.started.wait, 2)
                    new_lease = datetime.now(UTC) + timedelta(seconds=120)
                    async with sessions() as newer:
                        await newer.execute(
                            update(PublicationJob)
                            .where(PublicationJob.id == job_id)
                            .values(state="preparing", lease_owner="new-owner", lease_until=new_lease, error=None)
                        )
                        await newer.execute(
                            update(PublicationItem)
                            .where(PublicationItem.job_id == job_id)
                            .values(state="preparing", error="new-owner-processing")
                        )
                        await newer.commit()
                    store.release.set()
                    assert await asyncio.wait_for(task, 3) is True
                    async with sessions() as check:
                        persisted = await check.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_owner == "new-owner"
                        assert persisted.error is None
                        item = (await check.execute(
                            select(PublicationItem).where(PublicationItem.job_id == job_id)
                        )).scalar_one()
                        assert item.state == "preparing"
                        assert item.error == "new-owner-processing"
                        entry = await check.get(KnowledgeEntry, entry_id)
                        assert entry.published_revision_id is None
                finally:
                    store.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_heartbeat_cannot_renew_an_already_expired_lease(tmp_path):
    db_path = str(tmp_path / "publication-heartbeat-expired.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="heartbeat-expired-lease",
            )
            job_id = job.id
            job.state = "preparing"
            job.lease_owner = "expired-owner"
            expired_at = datetime.now(UTC) - timedelta(seconds=5)
            job.lease_until = expired_at
            await session.commit()

            monkeypatch_seconds = 0.05
            original_lease_seconds = publication_module.LEASE_SECONDS
            original_interval = publication_module.LEASE_RENEW_INTERVAL_SECONDS
            publication_module.LEASE_SECONDS = monkeypatch_seconds
            publication_module.LEASE_RENEW_INTERVAL_SECONDS = 0.01
            try:
                maker = service._lease_session_maker()
                assert maker is not None
                lost = asyncio.Event()
                task = asyncio.create_task(service._lease_heartbeat(job_id, "expired-owner", maker, lost))
                await asyncio.wait_for(task, 1)
                assert lost.is_set()
                async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                    persisted = await check.get(PublicationJob, job_id)
                    assert persisted.state == "preparing"
                    assert persisted.lease_owner == "expired-owner"
                    assert persisted.lease_until is not None
                    assert _as_utc(persisted.lease_until) < datetime.now(UTC)
            finally:
                publication_module.LEASE_SECONDS = original_lease_seconds
                publication_module.LEASE_RENEW_INTERVAL_SECONDS = original_interval
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_double_cancellation_keeps_writer_guard_until_upsert_thread_completes(tmp_path):
    db_path = str(tmp_path / "publication-double-cancel.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class DoubleCancelStore(FakeVectorStore):
        locked = False

        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def write_guard(self):
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def guard():
                self.locked = True
                try:
                    yield
                finally:
                    self.locked = False

            return guard()

        def upsert(self, records):
            if records:
                self.started.set()
                assert self.release.wait(3)
                assert self.locked
            return super().upsert(records)

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        store = DoubleCancelStore()
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="double-cancel-guard",
            )
            task = asyncio.create_task(service.run_publication(job.id))
            try:
                assert await asyncio.to_thread(store.started.wait, 2)
                task.cancel()
                await asyncio.sleep(0.05)
                task.cancel()
                await asyncio.sleep(0.05)
                assert store.locked
                assert not task.done()
                store.release.set()
                try:
                    await asyncio.wait_for(task, 3)
                    raise AssertionError("cancellation must propagate")
                except asyncio.CancelledError:
                    pass
                assert not store.locked
            finally:
                store.release.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_heartbeat_transient_error_is_unknown_and_does_not_cancel_publication(tmp_path, monkeypatch):
    db_path = str(tmp_path / "publication-heartbeat-transient.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class GatedEmbedder(FakeEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def embed_texts(self, texts):
            self.calls += 1
            self.started.set()
            assert self.release.wait(3)
            return super().embed_texts(texts)

    class FailingSession:
        def __init__(self, bind):
            self.bind = bind

        async def execute(self, *_args, **_kwargs):
            raise OSError("temporary database connection loss")

        async def commit(self):
            pass

    class FailingContext:
        def __init__(self, bind):
            self.bind = bind

        async def __aenter__(self):
            return FailingSession(self.bind)

        async def __aexit__(self, *_args):
            return False

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        store = FakeVectorStore()
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="heartbeat-transient-error",
            )
            job_id = job.id
            await session.close()

            monkeypatch.setattr(publication_module, "LEASE_SECONDS", 0.5)
            monkeypatch.setattr(publication_module, "LEASE_RENEW_INTERVAL_SECONDS", 0.01)
            async with async_sessionmaker(engine, expire_on_commit=False)() as worker_session:
                embedder = GatedEmbedder()
                worker = KnowledgePublicationService(worker_session, embedder, store)
                real_maker = worker._lease_session_maker()
                assert real_maker is not None
                calls = 0

                def flaky_maker():
                    nonlocal calls
                    calls += 1
                    if calls == 1:
                        return FailingContext(engine)
                    return real_maker()

                monkeypatch.setattr(worker, "_lease_session_maker", lambda: flaky_maker)
                task = asyncio.create_task(worker.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(embedder.started.wait, 2)
                    await asyncio.sleep(0.7)
                    async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                        persisted = await check.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_until is not None
                        assert _as_utc(persisted.lease_until) > datetime.now(UTC)
                    embedder.release.set()
                    assert await asyncio.wait_for(task, 3) is True
                    assert calls >= 2
                    assert (await worker.get_publication(job_id)).state == "succeeded"
                finally:
                    embedder.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_post_write_lease_loss_compensates_unpublished_vectors(tmp_path):
    db_path = str(tmp_path / "publication-compensate-leased.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class TrackingStore(FakeVectorStore):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()
            self.deleted: list[str] = []

        def upsert(self, records):
            if records:
                self.started.set()
                assert self.release.wait(3)
            return super().upsert(records)

        def delete_ids(self, ids):
            self.deleted.extend(ids)
            super().delete_ids(ids)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="compensate-post-write-lease-loss",
            )
            job_id = job.id
            await seed.close()

            store = TrackingStore()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, FakeEmbedder(), store)
                task = asyncio.create_task(old_service.run_publication(job_id))
                try:
                    assert await asyncio.to_thread(store.started.wait, 2)
                    async with sessions() as newer:
                        await newer.execute(
                            update(PublicationJob)
                            .where(PublicationJob.id == job_id)
                            .values(
                                state="preparing",
                                lease_owner="new-owner",
                                lease_until=datetime.now(UTC) + timedelta(seconds=120),
                                error=None,
                            )
                        )
                        await newer.commit()
                    store.release.set()
                    assert await asyncio.wait_for(task, 3) is True
                    assert store.records == {}
                    assert len(store.deleted) == 1
                    async with sessions() as check:
                        persisted = await check.get(PublicationJob, job_id)
                        assert persisted.state == "preparing"
                        assert persisted.lease_owner == "new-owner"
                        entry = await check.get(KnowledgeEntry, entry_id)
                        assert entry.published_revision_id is None
                finally:
                    store.release.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_post_write_compensation_keeps_vectors_already_committed_for_same_revision(tmp_path):
    db_path = str(tmp_path / "publication-compensate-shared-revision.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class TrackingStore(FakeVectorStore):
        def __init__(self) -> None:
            super().__init__()
            self.deleted: list[str] = []

        def delete_ids(self, ids):
            self.deleted.extend(ids)
            super().delete_ids(ids)

    class GatedEmbedder(FakeEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def embed_texts(self, texts):
            self.calls += 1
            self.started.set()
            assert self.release.wait(3)
            return super().embed_texts(texts)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            seed_service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            old_job = await seed_service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="same-revision-old-job",
            )
            good_job = await seed_service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="same-revision-good-job",
            )
            await seed.close()

            store = TrackingStore()
            old_embedder = GatedEmbedder()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, old_embedder, store)
                old_task = asyncio.create_task(old_service.run_publication(old_job.id))
                try:
                    assert await asyncio.to_thread(old_embedder.started.wait, 2)
                    async with sessions() as good_session:
                        good_service = KnowledgePublicationService(
                            good_session, FakeEmbedder(), store
                        )
                        assert await good_service.run_publication(good_job.id) is True
                        assert (await good_service.get_publication(good_job.id)).state == "succeeded"
                    assert len(store.records) == 1
                    old_embedder.release.set()
                    assert await asyncio.wait_for(old_task, 3) is True
                    assert store.records, "committed vectors for the same revision must not be deleted"
                    assert store.deleted == []
                    async with sessions() as check:
                        old_persisted = await check.get(PublicationJob, old_job.id)
                        assert old_persisted.state == "failed"
                        entry = await check.get(KnowledgeEntry, entry_id)
                        assert entry.published_revision_id == revision_id
                finally:
                    old_embedder.release.set()
                    if not old_task.done():
                        old_task.cancel()
                        await asyncio.gather(old_task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_failed_task_cannot_overwrite_already_committed_same_id_vectors(tmp_path):
    db_path = str(tmp_path / "publication-no-overwrite-committed.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class TrackingStore(FakeVectorStore):
        def __init__(self) -> None:
            super().__init__()
            self.writes = 0

        def upsert(self, records):
            if records:
                self.writes += 1
            return super().upsert(records)

    class GatedEmbedder(FakeEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.started = threading.Event()
            self.release = threading.Event()

        def embed_texts(self, texts):
            self.calls += 1
            self.started.set()
            assert self.release.wait(3)
            return super().embed_texts(texts)

    async def scenario() -> None:
        engine, seed = await open_test_session(db_path)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            seed_service = KnowledgePublicationService(seed, FakeEmbedder(), FakeVectorStore())
            old_job = await seed_service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="no-overwrite-old-job",
            )
            good_job = await seed_service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="no-overwrite-good-job",
            )
            await seed.close()

            store = TrackingStore()
            old_embedder = GatedEmbedder()
            async with sessions() as old_session:
                old_service = KnowledgePublicationService(old_session, old_embedder, store)
                old_task = asyncio.create_task(old_service.run_publication(old_job.id))
                try:
                    assert await asyncio.to_thread(old_embedder.started.wait, 2)
                    async with sessions() as good_session:
                        good_service = KnowledgePublicationService(
                            good_session, FakeEmbedder(), store
                        )
                        assert await good_service.run_publication(good_job.id) is True
                        assert (await good_service.get_publication(good_job.id)).state == "succeeded"
                    assert store.writes == 1
                    committed_before = dict(store.records)
                    old_embedder.release.set()
                    assert await asyncio.wait_for(old_task, 3) is True
                    assert store.writes == 1, "failed task must not overwrite committed vectors"
                    assert store.records == committed_before
                    async with sessions() as check:
                        old_persisted = await check.get(PublicationJob, old_job.id)
                        assert old_persisted.state == "failed"
                        assert "Another publication changed the published version" in (old_persisted.error or "")
                        entry = await check.get(KnowledgeEntry, entry_id)
                        assert entry.published_revision_id == revision_id
                finally:
                    old_embedder.release.set()
                    if not old_task.done():
                        old_task.cancel()
                        await asyncio.gather(old_task, return_exceptions=True)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_compensation_survives_repeated_cancellation_and_propagates_original_cancel(tmp_path, monkeypatch):
    db_path = str(tmp_path / "publication-cancel-compensation.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class ProtectedCompensationStore(FakeVectorStore):
        locked = False

        def __init__(self) -> None:
            super().__init__()
            self.upsert_started = threading.Event()
            self.upsert_release = threading.Event()
            self.delete_started = threading.Event()
            self.delete_release = threading.Event()
            self.delete_finished = threading.Event()

        def write_guard(self):
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def guard():
                self.locked = True
                try:
                    yield
                finally:
                    self.locked = False

            return guard()

        def upsert(self, records):
            if records:
                self.upsert_started.set()
                assert self.upsert_release.wait(3)
                assert self.locked
            return super().upsert(records)

        def delete_ids(self, ids):
            self.delete_started.set()
            assert self.delete_release.wait(3)
            assert self.locked
            super().delete_ids(ids)
            self.delete_finished.set()

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        store = ProtectedCompensationStore()
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="cancel-protected-compensation",
            )
            comp_started, comp_release = asyncio.Event(), asyncio.Event()
            original_compensate = service._compensate_unpublished_vectors

            async def gated_compensate(job_id: str, records):
                comp_started.set()
                await comp_release.wait()
                return await original_compensate(job_id, records)

            monkeypatch.setattr(service, "_compensate_unpublished_vectors", gated_compensate)
            task = asyncio.create_task(service.run_publication(job.id))
            try:
                assert await asyncio.to_thread(store.upsert_started.wait, 2)
                task.cancel()
                await asyncio.sleep(0.05)
                store.upsert_release.set()
                await asyncio.wait_for(comp_started.wait(), 2)
                task.cancel()
                task.cancel()
                await asyncio.sleep(0.05)
                assert store.locked
                assert not task.done()
                comp_release.set()
                assert await asyncio.to_thread(store.delete_started.wait, 2)
                task.cancel()
                task.cancel()
                await asyncio.sleep(0.05)
                assert store.locked
                assert not task.done()
                assert not store.delete_finished.is_set()
                store.delete_release.set()
                try:
                    await asyncio.wait_for(task, 3)
                    raise AssertionError("original cancellation must propagate")
                except asyncio.CancelledError:
                    pass
                assert store.delete_finished.is_set()
                assert store.records == {}
                assert not store.locked
            finally:
                store.upsert_release.set()
                store.delete_release.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_heartbeat_uses_database_execution_time_when_update_is_delayed(tmp_path):
    db_path = str(tmp_path / "publication-heartbeat-delayed-db.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class DelayedHeartbeatProxy:
        def __init__(self, inner, delay: float) -> None:
            self._inner = inner
            self._delay = delay

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def execute(self, *args, **kwargs):
            await asyncio.sleep(self._delay)
            return await self._inner.execute(*args, **kwargs)

    class DelayedContext:
        def __init__(self, inner_cm, delay: float) -> None:
            self._inner_cm = inner_cm
            self._delay = delay
            self._inner = None

        async def __aenter__(self):
            self._inner = await self._inner_cm.__aenter__()
            return DelayedHeartbeatProxy(self._inner, self._delay)

        async def __aexit__(self, *args):
            return await self._inner_cm.__aexit__(*args)

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="heartbeat-delayed-execution",
            )
            job_id = job.id
            original_lease = datetime.now(UTC) + timedelta(seconds=0.15)
            job.state = "preparing"
            job.lease_owner = "delayed-owner"
            job.lease_until = original_lease
            await session.commit()

            original_lease_seconds = publication_module.LEASE_SECONDS
            original_interval = publication_module.LEASE_RENEW_INTERVAL_SECONDS
            publication_module.LEASE_SECONDS = 0.5
            publication_module.LEASE_RENEW_INTERVAL_SECONDS = 0.01
            real_maker = service._lease_session_maker()
            assert real_maker is not None
            lost = asyncio.Event()

            def delayed_maker():
                return DelayedContext(real_maker(), 0.35)

            try:
                task = asyncio.create_task(
                    service._lease_heartbeat(job_id, "delayed-owner", delayed_maker, lost)
                )
                await asyncio.wait_for(task, 1.2)
                assert lost.is_set()
                async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                    persisted = await check.get(PublicationJob, job_id)
                    assert persisted.state == "preparing"
                    assert persisted.lease_owner == "delayed-owner"
                    assert persisted.lease_until is not None
                    assert _as_utc(persisted.lease_until) <= original_lease
            finally:
                publication_module.LEASE_SECONDS = original_lease_seconds
                publication_module.LEASE_RENEW_INTERVAL_SECONDS = original_interval
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_business_failure_then_cancel_during_compensation_is_not_swallowed(tmp_path):
    db_path = str(tmp_path / "publication-business-failure-cancel.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class FailingAfterWriteStore(FakeVectorStore):
        locked = False

        def __init__(self) -> None:
            super().__init__()
            self.delete_started = threading.Event()
            self.delete_release = threading.Event()
            self.delete_finished = threading.Event()

        def write_guard(self):
            from contextlib import asynccontextmanager

            @asynccontextmanager
            async def guard():
                self.locked = True
                try:
                    yield
                finally:
                    self.locked = False

            return guard()

        def upsert(self, records):
            super().upsert(records)
            raise RuntimeError("business write failure after vectors were written")

        def delete_ids(self, ids):
            self.delete_started.set()
            assert self.delete_release.wait(3)
            assert self.locked
            super().delete_ids(ids)
            self.delete_finished.set()

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        store = FailingAfterWriteStore()
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), store)
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="business-failure-cancel-compensation",
            )
            job_id = job.id
            task = asyncio.create_task(service.run_publication(job_id))
            try:
                assert await asyncio.to_thread(store.delete_started.wait, 2)
                task.cancel()
                await asyncio.sleep(0.05)
                assert not task.done()
                store.delete_release.set()
                try:
                    await asyncio.wait_for(task, 3)
                    raise AssertionError("new cancellation during compensation must propagate")
                except asyncio.CancelledError:
                    pass
                assert store.delete_finished.is_set()
                assert store.records == {}
                assert not store.locked
                async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                    persisted = await check.get(PublicationJob, job_id)
                    assert persisted.state == "failed"
                    assert persisted.error == "Publication failed due to an internal error."
            finally:
                store.delete_release.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_heartbeat_deadline_is_generated_at_database_execution_time(tmp_path):
    db_path = str(tmp_path / "publication-heartbeat-delayed-deadline.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    class DelayedHeartbeatProxy:
        def __init__(self, inner, delay: float) -> None:
            self._inner = inner
            self._delay = delay

        def __getattr__(self, name: str):
            return getattr(self._inner, name)

        async def execute(self, *args, **kwargs):
            await asyncio.sleep(self._delay)
            return await self._inner.execute(*args, **kwargs)

    class DelayedContext:
        def __init__(self, inner_cm, delay: float) -> None:
            self._inner_cm = inner_cm
            self._delay = delay
            self._inner = None

        async def __aenter__(self):
            self._inner = await self._inner_cm.__aenter__()
            return DelayedHeartbeatProxy(self._inner, self._delay)

        async def __aexit__(self, *args):
            return await self._inner_cm.__aexit__(*args)

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            service = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="heartbeat-delayed-deadline",
            )
            job_id = job.id
            job.state = "preparing"
            job.lease_owner = "delayed-deadline-owner"
            job.lease_until = datetime.now(UTC) + timedelta(seconds=2.0)
            await session.commit()

            original_lease_seconds = publication_module.LEASE_SECONDS
            original_interval = publication_module.LEASE_RENEW_INTERVAL_SECONDS
            publication_module.LEASE_SECONDS = 0.5
            publication_module.LEASE_RENEW_INTERVAL_SECONDS = 0.01
            real_maker = service._lease_session_maker()
            assert real_maker is not None
            lost = asyncio.Event()

            def delayed_maker():
                return DelayedContext(real_maker(), 0.35)

            try:
                started_at = datetime.now(UTC)
                heartbeat_task = asyncio.create_task(
                    service._lease_heartbeat(job_id, "delayed-deadline-owner", delayed_maker, lost)
                )
                await asyncio.sleep(0.5)
                heartbeat_task.cancel()
                await asyncio.gather(heartbeat_task, return_exceptions=True)
                assert not lost.is_set()
                async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                    persisted = await check.get(PublicationJob, job_id)
                    assert persisted.state == "preparing"
                    assert persisted.lease_until is not None
                    # The UPDATE actually ran after ~0.35s delay; its deadline must be
                    # anchored to that execution time (+0.5), not an earlier SELECT time.
                    assert _as_utc(persisted.lease_until) >= started_at + timedelta(seconds=0.75)
            finally:
                publication_module.LEASE_SECONDS = original_lease_seconds
                publication_module.LEASE_RENEW_INTERVAL_SECONDS = original_interval
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_lease_deadline_updates_compile_to_database_execution_expressions(tmp_path):
    from sqlalchemy.dialects import postgresql, sqlite

    from app.services.knowledge.publication import _database_deadline_expression, _database_now_expression

    async def scenario() -> None:
        engine, session = await open_test_session(str(tmp_path / "publication-deadline-sql.db"))
        try:
            literals = {"literal_binds": True}
            sqlite_now = str(_database_now_expression(session).compile(dialect=sqlite.dialect(), compile_kwargs=literals))
            sqlite_deadline = str(
                _database_deadline_expression(session, 30).compile(dialect=sqlite.dialect(), compile_kwargs=literals)
            )
            assert "strftime" in sqlite_now
            assert "strftime" in sqlite_deadline
            assert "+30 seconds" in sqlite_deadline

            class PgBind:
                class dialect:
                    name = "postgresql"

            class PgSession:
                bind = PgBind

            pg_now = str(_database_now_expression(PgSession()).compile(dialect=postgresql.dialect()))
            pg_deadline = str(_database_deadline_expression(PgSession(), 30).compile(dialect=postgresql.dialect()))
            assert "clock_timestamp()" in pg_now
            assert "clock_timestamp()" in pg_deadline
            assert "INTERVAL '30 seconds'" in pg_deadline
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_cancel_during_failure_finalization_waits_for_failed_state_then_propagates(tmp_path, monkeypatch):
    db_path = str(tmp_path / "publication-cancel-finalization.db")
    selected = _seed_drafts(db_path)
    entry_id, revision_id = selected[0]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            service = KnowledgePublicationService(
                session,
                RaisingEmbedder(RuntimeError("preparation failed")),
                FakeVectorStore(),
            )
            job = await service.create_publication(
                [{"entry_id": entry_id, "revision_id": revision_id, "expected_version": 1}],
                idempotency_key="cancel-failure-finalization",
            )
            job_id = job.id
            finalize_started, finalize_release = asyncio.Event(), asyncio.Event()
            original_mark_failed = service._mark_failed

            async def gated_mark_failed(target_job_id: str, owner: str, error: Exception):
                finalize_started.set()
                await finalize_release.wait()
                return await original_mark_failed(target_job_id, owner, error)

            monkeypatch.setattr(service, "_mark_failed", gated_mark_failed)
            task = asyncio.create_task(service.run_publication(job_id))
            try:
                await asyncio.wait_for(finalize_started.wait(), 2)
                task.cancel()
                await asyncio.sleep(0.05)
                assert not task.done()
                finalize_release.set()
                try:
                    await asyncio.wait_for(task, 3)
                    raise AssertionError("cancellation during failure finalization must propagate")
                except asyncio.CancelledError:
                    pass
                async with async_sessionmaker(engine, expire_on_commit=False)() as check:
                    persisted = await check.get(PublicationJob, job_id)
                    assert persisted.state == "failed"
                    assert persisted.error == "Publication failed due to an internal error."
            finally:
                finalize_release.set()
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
