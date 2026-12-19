"""Opt-in crash/lock test: disposable local PG and pytest-owned Chroma path only."""
import asyncio
import os
import signal
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

pytest.importorskip('chromadb')


@pytest.mark.parametrize('attempt', range(5))
def test_fresh_chroma_directory_concurrent_initialization(tmp_path, attempt):
    import time

    index = tmp_path / 'fresh'
    start = tmp_path / 'start'
    ready = [tmp_path / f'ready-{i}' for i in range(3)]
    script = r'''
import sys, time
from pathlib import Path
from app.services.rag.vector_store import ChromaVectorStore
Path(sys.argv[2]).write_text('ready')
while not Path(sys.argv[3]).exists(): time.sleep(.01)
store = ChromaVectorStore(Path(sys.argv[1]), sys.argv[4])
assert store.count() == 0
'''
    processes = [subprocess.Popen(
        [sys.executable, '-c', script, str(index), str(ready[i]), str(start), f'collection_{i}'],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) for i in range(len(ready))]
    try:
        deadline = time.monotonic() + 30
        while not all(path.exists() for path in ready) and all(p.poll() is None for p in processes) and time.monotonic() < deadline:
            time.sleep(.02)
        assert all(path.exists() for path in ready), 'initializers did not reach barrier'
        start.write_text('go')
        for process in processes:
            stdout, stderr = process.communicate(timeout=40)
            assert process.returncode == 0, (stdout, stderr)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)


@pytest.mark.parametrize('boundary', ['before_client', 'after_client'])
def test_killed_initializer_releases_directory_lock(tmp_path, boundary):
    import time

    index = tmp_path / 'interrupted'
    entered = tmp_path / 'entered'
    script = r'''
import sys, time
from pathlib import Path
import chromadb
from app.services.rag.vector_store import ChromaVectorStore
original = chromadb.PersistentClient
def blocked_client(**kwargs):
    if sys.argv[3] == 'after_client':
        original(**kwargs)
    Path(sys.argv[2]).write_text('entered')
    while True: time.sleep(.05)
chromadb.PersistentClient = blocked_client
ChromaVectorStore(Path(sys.argv[1]), 'killed_initializer')
'''
    process = subprocess.Popen([sys.executable, '-c', script, str(index), str(entered), boundary],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        while not entered.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.02)
        assert entered.exists(), 'initializer did not enter the guarded client constructor'
        process.kill()
        process.communicate(timeout=10)
        # A new process must acquire the released OS lock and open real Chroma.
        check = subprocess.run(
            [sys.executable, '-c',
             'from pathlib import Path; import sys; from app.services.rag.vector_store import ChromaVectorStore; '
             'assert ChromaVectorStore(Path(sys.argv[1]), "after_kill").count() == 0', str(index)],
            capture_output=True, text=True, timeout=30,
        )
        assert check.returncode == 0, (check.stdout, check.stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=10)


