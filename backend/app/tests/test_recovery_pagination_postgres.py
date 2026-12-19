"""Opt-in pagination check against an isolated migrated PostgreSQL database."""
import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.knowledge_workspace import VectorPublicationIntent
from app.services.knowledge.jobs import recover_pending_vector_intents
from app.services.knowledge.publication import KnowledgePublicationService
from app.tests.test_knowledge_publication import FakeVectorStore


async def _scan_wrapped_until_target(factory, store, target):
    """Walk the real global scan, including unrelated pending targets."""
    async with factory() as session:
        pending_count = await session.scalar(select(func.count()).select_from(VectorPublicationIntent)
                                             .where(VectorPublicationIntent.state == 'pending'))
    cursor = ''
    for _ in range(pending_count):
        count, next_cursor = await recover_pending_vector_intents(
            store, session_factory=factory, batch_size=1, after_id=cursor)
        assert next_cursor and next_cursor > cursor
        if next_cursor == target:
            assert count == 1
            return
        assert count == 0  # Other targets must never be recovered by this store.
        cursor = next_cursor
    pytest.fail('wrapped global scan did not reach the test intent')


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('batch_size', [0, 101])
def test_recovery_pagination_normalizes_bounds_on_postgres(batch_size):
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')

    async def scenario():
        engine = create_async_engine(url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        prefix = 'pagination-isolated-'
        store = FakeVectorStore()
        try:
            async with factory() as session:
                # Restrict this test to its own known namespace even in a disposable DB.
                assert not (await session.scalars(
                    select(VectorPublicationIntent.id)
                    .where(VectorPublicationIntent.id.like(prefix + '%'))
                )).first()
                session.add_all([
                    VectorPublicationIntent(id=f'{prefix}{i:03}', job_id=f'{prefix}{i:03}',
                                            index_identity=store.publication_identity(),
                                            chunk_ids_json=f'["{prefix}{i:03}"]', state='pending')
                    for i in range(101)
                ])
                await session.commit()
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory,
                                                                  batch_size=batch_size, after_id=prefix)
            assert count == (1 if batch_size == 0 else 100)
            assert cursor == prefix + ('000' if batch_size == 0 else '099')
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory,
                                                                  batch_size=batch_size, after_id=cursor)
            assert count == 1
            assert cursor == (prefix + '001' if batch_size == 0 else '')
            async with factory() as session:
                assert (await session.get(VectorPublicationIntent, prefix + '100')).state == (
                    'pending' if batch_size == 0 else 'recovered')
        finally:
            async with factory() as session:
                await session.execute(delete(VectorPublicationIntent).where(VectorPublicationIntent.id.like(prefix + '%')))
                await session.commit()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_insert_commits_while_recovery_scan_is_in_progress(monkeypatch):
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')

    async def scenario():
        engine = create_async_engine(url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        prefix = f'zzpg-{uuid4().hex[:24]}-'
        store = FakeVectorStore()
        store.publication_identity = lambda: prefix
        entered, release = asyncio.Event(), asyncio.Event()
        original = KnowledgePublicationService.recover_vector_intent

        async def paused_recovery(service, intent_id):
            if intent_id == prefix + '20':
                entered.set()
                await release.wait()
            return await original(service, intent_id)

        monkeypatch.setattr(KnowledgePublicationService, 'recover_vector_intent', paused_recovery)

        def intent(suffix):
            identifier = prefix + suffix
            return VectorPublicationIntent(id=identifier, job_id=identifier,
                                           index_identity=store.publication_identity(),
                                           chunk_ids_json=f'["{identifier}"]', state='pending')

        task = None
        try:
            async with factory() as session:
                session.add_all([intent('20'), intent('40')])
                await session.commit()
            async with factory() as session:
                foreign_id = f'0-{uuid4().hex}'
                session.add(VectorPublicationIntent(id=foreign_id, job_id=foreign_id, index_identity='other-target',
                                                    chunk_ids_json='["foreign"]', state='pending'))
                await session.commit()
            task = asyncio.create_task(recover_pending_vector_intents(
                store, session_factory=factory, batch_size=1, after_id=prefix))
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert not task.done()
            async with factory() as session:
                session.add_all([intent('10'), intent('30')])
                await asyncio.wait_for(session.commit(), timeout=5)
            assert not task.done()
            release.set()
            assert await asyncio.wait_for(task, timeout=5) == (1, prefix + '20')
            cursor = prefix + '20'
            for suffix in ('30', '40'):
                count, cursor = await recover_pending_vector_intents(
                    store, session_factory=factory, batch_size=1, after_id=cursor)
                assert (count, cursor) == (1, prefix + suffix)
            assert await recover_pending_vector_intents(
                store, session_factory=factory, batch_size=1, after_id=cursor) == (0, '')
            await _scan_wrapped_until_target(factory, store, prefix + '10')
            async with factory() as session:
                states = (await session.scalars(select(VectorPublicationIntent.state)
                          .where(VectorPublicationIntent.id.like(prefix + '%')))).all()
                assert states == ['recovered'] * 4
                assert (await session.get(VectorPublicationIntent, foreign_id)).state == 'pending'
        finally:
            release.set()
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            async with factory() as session:
                await session.execute(delete(VectorPublicationIntent).where(VectorPublicationIntent.id.like(prefix + '%')))
                if 'foreign_id' in locals():
                    await session.execute(delete(VectorPublicationIntent).where(VectorPublicationIntent.id == foreign_id))
                await session.commit()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_recovery_scan_wraps_to_concurrently_inserted_lower_id():
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')

    async def scenario():
        engine = create_async_engine(url)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        prefix = f'zzpg-{uuid4().hex[:24]}-'
        store = FakeVectorStore()
        store.publication_identity = lambda: prefix

        def intent(suffix):
            identifier = prefix + suffix
            return VectorPublicationIntent(id=identifier, job_id=identifier,
                                           index_identity=store.publication_identity(),
                                           chunk_ids_json=f'["{identifier}"]', state='pending')

        try:
            async with factory() as session:
                session.add_all([intent('20'), intent('40')])
                await session.commit()
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory,
                                                                  batch_size=1, after_id=prefix)
            assert (count, cursor) == (1, prefix + '20')
            # Another transaction inserts on both sides of the current cursor.
            async with factory() as session:
                session.add_all([intent('10'), intent('30')])
                await session.commit()
            for suffix in ('30', '40'):
                count, cursor = await recover_pending_vector_intents(store, session_factory=factory,
                                                                      batch_size=1, after_id=cursor)
                assert (count, cursor) == (1, prefix + suffix)
            count, cursor = await recover_pending_vector_intents(store, session_factory=factory,
                                                                  batch_size=1, after_id=cursor)
            assert (count, cursor) == (0, '')
            await _scan_wrapped_until_target(factory, store, prefix + '10')
            async with factory() as session:
                states = (await session.execute(
                    select(VectorPublicationIntent.id, VectorPublicationIntent.state)
                    .where(VectorPublicationIntent.id.like(prefix + '%'))
                )).all()
                assert len(states) == 4
                assert all(state == 'recovered' for _, state in states)
        finally:
            async with factory() as session:
                await session.execute(delete(VectorPublicationIntent).where(VectorPublicationIntent.id.like(prefix + '%')))
                await session.commit()
            await engine.dispose()
    asyncio.run(scenario())
