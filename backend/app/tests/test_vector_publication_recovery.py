import asyncio
import json
import threading
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import VectorPublicationIntent
from app.services.knowledge.publication import KnowledgePublicationService
from app.tests.async_db import open_test_session
from app.tests.test_knowledge_publication import FakeVectorStore


def test_cancelled_recovery_keeps_guard_until_delete_finishes_and_retries(tmp_path):
    from contextlib import asynccontextmanager
    from sqlalchemy.ext.asyncio import async_sessionmaker

    class BlockingStore(FakeVectorStore):
        def __init__(self):
            super().__init__()
            self.entered = threading.Event()
            self.release = threading.Event()
            self.lock = asyncio.Lock()

        @asynccontextmanager
        async def write_guard(self):
            async with self.lock:
                yield

        def delete_ids(self, ids):
            self.entered.set()
            if not self.release.wait(5):
                raise RuntimeError('test deletion timed out')
            super().delete_ids(ids)

    async def scenario():
        engine, seed = await open_test_session(str(tmp_path / 'cancel-recovery.db'))
        factory = async_sessionmaker(engine, expire_on_commit=False)
        store = BlockingStore()
        task = waiter = None
        try:
            seed.add(VectorPublicationIntent(id='intent', job_id='job', index_identity=store.publication_identity(),
                                             chunk_ids_json='["orphan"]', state='pending'))
            await seed.commit()
            store.records['orphan'] = object()

            async def recover():
                async with factory() as session:
                    return await KnowledgePublicationService(session, vector_store=store).recover_vector_intent('intent')

            task = asyncio.create_task(recover())
            assert await asyncio.to_thread(store.entered.wait, 5)
            task.cancel()
            async def acquire_guard():
                async with store.write_guard():
                    return True
            waiter = asyncio.create_task(acquire_guard())
            await asyncio.sleep(0)
            assert not task.done() and not waiter.done() and store.lock.locked()
            store.release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 5)
            assert await asyncio.wait_for(waiter, 5)
            async with factory() as check:
                assert (await check.get(VectorPublicationIntent, 'intent')).state == 'pending'
            assert 'orphan' not in store.records
            assert await recover()
            async with factory() as check:
                assert (await check.get(VectorPublicationIntent, 'intent')).state == 'recovered'
        finally:
            store.release.set()
            for pending in (task, waiter):
                if pending is not None and not pending.done():
                    pending.cancel()
                    await asyncio.gather(pending, return_exceptions=True)
            await seed.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_pending_intent_recovers_after_restart_and_preserves_committed(tmp_path):
    async def scenario():
        path = str(tmp_path / 'recovery.db')
        engine, session = await open_test_session(path)
        store = FakeVectorStore()
        intent_id = str(uuid4())
        try:
            entry = KnowledgeEntry(title='x', category='x', content='x', source='x')
            session.add(entry)
            await session.flush()
            session.add(KnowledgeChunk(chunk_id='committed', source_entry_id=entry.id, chunk_index=0, title='x', category='x', content='x', source='x'))
            session.add(VectorPublicationIntent(id=intent_id, job_id='synthetic', index_identity=store.publication_identity(), chunk_ids_json=json.dumps(['committed', 'orphan']), state='pending'))
            await session.commit()
            store.records.update({'committed': object(), 'orphan': object()})
            await session.close()  # Simulated process restart after vector upsert.
            from sqlalchemy.ext.asyncio import async_sessionmaker
            async with async_sessionmaker(engine, expire_on_commit=False)() as recovered:
                service = KnowledgePublicationService(recovered, vector_store=store)
                assert await service.recover_vector_intent(intent_id)
                assert set(store.records) == {'committed'}
                assert (await recovered.get(VectorPublicationIntent, intent_id)).state == 'recovered'
                assert not await service.recover_vector_intent(intent_id)
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_failed_delete_retains_intent_and_target_mismatch_never_deletes(tmp_path):
    class FailingStore(FakeVectorStore):
        fail = True
        identity = 'one'
        def publication_identity(self):
            return self.identity
        def delete_ids(self, ids):
            if self.fail:
                raise RuntimeError('synthetic delete failure')
            super().delete_ids(ids)

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'retry.db'))
        store = FailingStore()
        intent_id = str(uuid4())
        try:
            session.add(VectorPublicationIntent(id=intent_id, job_id='job', index_identity='one', chunk_ids_json='["orphan"]', state='pending'))
            await session.commit()
            store.records['orphan'] = object()
            service = KnowledgePublicationService(session, vector_store=store)
            with pytest.raises(RuntimeError):
                await service.recover_vector_intent(intent_id)
            await session.rollback()
            assert (await session.get(VectorPublicationIntent, intent_id)).state == 'pending'
            store.identity = 'two'
            with pytest.raises(AppError) as exc:
                await service.recover_vector_intent(intent_id)
            assert exc.value.error_code == 'vector_recovery_target_changed'
            assert 'orphan' in store.records
            store.identity, store.fail = 'one', False
            assert await service.recover_vector_intent(intent_id)
            assert not store.records
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize('bad_json', ['{', 'null', '[]', '["orphan", "orphan"]', '["orphan", 1]', '[""]'])
def test_invalid_intent_never_deletes_and_remains_pending(tmp_path, bad_json):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'invalid.db'))
        store = FakeVectorStore()
        try:
            session.add(VectorPublicationIntent(id='bad', job_id='job', index_identity=store.publication_identity(), chunk_ids_json=bad_json, state='pending'))
            await session.commit()
            store.records['orphan'] = object()
            service = KnowledgePublicationService(session, vector_store=store)
            with pytest.raises(AppError) as exc:
                await service.recover_vector_intent('bad')
            assert exc.value.error_code == 'vector_recovery_invalid'
            assert not session.in_transaction()
            assert set(store.records) == {'orphan'}
            assert (await session.get(VectorPublicationIntent, 'bad')).state == 'pending'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_partial_delete_retries_without_removing_committed_vector(tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    class PartialStore(FakeVectorStore):
        fail = True
        calls = []

        def delete_ids(self, ids):
            self.calls.append(list(ids))
            if self.fail:
                super().delete_ids(ids[:1])
                raise RuntimeError('synthetic partial deletion')
            super().delete_ids(ids)

    async def scenario():
        engine, seed = await open_test_session(str(tmp_path / 'partial-delete.db'))
        store = PartialStore()
        intent_id = str(uuid4())
        try:
            entry = KnowledgeEntry(title='x', category='x', content='x', source='x')
            seed.add(entry)
            await seed.flush()
            seed.add(KnowledgeChunk(chunk_id='committed', source_entry_id=entry.id, chunk_index=0, title='x', category='x', content='x', source='x'))
            seed.add(VectorPublicationIntent(id=intent_id, job_id='synthetic', index_identity=store.publication_identity(),
                                             chunk_ids_json=json.dumps(['committed', 'orphan1', 'orphan2']), state='pending'))
            await seed.commit()
            store.records.update({key: object() for key in ('committed', 'orphan1', 'orphan2')})
            factory = async_sessionmaker(engine, expire_on_commit=False)
            async with factory() as first:
                with pytest.raises(RuntimeError, match='partial deletion'):
                    await KnowledgePublicationService(first, vector_store=store).recover_vector_intent(intent_id)
            async with factory() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == 'pending'
            assert set(store.records) == {'committed', 'orphan2'}
            store.fail = False
            async with factory() as retry:
                assert await KnowledgePublicationService(retry, vector_store=store).recover_vector_intent(intent_id)
            async with factory() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == 'recovered'
            assert set(store.records) == {'committed'}
            assert store.calls == [['orphan1', 'orphan2'], ['orphan1', 'orphan2']]
        finally:
            await seed.close()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize('after_commit', [False, True])
def test_recovery_commit_response_loss_is_idempotent(tmp_path, after_commit):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    async def scenario():
        engine, seed = await open_test_session(str(tmp_path / 'commit-loss.db'))
        store = FakeVectorStore()
        try:
            entry = KnowledgeEntry(title='x', category='x', content='x', source='x')
            seed.add(entry)
            await seed.flush()
            seed.add(KnowledgeChunk(chunk_id='committed', source_entry_id=entry.id, chunk_index=0,
                                    title='x', category='x', content='x', source='x'))
            seed.add(VectorPublicationIntent(id='intent', job_id='job', index_identity=store.publication_identity(),
                                             chunk_ids_json=json.dumps(['committed', 'orphan']), state='pending'))
            await seed.commit()
            store.records.update({'committed': object(), 'orphan': object()})
            factory = async_sessionmaker(engine, expire_on_commit=False)
            async with factory() as worker:
                original_commit = worker.commit
                async def uncertain_commit():
                    if after_commit:
                        await original_commit()
                    raise OSError('simulated lost commit response')
                worker.commit = uncertain_commit
                with pytest.raises(OSError, match='lost commit response'):
                    await KnowledgePublicationService(worker, vector_store=store).recover_vector_intent('intent')
            async with factory() as retry:
                result = await KnowledgePublicationService(retry, vector_store=store).recover_vector_intent('intent')
                assert result is (not after_commit)
            async with factory() as check:
                assert (await check.get(VectorPublicationIntent, 'intent')).state == 'recovered'
            assert set(store.records) == {'committed'}
        finally:
            await seed.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_publication_records_intent_before_upsert(tmp_path):
    from app.schemas.knowledge import KnowledgeCreate
    from app.services.knowledge.workspace import KnowledgeWorkspaceService
    from app.tests.test_knowledge_publication import FakeEmbedder
    from app.models.knowledge_workspace import KnowledgeState
    from sqlalchemy.ext.asyncio import async_sessionmaker

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'ordering.db'))
        saw_pending = []
        loop = asyncio.get_running_loop()
        class ObservingStore(FakeVectorStore):
            def upsert(self, records):
                async def check():
                    async with async_sessionmaker(engine, expire_on_commit=False)() as other:
                        return (await other.scalars(select(VectorPublicationIntent.state))).all()
                saw_pending.extend(asyncio.run_coroutine_threadsafe(check(), loop).result(timeout=3))
                return super().upsert(records)
        try:
            session.add(KnowledgeState(id=1, epoch=1))
            await session.commit()
            entry, revision = await KnowledgeWorkspaceService(session).save_draft(None, KnowledgeCreate(title='x', category='x', content='内容', source='x'))
            service = KnowledgePublicationService(session, FakeEmbedder(), ObservingStore())
            job = await service.create_publication([{'entry_id': entry.id, 'revision_id': revision.id, 'expected_version': entry.lock_version}], idempotency_key='ordering')
            await service.run_publication(job.id)
            assert saw_pending == ['pending']
            assert (await session.scalar(select(VectorPublicationIntent.state))) == 'committed'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_automatic_scan_retries_and_does_not_starve_later_intents(tmp_path):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.services.knowledge.jobs import recover_pending_vector_intents

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'scan.db'))
        store = FakeVectorStore()
        try:
            session.add_all([
                VectorPublicationIntent(id='a', job_id='one', index_identity='other-index', chunk_ids_json='["a"]', state='pending'),
                VectorPublicationIntent(id='b', job_id='two', index_identity=store.publication_identity(), chunk_ids_json='["b"]', state='pending'),
            ])
            await session.commit()
            store.records.update({'a': object(), 'b': object()})
            factory = async_sessionmaker(engine, expire_on_commit=False)
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory, batch_size=1)
            assert (count, cursor) == (0, 'a')
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory, batch_size=1, after_id=cursor)
            assert (count, cursor) == (1, 'b')
            assert set(store.records) == {'a'}
            async with factory() as check:
                assert (await check.get(VectorPublicationIntent, 'a')).state == 'pending'
                assert (await check.get(VectorPublicationIntent, 'b')).state == 'recovered'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize('batch_size', [0, 101])
def test_scan_cursor_uses_effective_batch_size(tmp_path, batch_size):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.services.knowledge.jobs import recover_pending_vector_intents

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'cursor.db'))
        store = FakeVectorStore()
        try:
            session.add_all([
                VectorPublicationIntent(id=f'{i:03}', job_id=f'job-{i}', index_identity='other-index',
                                        chunk_ids_json='["orphan"]', state='pending')
                for i in range(101)
            ])
            await session.commit()
            factory = async_sessionmaker(engine, expire_on_commit=False)
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory, batch_size=batch_size)
            assert count == 0
            assert cursor == ('000' if batch_size == 0 else '099')
            count, next_cursor = await recover_pending_vector_intents(store, session_factory=factory,
                                                                      batch_size=batch_size, after_id=cursor)
            assert count == 0
            assert next_cursor == ('001' if batch_size == 0 else '')
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())