def test_kill_during_real_chroma_initialization_after_database_creation(tmp_path):
    import time

    index = tmp_path / 'partial-initialization'
    complete = tmp_path / 'constructor-returned'
    script = r'''
import sys, time
from pathlib import Path
from app.services.rag.vector_store import ChromaVectorStore
ChromaVectorStore(Path(sys.argv[1]), 'interrupted_init')
Path(sys.argv[2]).write_text('returned')
while True: time.sleep(.05)
'''
    process = subprocess.Popen([sys.executable, '-c', script, str(index), str(complete)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 30
        database = index / 'chroma.sqlite3'
        while not database.exists() and not complete.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.0005)
        assert database.exists(), 'real Chroma did not create its database'
        assert not complete.exists(), 'constructor finished before the observed kill boundary'
        process.kill()
        stdout, stderr = process.communicate(timeout=10)
        assert not complete.exists(), ('constructor returned before kill', stdout, stderr)
        check = subprocess.run(
            [sys.executable, '-c',
             'from pathlib import Path; import sys; from app.services.rag.vector_store import ChromaVectorStore; '
             'assert ChromaVectorStore(Path(sys.argv[1]), "after_interrupted_init").count() == 0', str(index)],
            capture_output=True, text=True, timeout=30,
        )
        assert check.returncode == 0, (check.stdout, check.stderr)
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate(timeout=10)


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_invalid_intent_preserves_real_chroma_and_pending(tmp_path):
    from app.core.exceptions import AppError
    from app.models.knowledge_workspace import VectorPublicationIntent
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.rag.vector_store import ChromaVectorStore, VectorStoreRecord

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    index = tmp_path / 'invalid-intent-chroma'
    vector_id, intent_id = uuid4().hex, str(uuid4())

    async def scenario():
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = ChromaVectorStore(index, 'guide_invalid_test')
        try:
            async with store.write_guard():
                store.upsert([VectorStoreRecord(vector_id, 'synthetic', {'kind': 'test'}, [1., 0.])])
            async with sessions() as seed:
                seed.add(VectorPublicationIntent(id=intent_id, job_id='synthetic',
                         index_identity=store.publication_identity(), chunk_ids_json='{', state='pending'))
                await seed.commit()
            async with sessions() as worker:
                with pytest.raises(AppError) as error:
                    await KnowledgePublicationService(worker, vector_store=store).recover_vector_intent(intent_id)
                assert error.value.error_code == 'vector_recovery_invalid'
                assert not worker.in_transaction()
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == 'pending'
            assert {item.id for item in store.query([1., 0.], 5)} == {vector_id}
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('after_commit', [False, True])
@pytest.mark.parametrize('retry_mode', ['sessions', 'processes'])
def test_recovery_commit_response_loss_and_competing_retries(tmp_path, after_commit, retry_mode):
    import json
    from app.models.knowledge import KnowledgeEntry
    from app.models.knowledge_chunk import KnowledgeChunk
    from app.models.knowledge_workspace import VectorPublicationIntent
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.rag.vector_store import ChromaVectorStore, VectorStoreRecord

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    index = tmp_path / 'commit-loss'
    committed, orphan, intent_id = uuid4().hex, uuid4().hex, str(uuid4())

    async def scenario():
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = ChromaVectorStore(index, 'guide_commit_loss')
        try:
            async with sessions() as seed:
                entry = KnowledgeEntry(title='synthetic', category='test', content='x', source='test')
                seed.add(entry)
                await seed.flush()
                seed.add(KnowledgeChunk(chunk_id=committed, source_entry_id=entry.id, chunk_index=0,
                                        title='synthetic', category='test', content='x', source='test'))
                seed.add(VectorPublicationIntent(id=intent_id, job_id='synthetic', index_identity=store.publication_identity(),
                                                 chunk_ids_json=json.dumps([committed, orphan]), state='pending'))
                await seed.commit()
            async with store.write_guard():
                store.upsert([VectorStoreRecord(item, 'synthetic', {'kind': 'test'}, [1., 0.])
                              for item in (committed, orphan)])
            async with sessions() as first:
                original_commit = first.commit
                async def uncertain_commit():
                    if after_commit:
                        await original_commit()
                    raise OSError('simulated lost response')
                first.commit = uncertain_commit
                with pytest.raises(OSError, match='simulated lost response'):
                    await KnowledgePublicationService(first, vector_store=store).recover_vector_intent(intent_id)
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == ('recovered' if after_commit else 'pending')
            async def retry():
                async with sessions() as session:
                    return await KnowledgePublicationService(session, vector_store=store).recover_vector_intent(intent_id)
            if retry_mode == 'sessions':
                results = await asyncio.gather(retry(), retry())
            else:
                start = tmp_path / 'retry-start'
                ready = [tmp_path / f'retry-ready-{i}' for i in range(2)]
                script = r'''
import asyncio, os, sys
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.services.knowledge.publication import KnowledgePublicationService
from app.services.rag.vector_store import ChromaVectorStore
async def main():
    engine = create_async_engine(os.environ['GUIDE_TEST_POSTGRES_URL'])
    try:
        store = ChromaVectorStore(Path(sys.argv[1]), 'guide_commit_loss')
        Path(sys.argv[3]).write_text('ready')
        while not Path(sys.argv[4]).exists(): await asyncio.sleep(.01)
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            result = await KnowledgePublicationService(session, vector_store=store).recover_vector_intent(sys.argv[2])
        print('recovered' if result else 'skipped')
    finally:
        await engine.dispose()
asyncio.run(main())
'''
                processes = []
                try:
                    for marker in ready:
                        processes.append(await asyncio.create_subprocess_exec(
                            sys.executable, '-c', script, str(index), intent_id, str(marker), str(start),
                            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE))
                    async def await_ready():
                        while not all(marker.exists() for marker in ready):
                            if any(process.returncode is not None for process in processes):
                                raise RuntimeError('retry subprocess exited before barrier')
                            await asyncio.sleep(.02)
                    await asyncio.wait_for(await_ready(), 30)
                    start.write_text('go')
                    outputs = await asyncio.wait_for(asyncio.gather(*(p.communicate() for p in processes)), 40)
                    assert all(p.returncode == 0 for p in processes), outputs
                    results = [stdout.strip() == b'recovered' for stdout, _ in outputs]
                    assert all(stdout.strip() in (b'recovered', b'skipped') for stdout, _ in outputs), outputs
                finally:
                    for process in processes:
                        if process.returncode is None:
                            process.kill()
                            await process.communicate()
            assert sorted(results) == ([False, False] if after_commit else [False, True])
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == 'recovered'
                assert await check.get(KnowledgeChunk, committed) is not None
            assert {item.id for item in store.query([1., 0.], 5)} == {committed}
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_partial_chroma_delete_failure_then_competing_retries(tmp_path):
    import json
    from sqlalchemy import select
    from app.models.knowledge import KnowledgeEntry
    from app.models.knowledge_chunk import KnowledgeChunk
    from app.models.knowledge_workspace import VectorPublicationIntent
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.rag.vector_store import ChromaVectorStore, VectorStoreRecord

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    index = tmp_path / 'partial-chroma'
    ids = ['committed-' + uuid4().hex, 'orphan1-' + uuid4().hex, 'orphan2-' + uuid4().hex]
    intent_id = str(uuid4())

    class PartialDeleteStore(ChromaVectorStore):
        def delete_ids(self, records):
            super().delete_ids(records[:1])
            raise RuntimeError('synthetic failure after actual Chroma deletion')

    async def scenario():
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = ChromaVectorStore(index, 'guide_partial_test')
        try:
            async with sessions() as seed:
                entry = KnowledgeEntry(title='synthetic', category='test', content='synthetic', source='test')
                seed.add(entry)
                await seed.flush()
                seed.add(KnowledgeChunk(chunk_id=ids[0], source_entry_id=entry.id, chunk_index=0, title='synthetic', category='test', content='synthetic', source='test'))
                seed.add(VectorPublicationIntent(id=intent_id, job_id='synthetic', index_identity=store.publication_identity(), chunk_ids_json=json.dumps(ids), state='pending'))
                await seed.commit()
            async with store.write_guard():
                store.upsert([VectorStoreRecord(item, 'synthetic', {'kind': 'test'}, [1., 0.]) for item in ids])
            async with sessions() as failed:
                with pytest.raises(RuntimeError, match='synthetic failure'):
                    await KnowledgePublicationService(failed, vector_store=PartialDeleteStore(index, 'guide_partial_test')).recover_vector_intent(intent_id)
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == 'pending'
            assert {item.id for item in store.query([1., 0.], 5)} == {ids[0], ids[2]}
            async def retry():
                async with sessions() as session:
                    return await KnowledgePublicationService(session, vector_store=store).recover_vector_intent(intent_id)
            assert sorted(await asyncio.gather(retry(), retry())) == [False, True]
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent_id)).state == 'recovered'
                assert await check.scalar(select(KnowledgeChunk.chunk_id).where(KnowledgeChunk.chunk_id == ids[0])) == ids[0]
            assert {item.id for item in store.query([1., 0.], 5)} == {ids[0]}
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_process_crash_and_concurrent_recovery_preserve_committed(tmp_path):
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    index = tmp_path / 'isolated-chroma'
    marker = tmp_path / 'written'
    intent_id = str(uuid4())
    committed_id, orphan_id = 'committed-'+uuid4().hex, 'orphan-'+uuid4().hex
    script = r'''
import asyncio, json, os, sys
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import VectorPublicationIntent
from app.services.rag.vector_store import ChromaVectorStore, VectorStoreRecord
async def run():
    engine = create_async_engine(os.environ['GUIDE_TEST_POSTGRES_URL'])
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    store = ChromaVectorStore(Path(sys.argv[1]), 'guide_crash_test')
    async with store.write_guard():
        async with sessions() as session:
            entry = KnowledgeEntry(title='synthetic', category='test', content='synthetic', source='test')
            session.add(entry)
            await session.flush()
            session.add(KnowledgeChunk(chunk_id=sys.argv[4], source_entry_id=entry.id, chunk_index=0, title='synthetic', category='test', content='synthetic', source='test'))
            session.add(VectorPublicationIntent(id=sys.argv[3], job_id='synthetic', index_identity=store.publication_identity(), chunk_ids_json=json.dumps([sys.argv[4], sys.argv[5]]), state='pending'))
            await session.commit()
        store.upsert([VectorStoreRecord(sys.argv[4], 'committed', {'kind':'test'}, [1., 0.]), VectorStoreRecord(sys.argv[5], 'orphan', {'kind':'test'}, [0., 1.])])
        Path(sys.argv[2]).write_text('ready')
        await asyncio.Event().wait()
asyncio.run(run())
'''
    env = dict(os.environ, ANONYMIZED_TELEMETRY='False', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    process = subprocess.Popen([sys.executable, '-c', script, str(index), str(marker), intent_id, committed_id, orphan_id], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        # Synchronize on the explicit marker, with a finite timeout only.
        import time
        deadline = time.monotonic() + 30
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        assert marker.exists(), process.stderr.read().decode() if process.poll() is not None else 'child did not reach crash point'
        os.kill(process.pid, signal.SIGKILL)
        process.wait(timeout=10)
        assert process.returncode == -signal.SIGKILL
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)

    async def recover():
        from app.models.knowledge_workspace import VectorPublicationIntent
        from app.services.knowledge.jobs import recover_pending_vector_intents
        from app.services.rag.vector_store import ChromaVectorStore
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            store = ChromaVectorStore(index, 'guide_crash_test')
            outcomes = await asyncio.gather(
                recover_pending_vector_intents(store, session_factory=sessions),
                recover_pending_vector_intents(store, session_factory=sessions),
            )
            assert sum(count for count, _ in outcomes) == 1
            async with sessions() as session:
                assert (await session.get(VectorPublicationIntent, intent_id)).state == 'recovered'
            assert [item.id for item in store.query([1., 0.], 5)] == [committed_id]
        finally:
            await engine.dispose()
    asyncio.run(recover())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('after_commit', [False, True])
def test_real_chroma_recovery_uncertain_commit_response(tmp_path, after_commit):
    import json
    from app.models.knowledge import KnowledgeEntry
    from app.models.knowledge_chunk import KnowledgeChunk
    from app.models.knowledge_workspace import VectorPublicationIntent
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.rag.vector_store import ChromaVectorStore, VectorStoreRecord

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')

    async def scenario():
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = ChromaVectorStore(tmp_path / 'commit-loss', 'commit_loss_test')
        committed, orphan, intent = (str(uuid4()) for _ in range(3))
        try:
            async with sessions() as seed:
                entry = KnowledgeEntry(title='synthetic', category='test', content='synthetic', source='test')
                seed.add(entry)
                await seed.flush()
                seed.add(KnowledgeChunk(chunk_id=committed, source_entry_id=entry.id, chunk_index=0,
                                        title='synthetic', category='test', content='synthetic', source='test'))
                seed.add(VectorPublicationIntent(id=intent, job_id='synthetic',
                                                index_identity=store.publication_identity(),
                                                chunk_ids_json=json.dumps([committed, orphan]), state='pending'))
                await seed.commit()
            store.upsert([VectorStoreRecord(committed, 'committed', {'kind': 'test'}, [1., 0.]),
                          VectorStoreRecord(orphan, 'orphan', {'kind': 'test'}, [0., 1.])])
            async with sessions() as worker:
                commit = worker.commit
                async def uncertain_commit():
                    if after_commit:
                        await commit()
                    raise OSError('simulated lost commit response')
                worker.commit = uncertain_commit
                with pytest.raises(OSError, match='lost commit response'):
                    await KnowledgePublicationService(worker, vector_store=store).recover_vector_intent(intent)
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent)).state == ('recovered' if after_commit else 'pending')
            async with sessions() as retry:
                assert await KnowledgePublicationService(retry, vector_store=store).recover_vector_intent(intent) is not after_commit
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent)).state == 'recovered'
            assert [item.id for item in store.query([1., 0.], 5)] == [committed]
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_cancelled_real_recovery_holds_cross_process_writer_lock(tmp_path):
    import json
    import threading
    from app.models.knowledge_workspace import VectorPublicationIntent
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.rag.vector_store import ChromaVectorStore, VectorStoreRecord

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')

    async def scenario():
        engine = create_async_engine(url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        store = ChromaVectorStore(tmp_path / 'cancel-index', 'cancel_recovery_test')
        intent, orphan = str(uuid4()), str(uuid4())
        entered, release = threading.Event(), threading.Event()
        delete = store.delete_ids
        def blocked_delete(ids):
            entered.set()
            if not release.wait(10):
                raise RuntimeError('test deletion timed out')
            delete(ids)
        store.delete_ids = blocked_delete
        task = child = None
        try:
            async with sessions() as seed:
                seed.add(VectorPublicationIntent(id=intent, job_id='synthetic',
                                                index_identity=store.publication_identity(),
                                                chunk_ids_json=json.dumps([orphan]), state='pending'))
                await seed.commit()
            store.upsert([VectorStoreRecord(orphan, 'orphan', {'kind': 'test'}, [1., 0.])])
            async def recover():
                async with sessions() as session:
                    return await KnowledgePublicationService(session, vector_store=store).recover_vector_intent(intent)
            task = asyncio.create_task(recover())
            assert await asyncio.to_thread(entered.wait, 5)
            task.cancel()
            script = '''
import asyncio, sys
from pathlib import Path
from app.services.rag.index_write_lock import index_write_lock
async def run():
 try:
  async with index_write_lock(Path(sys.argv[1]), timeout=0.2):
   print('acquired')
 except TimeoutError:
  print('blocked')
asyncio.run(run())
'''
            child = await asyncio.create_subprocess_exec(sys.executable, '-c', script,
                str(store.persist_dir / 'cancel_recovery_test.writer.lock'),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, stderr = await asyncio.wait_for(child.communicate(), 5)
            assert child.returncode == 0, stderr
            assert stdout.strip() == b'blocked'
            assert not task.done()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 5)
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent)).state == 'pending'
            assert await recover()
            async with sessions() as check:
                assert (await check.get(VectorPublicationIntent, intent)).state == 'recovered'
            assert store.count() == 0
        finally:
            release.set()
            if child is not None and child.returncode is None:
                child.kill()
                await child.communicate()
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('crash_point', ['after_upsert', 'after_commit'])
def test_real_publication_killed_after_upsert_cross_process_recovery(tmp_path, crash_point):
    import json
    import time

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    index = tmp_path / 'pipeline-index'
    marker = tmp_path / 'upserted'
    job_id = str(uuid4())
    publisher = r'''
import asyncio, os, sys, time
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.models.knowledge_workspace import KnowledgeState
from app.schemas.knowledge import KnowledgeCreate
from app.services.knowledge.workspace import KnowledgeWorkspaceService
from app.services.knowledge.publication import KnowledgePublicationService
from app.services.rag.vector_store import ChromaVectorStore

class Embedder:
    def embed_texts(self, texts): return [[1., 0.] for _ in texts]
class Store(ChromaVectorStore):
    def upsert(self, records):
        result = super().upsert(records)
        if sys.argv[4] == 'after_upsert':
            Path(sys.argv[2]).write_text('written')
            while True: time.sleep(1)
        return result
class Publisher(KnowledgePublicationService):
    async def _commit_publication(self, *args, **kwargs):
        await super()._commit_publication(*args, **kwargs)
        if sys.argv[4] == 'after_commit':
            Path(sys.argv[2]).write_text('committed')
            await asyncio.Event().wait()
async def main():
    engine = create_async_engine(os.environ['GUIDE_TEST_POSTGRES_URL'])
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        if await session.get(KnowledgeState, 1) is None:
            session.add(KnowledgeState(id=1, epoch=1))
            await session.commit()
        entry, revision = await KnowledgeWorkspaceService(session).save_draft(None, KnowledgeCreate(title='synthetic', category='test', content='synthetic crash content', source='synthetic'))
        service = Publisher(session, Embedder(), Store(Path(sys.argv[1]), 'guide_pipeline_crash'))
        job = await service.create_publication([{'entry_id': entry.id, 'revision_id': revision.id, 'expected_version': entry.lock_version}], idempotency_key=sys.argv[3])
        await service.run_publication(job.id)
    await engine.dispose()
asyncio.run(main())
'''
    env = dict(os.environ, ANONYMIZED_TELEMETRY='False', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    process = subprocess.Popen([sys.executable, '-c', publisher, str(index), str(marker), job_id, crash_point], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 30
        while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
            time.sleep(.05)
        assert marker.exists(), process.stderr.read().decode() if process.poll() is not None else 'publisher did not reach crash point'
        os.kill(process.pid, signal.SIGKILL)
        assert process.wait(timeout=10) == -signal.SIGKILL
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)

    recovery = r'''
import asyncio, json, os, sys
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.services.knowledge.jobs import recover_pending_vector_intents
from app.services.rag.vector_store import ChromaVectorStore
async def main():
    engine = create_async_engine(os.environ['GUIDE_TEST_POSTGRES_URL'])
    store = ChromaVectorStore(Path(sys.argv[1]), 'guide_pipeline_crash')
    result = await recover_pending_vector_intents(store, session_factory=async_sessionmaker(engine, expire_on_commit=False))
    print(json.dumps(result), flush=True)
    await engine.dispose()
asyncio.run(main())
'''
    processes = [subprocess.Popen([sys.executable, '-c', recovery, str(index)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    try:
        outcomes = []
        for child in processes:
            stdout, stderr = child.communicate(timeout=40)
            assert child.returncode == 0, stderr
            outcomes.append(json.loads(stdout.strip().splitlines()[-1]))
        assert sum(result[0] for result in outcomes) == 1
    finally:
        for child in processes:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)

    async def verify():
        from sqlalchemy import select
        from app.models.knowledge_workspace import PublicationJob, VectorPublicationIntent
        from app.models.knowledge_chunk import KnowledgeChunk
        from app.services.rag.vector_store import ChromaVectorStore
        engine = create_async_engine(url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                job = await session.scalar(select(PublicationJob).where(PublicationJob.idempotency_key == job_id))
                intent = await session.scalar(select(VectorPublicationIntent).where(VectorPublicationIntent.job_id == job.id))
                ids = json.loads(intent.chunk_ids_json)
                assert intent.state == 'recovered' and ids
                committed = (await session.scalars(select(KnowledgeChunk.chunk_id).where(KnowledgeChunk.chunk_id.in_(ids)))).all()
                assert set(committed) == (set(ids) if crash_point == 'after_commit' else set())
            store = ChromaVectorStore(index, 'guide_pipeline_crash')
            assert store.count() == (len(ids) if crash_point == 'after_commit' else 0)
            if crash_point == 'after_commit':
                assert {item.id for item in store.query([1., 0.], len(ids))} == set(ids)
        finally:
            await engine.dispose()
    asyncio.run(verify())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_two_publication_processes_compete_for_same_revision(tmp_path):
    import json
    import time

    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    keys = [uuid4().hex, uuid4().hex]
    index = tmp_path / 'competing-publishers'

    async def seed():
        from app.models.knowledge_workspace import KnowledgeState
        from app.schemas.knowledge import KnowledgeCreate
        from app.services.knowledge.workspace import KnowledgeWorkspaceService
        from app.services.knowledge.publication import KnowledgePublicationService
        engine = create_async_engine(url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                if await session.get(KnowledgeState, 1) is None:
                    session.add(KnowledgeState(id=1, epoch=1))
                    await session.commit()
                entry, revision = await KnowledgeWorkspaceService(session).save_draft(None, KnowledgeCreate(title='synthetic-race', category='test', content='simultaneous publication', source='synthetic'))
                service = KnowledgePublicationService(session)
                ids = []
                for key in keys:
                    job = await service.create_publication([{'entry_id': entry.id, 'revision_id': revision.id, 'expected_version': entry.lock_version}], idempotency_key=key)
                    ids.append(job.id)
                return entry.id, revision.id, ids
        finally:
            await engine.dispose()
    entry_id, revision_id, jobs = asyncio.run(seed())
    script = r'''
import asyncio, os, sys
from pathlib import Path
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from app.services.knowledge.publication import KnowledgePublicationService
from app.services.rag.vector_store import ChromaVectorStore
class Embedder:
    def embed_texts(self, texts): return [[1., 0.] for _ in texts]
async def main():
    engine = create_async_engine(os.environ['GUIDE_TEST_POSTGRES_URL'])
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        store = ChromaVectorStore(Path(sys.argv[1]), 'guide_publication_race')
        Path(sys.argv[3]).write_text('ready')
        while not Path(sys.argv[4]).exists(): await asyncio.sleep(.01)
        await KnowledgePublicationService(session, Embedder(), store).run_publication(sys.argv[2])
    await engine.dispose()
asyncio.run(main())
'''
    env = dict(os.environ, ANONYMIZED_TELEMETRY='False', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    start = tmp_path / 'start'
    ready = [tmp_path / f'ready-{i}' for i in range(2)]
    processes = [subprocess.Popen([sys.executable, '-c', script, str(index), jobs[i], str(ready[i]), str(start)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(2)]
    try:
        deadline = time.monotonic() + 30
        while not all(path.exists() for path in ready) and all(p.poll() is None for p in processes) and time.monotonic() < deadline:
            time.sleep(.05)
        if not all(path.exists() for path in ready):
            diagnostics = []
            for process in processes:
                if process.poll() is not None:
                    diagnostics.append((process.returncode, *process.communicate()))
                else:
                    diagnostics.append(('running',))
            pytest.fail(f'publishers did not reach start barrier: {diagnostics}')
        start.write_text('go')
        for process in processes:
            stdout, stderr = process.communicate(timeout=40)
            assert process.returncode == 0, (stdout, stderr)
    finally:
        for process in processes:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)

    async def verify():
        from sqlalchemy import select
        from app.models.knowledge import KnowledgeEntry
        from app.models.knowledge_chunk import KnowledgeChunk
        from app.models.knowledge_workspace import PublicationJob, VectorPublicationIntent
        from app.services.rag.vector_store import ChromaVectorStore
        engine = create_async_engine(url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                states = list((await session.scalars(select(PublicationJob.state).where(PublicationJob.id.in_(jobs)))).all())
                assert sorted(states) == ['failed', 'succeeded']
                assert (await session.get(KnowledgeEntry, entry_id)).published_revision_id == revision_id
                ids = list((await session.scalars(select(KnowledgeChunk.chunk_id).where(KnowledgeChunk.source_entry_id == entry_id))).all())
                assert ids
                intents = list((await session.scalars(select(VectorPublicationIntent).where(VectorPublicationIntent.job_id.in_(jobs)))).all())
                assert len(intents) == 1 and intents[0].state == 'committed'
            store = ChromaVectorStore(index, 'guide_publication_race')
            assert store.count() == len(ids)
            assert {result.id for result in store.query([1., 0.], len(ids))} == set(ids)
        finally:
            await engine.dispose()
    asyncio.run(verify())
