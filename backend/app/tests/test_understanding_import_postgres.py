"""Opt-in concurrency checks against a migrated disposable local PostgreSQL."""
import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, ImportJob, KnowledgeRevision, RevisionEvidence, SourceDocument, SourceDocumentVersion
from app.services.knowledge.imports import KnowledgeImportService
from app.services.knowledge.understanding_preview import PreviewRequest, preview_understanding


def _safe_url():
    url = make_url(os.environ['GUIDE_TEST_POSTGRES_URL'])
    assert url.drivername == 'postgresql+asyncpg'
    assert (url.database or '').startswith('guide_test_')
    assert not url.host and url.query.get('host', '').startswith('/private/tmp/')
    return url


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('isolation', ['READ COMMITTED', 'REPEATABLE READ'])
def test_preview_detects_committed_evidence_change_in_new_transaction(isolation):
    async def scenario():
        engine = create_async_engine(_safe_url(), isolation_level=isolation)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        suffix = uuid4().hex
        doc, version, revision, block, evidence = [str(uuid4()) for _ in range(5)]
        digest = hashlib.sha256('来源原文'.encode()).hexdigest()
        try:
            async with sessions() as seed:
                seed.add(SourceDocument(id=doc, name='synthetic-'+suffix))
                seed.add(SourceDocumentVersion(id=version, document_id=doc, sha256=digest, storage_path='synthetic', original_filename='x', mime_type='text/plain'))
                entry = KnowledgeEntry(title='x', category='x', content='来源原文', source='x')
                seed.add(entry)
                await seed.flush()
                entry_id = entry.id
                seed.add_all([
                    KnowledgeRevision(id=revision, knowledge_entry_id=entry_id, title='x', category='x', content='来源原文', source='x', source_document_version_id=version, section_path='one', content_hash=digest),
                    DocumentBlock(id=block, document_version_id=version, block_index=1, content='来源原文', content_hash=digest),
                    RevisionEvidence(id=evidence, revision_id=revision, document_block_id=block, quote='原文'),
                ])
                await seed.flush()
                entry.draft_revision_id = revision
                await seed.commit()
                expected = entry.lock_version
            async def mutate(_request):
                async with sessions() as writer:
                    await writer.execute(update(DocumentBlock).where(DocumentBlock.id == block).values(locator_json='{"changed":true}'))
                    await writer.commit()
                return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({'content': '候选', 'quote': '原文'}, ensure_ascii=False)}}]})
            settings = Settings(knowledge_understanding_enabled=True, llm_provider='openai', llm_api_key='synthetic', llm_base_url='https://example.invalid/v1', llm_model='synthetic')
            async with sessions() as reader, httpx.AsyncClient(transport=httpx.MockTransport(mutate)) as client:
                with pytest.raises(AppError) as exc:
                    await preview_understanding(reader, settings, entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision), client=client)
                assert exc.value.error_code == 'understanding_source_changed'
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_stale_import_failure_waits_for_reclaim_and_cannot_overwrite():
    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        job_id = str(uuid4())
        try:
            async with sessions() as seed:
                seed.add(ImportJob(id=job_id, idempotency_key=uuid4().hex, state='processing', stage='parsing', lease_owner='old', lease_until=datetime.now(UTC)+timedelta(minutes=1)))
                await seed.commit()
            async with sessions() as writer, sessions() as stale:
                await writer.execute(update(ImportJob).where(ImportJob.id == job_id).values(lease_owner='new'))
                task = asyncio.create_task(KnowledgeImportService(stale, Settings())._mark_failed(job_id, 'old', RuntimeError('synthetic')))
                try:
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(task), timeout=.1)
                    await writer.commit()
                    await asyncio.wait_for(task, timeout=3)
                finally:
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
                async with sessions() as check:
                    job = await check.scalar(select(ImportJob).where(ImportJob.id == job_id))
                    assert (job.state, job.lease_owner, job.error) == ('processing', 'new', None)
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_concurrent_backfills_create_one_evidence_link(tmp_path, monkeypatch):
    import threading
    from sqlalchemy import delete
    from app.services.knowledge import evidence_backfill
    from app.tests.test_knowledge_imports import _upload

    barrier = threading.Barrier(2, timeout=10)
    factory = evidence_backfill.parser_for_path

    def synchronized_parser(path, **kwargs):
        parser = factory(path, **kwargs)

        class Parser:
            def parse(self, source):
                sections = parser.parse(source)
                barrier.wait()
                return sections
        return Parser()

    monkeypatch.setattr(evidence_backfill, 'parser_for_path', synchronized_parser)

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            async with sessions() as session:
                payload = json.dumps([{'title': '并发测试', 'content': '合成来源', 'section_path': '一'}], ensure_ascii=False).encode()
                service = KnowledgeImportService(session, settings)
                batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key=uuid4().hex)
                await service.run_import(batch.jobs[0].id)
                job = await session.get(ImportJob, batch.jobs[0].id)
                assert job.state == 'succeeded'
                revision = await session.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == job.document_version_id))
                revision_id, version_id = revision.id, job.document_version_id
                await session.execute(delete(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))
                await session.execute(delete(DocumentBlock).where(DocumentBlock.document_version_id == version_id))
                await session.commit()

            async def backfill():
                async with sessions() as session:
                    return await evidence_backfill.backfill_revision_evidence(session, settings, revision_id, request_id="12345678-1234-4234-8234-123456789abc")

            assert sorted(await asyncio.wait_for(asyncio.gather(backfill(), backfill()), timeout=20)) == [False, True]
            async with sessions() as check:
                from app.models.knowledge_workspace import EvidenceBackfillAudit
                links = (await check.scalars(select(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))).all()
                blocks = (await check.scalars(select(DocumentBlock).where(DocumentBlock.document_version_id == version_id))).all()
                audits = (await check.scalars(select(EvidenceBackfillAudit).where(EvidenceBackfillAudit.revision_id == revision_id))).all()
                assert len(links) == len(blocks) == len(audits) == 1
                assert links[0].document_block_id == blocks[0].id
                assert audits[0].block_id == blocks[0].id and audits[0].actor_kind == 'unverified_caller'
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_backfill_rejects_conflict_created_during_parse(tmp_path, monkeypatch):
    import threading
    from sqlalchemy import delete
    from app.models.knowledge_workspace import ImportConflict
    from app.services.knowledge import evidence_backfill
    from app.tests.test_knowledge_imports import _upload

    started, resume = threading.Event(), threading.Event()
    factory = evidence_backfill.parser_for_path

    def blocking_parser(path, **kwargs):
        parser = factory(path, **kwargs)

        class Parser:
            def parse(self, source):
                sections = parser.parse(source)
                started.set()
                if not resume.wait(10):
                    raise RuntimeError('test barrier timed out')
                return sections
        return Parser()

    monkeypatch.setattr(evidence_backfill, 'parser_for_path', blocking_parser)

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            async with sessions() as seed:
                payload = json.dumps([{'title': '并发冲突', 'content': '合成来源', 'section_path': '一'}], ensure_ascii=False).encode()
                service = KnowledgeImportService(seed, settings)
                batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key=uuid4().hex)
                job_id = batch.jobs[0].id
                await service.run_import(job_id)
                job = await seed.get(ImportJob, job_id)
                assert job.state == 'succeeded'
                revision = await seed.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == job.document_version_id))
                revision_id, entry_id, version_id = revision.id, revision.knowledge_entry_id, job.document_version_id
                await seed.execute(delete(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))
                await seed.execute(delete(DocumentBlock).where(DocumentBlock.document_version_id == version_id))
                await seed.commit()

            async with sessions() as reader:
                task = asyncio.create_task(evidence_backfill.backfill_revision_evidence(reader, settings, revision_id, request_id="12345678-1234-4234-8234-123456789abc"))
                try:
                    assert await asyncio.to_thread(started.wait, 10)
                    async with sessions() as writer:
                        writer.add(ImportConflict(id=str(uuid4()), job_id=job_id, knowledge_entry_id=entry_id,
                                                  incoming_revision_id=revision_id, kind='content_changed', state='pending'))
                        await writer.commit()
                finally:
                    resume.set()
                with pytest.raises(AppError) as exc:
                    await asyncio.wait_for(task, timeout=10)
                assert exc.value.error_code == 'evidence_backfill_unverified'
                await reader.rollback()
            async with sessions() as check:
                assert await check.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == revision_id)) is None
                assert await check.scalar(select(DocumentBlock.id).where(DocumentBlock.document_version_id == version_id)) is None
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_conflict_insert_waits_until_backfill_commits(tmp_path, monkeypatch):
    from sqlalchemy import delete
    from app.models.knowledge_workspace import ImportConflict
    from app.services.knowledge import evidence_backfill
    from app.tests.test_knowledge_imports import _upload

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        checked, proceed = asyncio.Event(), asyncio.Event()
        snapshot = evidence_backfill._conflict_snapshot

        async def pause_after_check(*args, **kwargs):
            result = await snapshot(*args, **kwargs)
            if kwargs.get('lock'):
                checked.set()
                await proceed.wait()
            return result

        monkeypatch.setattr(evidence_backfill, '_conflict_snapshot', pause_after_check)
        try:
            async with sessions() as seed:
                payload = json.dumps([{'title': '测试', 'content': '原文', 'section_path': '一'}], ensure_ascii=False).encode()
                service = KnowledgeImportService(seed, settings)
                batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key=uuid4().hex)
                job_id = batch.jobs[0].id
                await service.run_import(job_id)
                job = await seed.get(ImportJob, job_id)
                assert job.state == 'succeeded'
                revision = await seed.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == job.document_version_id))
                revision_id, entry_id, version_id = revision.id, revision.knowledge_entry_id, job.document_version_id
                await seed.execute(delete(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))
                await seed.execute(delete(DocumentBlock).where(DocumentBlock.document_version_id == version_id))
                await seed.commit()

            async with sessions() as reader, sessions() as writer:
                task = asyncio.create_task(evidence_backfill.backfill_revision_evidence(reader, settings, revision_id, request_id="12345678-1234-4234-8234-123456789abc"))
                insert = None
                try:
                    await asyncio.wait_for(checked.wait(), timeout=10)
                    writer.add(ImportConflict(id=str(uuid4()), job_id=job_id, knowledge_entry_id=entry_id,
                                              incoming_revision_id=revision_id, kind='content_changed', state='pending'))
                    insert = asyncio.create_task(writer.commit())
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(insert), timeout=.2)
                    proceed.set()
                    assert await asyncio.wait_for(task, timeout=10)
                    await asyncio.wait_for(insert, timeout=10)
                finally:
                    proceed.set()
                    for pending in (task, insert):
                        if pending is not None and not pending.done():
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
            async with sessions() as check:
                assert await check.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == revision_id))
                assert await check.scalar(select(ImportConflict.id).where(ImportConflict.knowledge_entry_id == entry_id))
        finally:
            proceed.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_backfill_audit_failure_rolls_back_postgres_transaction(tmp_path):
    from sqlalchemy import delete, event
    from sqlalchemy.exc import SQLAlchemyError
    from app.models.knowledge_workspace import EvidenceBackfillAudit, EvidenceBackfillFailure
    from app.services.knowledge.evidence_backfill import backfill_revision_evidence
    from app.tests.test_knowledge_imports import _upload

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            async with sessions() as session:
                payload = json.dumps([{'title': '测试', 'content': '合成来源', 'section_path': '一'}], ensure_ascii=False).encode()
                service = KnowledgeImportService(session, settings)
                batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key=uuid4().hex)
                job_id = batch.jobs[0].id
                await service.run_import(job_id)
                job = await session.get(ImportJob, job_id)
                assert job.state == 'succeeded'
                revision = await session.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == job.document_version_id))
                revision_id, version_id = revision.id, job.document_version_id
                await session.execute(delete(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))
                await session.execute(delete(DocumentBlock).where(DocumentBlock.document_version_id == version_id))
                await session.commit()

                @event.listens_for(engine.sync_engine, 'before_cursor_execute')
                def fail_audit(_conn, _cursor, statement, _parameters, _context, _many):
                    if statement.lstrip().upper().startswith('INSERT INTO KNOWLEDGE_EVIDENCE_BACKFILL_AUDITS'):
                        raise SQLAlchemyError('synthetic audit failure')

                try:
                    with pytest.raises(SQLAlchemyError, match='synthetic audit failure'):
                        await backfill_revision_evidence(session, settings, revision_id, request_id=str(uuid4()))
                finally:
                    event.remove(engine.sync_engine, 'before_cursor_execute', fail_audit)
                assert not session.in_transaction()
            # Verify from another connection, not the failing identity map.
            async with sessions() as check:
                assert await check.scalar(select(DocumentBlock.id).where(DocumentBlock.document_version_id == version_id)) is None
                assert await check.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == revision_id)) is None
                assert await check.scalar(select(EvidenceBackfillAudit.id).where(EvidenceBackfillAudit.revision_id == revision_id)) is None
                failure = await check.scalar(select(EvidenceBackfillFailure).where(EvidenceBackfillFailure.revision_id == revision_id))
                assert failure is not None
                assert (failure.actor_kind, failure.failure_kind) == ('unverified_caller', 'internal_error')
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_backfill_rejects_provenance_change_during_parse(tmp_path, monkeypatch):
    import threading
    from sqlalchemy import delete
    from app.models.knowledge_workspace import EvidenceBackfillAudit, EvidenceBackfillFailure
    from app.services.knowledge import evidence_backfill
    from app.tests.test_knowledge_imports import _upload

    started, resume = threading.Event(), threading.Event()
    factory = evidence_backfill.parser_for_path

    def blocking_parser(path, **kwargs):
        parser = factory(path, **kwargs)

        class Parser:
            def parse(self, source):
                result = parser.parse(source)
                started.set()
                if not resume.wait(10):
                    raise RuntimeError('test barrier timed out')
                return result
        return Parser()

    monkeypatch.setattr(evidence_backfill, 'parser_for_path', blocking_parser)

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            async with sessions() as seed:
                payload = json.dumps([{'title': '测试', 'content': '合成来源', 'section_path': '一'}], ensure_ascii=False).encode()
                service = KnowledgeImportService(seed, settings)
                batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key=uuid4().hex)
                job_id = batch.jobs[0].id
                await service.run_import(job_id)
                job = await seed.get(ImportJob, job_id)
                assert job.state == 'succeeded'
                revision = await seed.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == job.document_version_id))
                revision_id, version_id = revision.id, job.document_version_id
                await seed.execute(delete(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))
                await seed.execute(delete(DocumentBlock).where(DocumentBlock.document_version_id == version_id))
                await seed.commit()

            async with sessions() as reader:
                task = asyncio.create_task(evidence_backfill.backfill_revision_evidence(reader, settings, revision_id, request_id=str(uuid4())))
                try:
                    assert await asyncio.to_thread(started.wait, 10)
                    async with sessions() as writer:
                        revision = await writer.get(KnowledgeRevision, revision_id)
                        metadata = json.loads(revision.metadata_json)
                        metadata['section_identity'] = 'path:changed'
                        revision.metadata_json = json.dumps(metadata)
                        await writer.commit()
                finally:
                    resume.set()
                with pytest.raises(AppError) as exc:
                    await asyncio.wait_for(task, timeout=10)
                assert exc.value.error_code == 'evidence_backfill_unverified'
            async with sessions() as check:
                assert await check.scalar(select(DocumentBlock.id).where(DocumentBlock.document_version_id == version_id)) is None
                assert await check.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == revision_id)) is None
                assert await check.scalar(select(EvidenceBackfillAudit.id).where(EvidenceBackfillAudit.revision_id == revision_id)) is None
                failure = await check.scalar(select(EvidenceBackfillFailure).where(EvidenceBackfillFailure.revision_id == revision_id))
                assert failure is not None and failure.failure_kind == 'rejected'
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_manual_acceptance_idempotency_and_concurrency():
    from app.models.knowledge_workspace import UnderstandingAcceptance
    from app.services.knowledge.understanding_acceptance import AcceptanceRequest, accept_candidate

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        doc, version, revision, block, link = [str(uuid4()) for _ in range(5)]
        digest = hashlib.sha256('来源原文'.encode()).hexdigest()
        try:
            async with sessions() as seed:
                seed.add(SourceDocument(id=doc, name='synthetic'))
                seed.add(SourceDocumentVersion(id=version, document_id=doc, sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'))
                entry = KnowledgeEntry(title='x', category='x', content='来源原文', source='x')
                seed.add(entry)
                await seed.flush()
                entry_id = entry.id
                seed.add_all([KnowledgeRevision(id=revision, knowledge_entry_id=entry_id, title='x', category='x', content='来源原文', source='x', source_document_version_id=version, section_path='one', content_hash=digest),
                              DocumentBlock(id=block, document_version_id=version, block_index=1, content='来源原文', content_hash=digest),
                              RevisionEvidence(id=link, revision_id=revision, document_block_id=block, quote='来源')])
                await seed.flush()
                entry.draft_revision_id = revision
                await seed.commit()
                expected = entry.lock_version
            async with sessions() as preview_session:
                preview = await preview_understanding(preview_session, Settings(knowledge_understanding_enabled=True, llm_provider='stub'), entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision))
            request = AcceptanceRequest(request_id=str(uuid4()), expected_version=expected, draft_revision_id=revision,
                                        source_snapshot_hash=preview['source_snapshot_hash'], content='人工确认候选', quote='来源', confirmed_by_human=True)
            settings = Settings(knowledge_understanding_acceptance_enabled=True)
            async def attempt(req):
                async with sessions() as session:
                    return await accept_candidate(session, settings, entry_id, req)
            results = await asyncio.gather(attempt(request), attempt(request))
            assert results[0] == results[1]
            with pytest.raises(AppError) as exc:
                await attempt(request.model_copy(update={'content': '不同内容'}))
            assert exc.value.error_code == 'idempotency_conflict'
            with pytest.raises(AppError) as exc:
                await attempt(request.model_copy(update={'request_id': str(uuid4())}))
            assert exc.value.error_code == 'knowledge_version_conflict'
            async with sessions() as check:
                entry = await check.get(KnowledgeEntry, entry_id)
                assert entry.draft_revision_id == results[0] and entry.published_revision_id is None
                assert len((await check.scalars(select(UnderstandingAcceptance).where(UnderstandingAcceptance.entry_id == entry_id))).all()) == 1
                accepted = await check.get(KnowledgeRevision, results[0])
                assert accepted.content == '人工确认候选' and accepted.content_hash is None
                evidence = await check.scalar(select(RevisionEvidence).where(RevisionEvidence.revision_id == accepted.id))
                assert evidence.document_block_id == block and evidence.quote == '来源'
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_manual_acceptance_retry_after_commit_response_lost():
    from app.models.knowledge_workspace import UnderstandingAcceptance
    from app.services.knowledge.understanding_acceptance import AcceptanceRequest, accept_candidate

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        doc, version, revision, block, link = [str(uuid4()) for _ in range(5)]
        digest = hashlib.sha256('合成来源'.encode()).hexdigest()
        try:
            async with sessions() as seed:
                seed.add(SourceDocument(id=doc, name='synthetic'))
                seed.add(SourceDocumentVersion(id=version, document_id=doc, sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'))
                entry = KnowledgeEntry(title='x', category='x', content='合成来源', source='x')
                seed.add(entry)
                await seed.flush()
                entry_id = entry.id
                seed.add_all([KnowledgeRevision(id=revision, knowledge_entry_id=entry_id, title='x', category='x', content='合成来源', source='x', source_document_version_id=version, section_path='one', content_hash=digest),
                              DocumentBlock(id=block, document_version_id=version, block_index=1, content='合成来源', content_hash=digest),
                              RevisionEvidence(id=link, revision_id=revision, document_block_id=block, quote='来源')])
                await seed.flush()
                entry.draft_revision_id = revision
                await seed.commit()
                expected = entry.lock_version
            async with sessions() as reader:
                preview = await preview_understanding(reader, Settings(knowledge_understanding_enabled=True, llm_provider='stub'), entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision))
            request = AcceptanceRequest(request_id=str(uuid4()), expected_version=expected, draft_revision_id=revision,
                                        source_snapshot_hash=preview['source_snapshot_hash'], content='人工候选', quote='来源', confirmed_by_human=True)
            settings = Settings(knowledge_understanding_acceptance_enabled=True)
            async with sessions() as writer:
                real_commit = writer.commit

                async def commit_then_lose_response():
                    await real_commit()
                    raise ConnectionError('synthetic lost commit response')

                writer.commit = commit_then_lose_response
                with pytest.raises(ConnectionError, match='synthetic lost commit response'):
                    await accept_candidate(writer, settings, entry_id, request)
            async with sessions() as retry:
                accepted_id = await accept_candidate(retry, settings, entry_id, request)
            async with sessions() as check:
                entry = await check.get(KnowledgeEntry, entry_id)
                receipts = (await check.scalars(select(UnderstandingAcceptance).where(UnderstandingAcceptance.entry_id == entry_id))).all()
                revisions = (await check.scalars(select(KnowledgeRevision).where(KnowledgeRevision.knowledge_entry_id == entry_id))).all()
                assert entry.draft_revision_id == accepted_id and entry.lock_version == expected + 1
                assert len(receipts) == 1 and receipts[0].revision_id == accepted_id
                assert len(revisions) == 2
                assert len((await check.scalars(select(RevisionEvidence).where(RevisionEvidence.revision_id == accepted_id))).all()) == 1
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('mutation', ['insert_evidence', 'change_source', 'move_revision', 'move_into'])
def test_acceptance_fences_changes_to_existing_revisions(monkeypatch, mutation):
    from app.services.knowledge import understanding_acceptance as acceptance

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        doc, version, revision, other_revision, block, link = [str(uuid4()) for _ in range(6)]
        digest = hashlib.sha256('合成来源'.encode()).hexdigest()
        checked, resume = asyncio.Event(), asyncio.Event()
        original_validate = acceptance.validate_acceptance
        calls = 0

        async def paused_validate(*args, **kwargs):
            nonlocal calls
            result = await original_validate(*args, **kwargs)
            calls += 1
            if calls == 2:
                checked.set()
                await resume.wait()
            return result

        monkeypatch.setattr(acceptance, 'validate_acceptance', paused_validate)
        try:
            async with sessions() as seed:
                seed.add(SourceDocument(id=doc, name='synthetic'))
                seed.add(SourceDocumentVersion(id=version, document_id=doc, sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'))
                entry = KnowledgeEntry(title='x', category='x', content='合成来源', source='x')
                seed.add(entry)
                other_entry = KnowledgeEntry(title='other', category='x', content='other', source='x')
                seed.add(other_entry)
                await seed.flush()
                entry_id = entry.id
                other_entry_id = other_entry.id
                seed.add_all([
                    KnowledgeRevision(id=revision, knowledge_entry_id=entry_id, title='x', category='x', content='合成来源', source='x', source_document_version_id=version, section_path='one', content_hash=digest),
                    KnowledgeRevision(id=other_revision, knowledge_entry_id=other_entry_id if mutation == 'move_into' else entry_id, title='x', category='x', content='合成来源', source='x', source_document_version_id=version, section_path='one', content_hash=digest),
                    DocumentBlock(id=block, document_version_id=version, block_index=1, content='合成来源', content_hash=digest),
                    RevisionEvidence(id=link, revision_id=revision, document_block_id=block, quote='来源'),
                ])
                if mutation == 'move_into':
                    seed.add(RevisionEvidence(id=str(uuid4()), revision_id=other_revision, document_block_id=block, quote='来源'))
                await seed.flush()
                entry.draft_revision_id = revision
                await seed.commit()
                expected = entry.lock_version
            async with sessions() as reader:
                preview = await preview_understanding(reader, Settings(knowledge_understanding_enabled=True, llm_provider='stub'), entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision))
            request = acceptance.AcceptanceRequest(request_id=str(uuid4()), expected_version=expected, draft_revision_id=revision,
                source_snapshot_hash=preview['source_snapshot_hash'], content='人工候选', quote='来源', confirmed_by_human=True)
            async with sessions() as accept_session, sessions() as writer:
                task = asyncio.create_task(acceptance.accept_candidate(accept_session, Settings(knowledge_understanding_acceptance_enabled=True), entry_id, request))
                insert = None
                try:
                    await asyncio.wait_for(checked.wait(), timeout=10)
                    if mutation == 'insert_evidence':
                        writer.add(RevisionEvidence(id=str(uuid4()), revision_id=other_revision, document_block_id=block, quote='来源'))
                    else:
                        target = await writer.get(KnowledgeRevision, other_revision)
                        if mutation == 'change_source':
                            target.section_path = 'changed'
                        elif mutation == 'move_revision':
                            target.knowledge_entry_id = other_entry_id
                        else:
                            target.knowledge_entry_id = entry_id
                    insert = asyncio.create_task(writer.commit())
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(insert), timeout=.2)
                    resume.set()
                    accepted_id = await asyncio.wait_for(task, timeout=10)
                    await asyncio.wait_for(insert, timeout=10)
                finally:
                    resume.set()
                    for pending in (task, insert):
                        if pending is not None and not pending.done():
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
            async with sessions() as check:
                assert (await check.get(KnowledgeEntry, entry_id)).draft_revision_id == accepted_id
                changed = await check.get(KnowledgeRevision, other_revision)
                if mutation == 'insert_evidence':
                    assert await check.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == other_revision))
                elif mutation == 'change_source':
                    assert changed.section_path == 'changed'
                elif mutation == 'move_revision':
                    assert changed.knowledge_entry_id == other_entry_id
                else:
                    assert changed.knowledge_entry_id == entry_id
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_acceptance_serializes_concurrent_workspace_save(monkeypatch):
    from app.schemas.knowledge import KnowledgeUpdate
    from app.services.knowledge import understanding_acceptance as acceptance
    from app.services.knowledge.workspace import KnowledgeWorkspaceService

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        doc, version, revision, block, link = [str(uuid4()) for _ in range(5)]
        digest = hashlib.sha256('合成来源'.encode()).hexdigest()
        checked, resume = asyncio.Event(), asyncio.Event()
        original = acceptance.validate_acceptance
        calls = 0

        async def pause(*args, **kwargs):
            nonlocal calls
            result = await original(*args, **kwargs)
            calls += 1
            if calls == 2:
                checked.set()
                await resume.wait()
            return result

        monkeypatch.setattr(acceptance, 'validate_acceptance', pause)
        try:
            async with sessions() as seed:
                seed.add(SourceDocument(id=doc, name='synthetic'))
                seed.add(SourceDocumentVersion(id=version, document_id=doc, sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'))
                entry = KnowledgeEntry(title='x', category='x', content='合成来源', source='x')
                seed.add(entry)
                await seed.flush()
                entry_id = entry.id
                seed.add_all([
                    KnowledgeRevision(id=revision, knowledge_entry_id=entry_id, title='x', category='x', content='合成来源', source='x', source_document_version_id=version, section_path='one', content_hash=digest),
                    DocumentBlock(id=block, document_version_id=version, block_index=1, content='合成来源', content_hash=digest),
                    RevisionEvidence(id=link, revision_id=revision, document_block_id=block, quote='来源'),
                ])
                await seed.flush()
                entry.draft_revision_id = revision
                await seed.commit()
                expected = entry.lock_version
            async with sessions() as reader:
                preview = await preview_understanding(reader, Settings(knowledge_understanding_enabled=True, llm_provider='stub'), entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision))
            request = acceptance.AcceptanceRequest(request_id=str(uuid4()), expected_version=expected, draft_revision_id=revision,
                source_snapshot_hash=preview['source_snapshot_hash'], content='人工候选', quote='来源', confirmed_by_human=True)
            async with sessions() as accept_session, sessions() as writer:
                task = asyncio.create_task(acceptance.accept_candidate(accept_session, Settings(knowledge_understanding_acceptance_enabled=True), entry_id, request))
                save = None
                try:
                    await asyncio.wait_for(checked.wait(), timeout=10)
                    save = asyncio.create_task(KnowledgeWorkspaceService(writer).save_draft(entry_id, KnowledgeUpdate(content='并发草稿'), expected_version=expected))
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(save), timeout=.2)
                    resume.set()
                    accepted_id = await asyncio.wait_for(task, timeout=10)
                    with pytest.raises(AppError) as exc:
                        await asyncio.wait_for(save, timeout=10)
                    assert exc.value.error_code == 'knowledge_version_conflict'
                finally:
                    resume.set()
                    for pending in (task, save):
                        if pending is not None and not pending.done():
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
            async with sessions() as check:
                entry = await check.get(KnowledgeEntry, entry_id)
                assert entry.draft_revision_id == accepted_id and entry.lock_version == expected + 1
                revisions = (await check.scalars(select(KnowledgeRevision).where(KnowledgeRevision.knowledge_entry_id == entry_id))).all()
                assert len(revisions) == 2
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('first', ['acceptance', 'backfill'])
def test_acceptance_serializes_with_backfill(tmp_path, monkeypatch, first):
    import threading
    from app.services.knowledge import evidence_backfill, understanding_acceptance as acceptance
    from app.tests.test_knowledge_imports import _upload

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'), knowledge_understanding_enabled=True,
                            knowledge_understanding_acceptance_enabled=True, llm_provider='stub')
        checked, resume = asyncio.Event(), asyncio.Event()
        parsed = threading.Event()
        original_validate = acceptance.validate_acceptance
        original_conflicts = evidence_backfill._conflict_snapshot
        parser_factory = evidence_backfill.parser_for_path
        calls = 0

        async def pause(*args, **kwargs):
            nonlocal calls
            result = await original_validate(*args, **kwargs)
            calls += 1
            if first == 'acceptance' and calls == 2:
                checked.set()
                await resume.wait()
            return result

        async def pause_conflicts(*args, **kwargs):
            result = await original_conflicts(*args, **kwargs)
            if first == 'backfill' and kwargs.get('lock'):
                checked.set()
                await resume.wait()
            return result

        def observed_parser(path, **kwargs):
            parser = parser_factory(path, **kwargs)

            class Parser:
                def parse(self, source):
                    result = parser.parse(source)
                    parsed.set()
                    return result
            return Parser()

        monkeypatch.setattr(acceptance, 'validate_acceptance', pause)
        monkeypatch.setattr(evidence_backfill, '_conflict_snapshot', pause_conflicts)
        monkeypatch.setattr(evidence_backfill, 'parser_for_path', observed_parser)
        try:
            async with sessions() as seed:
                payload = json.dumps([{'title': '合成景点', 'content': '合成来源内容', 'section_path': '一'}], ensure_ascii=False).encode()
                service = KnowledgeImportService(seed, settings)
                batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key=uuid4().hex)
                await service.run_import(batch.jobs[0].id)
                job = await seed.get(ImportJob, batch.jobs[0].id)
                assert job.state == 'succeeded'
                revision = await seed.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == job.document_version_id))
                revision_id, entry_id = revision.id, revision.knowledge_entry_id
                entry = await seed.get(KnowledgeEntry, entry_id)
                expected = entry.lock_version
                assert entry.draft_revision_id == revision_id
            async with sessions() as reader:
                preview = await preview_understanding(reader, settings, entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision_id))
            request = acceptance.AcceptanceRequest(request_id=str(uuid4()), expected_version=expected, draft_revision_id=revision_id,
                source_snapshot_hash=preview['source_snapshot_hash'], content='人工候选', quote='合成来源', confirmed_by_human=True)
            async with sessions() as accept_session, sessions() as backfill_session:
                task = backfill = None
                try:
                    if first == 'acceptance':
                        task = asyncio.create_task(acceptance.accept_candidate(accept_session, settings, entry_id, request))
                        await asyncio.wait_for(checked.wait(), timeout=10)
                        backfill = asyncio.create_task(evidence_backfill.backfill_revision_evidence(
                            backfill_session, settings, revision_id, request_id=str(uuid4())))
                        assert await asyncio.to_thread(parsed.wait, 10)
                        waiting = backfill
                    else:
                        backfill = asyncio.create_task(evidence_backfill.backfill_revision_evidence(
                            backfill_session, settings, revision_id, request_id=str(uuid4())))
                        await asyncio.wait_for(checked.wait(), timeout=10)
                        task = asyncio.create_task(acceptance.accept_candidate(accept_session, settings, entry_id, request))
                        waiting = task
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(waiting), timeout=.2)
                    resume.set()
                    accepted_id = await asyncio.wait_for(task, timeout=10)
                    assert await asyncio.wait_for(backfill, timeout=10) is False
                finally:
                    resume.set()
                    for pending in (task, backfill):
                        if pending is not None and not pending.done():
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
            async with sessions() as check:
                entry = await check.get(KnowledgeEntry, entry_id)
                assert entry.draft_revision_id == accepted_id and entry.lock_version == expected + 1
                assert len((await check.scalars(select(RevisionEvidence).where(RevisionEvidence.revision_id == revision_id))).all()) == 1
                assert len((await check.scalars(select(RevisionEvidence).where(RevisionEvidence.revision_id == accepted_id))).all()) == 1
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('first', ['acceptance', 'import'])
def test_reimport_and_acceptance_serialize(tmp_path, monkeypatch, first):
    from app.models.knowledge_workspace import ImportConflict
    from app.services.knowledge import understanding_acceptance as acceptance
    from app.tests.test_knowledge_imports import _upload

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'), knowledge_understanding_enabled=True,
                            knowledge_understanding_acceptance_enabled=True, llm_provider='stub')
        checked, resume = asyncio.Event(), asyncio.Event()
        original = acceptance.validate_acceptance
        calls = 0

        async def pause(*args, **kwargs):
            nonlocal calls
            result = await original(*args, **kwargs)
            calls += 1
            if first == 'acceptance' and calls == 2:
                checked.set()
                await resume.wait()
            return result

        monkeypatch.setattr(acceptance, 'validate_acceptance', pause)
        try:
            async with sessions() as seed:
                service = KnowledgeImportService(seed, settings)
                def payload(content):
                    return json.dumps([{'title': '合成景点', 'content': content, 'section_path': '一'}], ensure_ascii=False).encode()
                initial_batch = await service.create_import([_upload('source.json', payload('合成来源内容'), 'application/json')], idempotency_key=uuid4().hex)
                await service.run_import(initial_batch.jobs[0].id)
                job = await seed.get(ImportJob, initial_batch.jobs[0].id)
                version = await seed.get(SourceDocumentVersion, job.document_version_id)
                revision = await seed.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == version.id))
                revision_id, entry_id = revision.id, revision.knowledge_entry_id
                entry = await seed.get(KnowledgeEntry, entry_id)
                expected = entry.lock_version
                second = await service.create_import([_upload('source.json', payload('更新的合成来源'), 'application/json')], document_ids=[version.document_id], idempotency_key=uuid4().hex)
                job_id = second.jobs[0].id
            async with sessions() as reader:
                preview = await preview_understanding(reader, settings, entry_id, PreviewRequest(expected_version=expected, draft_revision_id=revision_id))
            request = acceptance.AcceptanceRequest(request_id=str(uuid4()), expected_version=expected, draft_revision_id=revision_id,
                source_snapshot_hash=preview['source_snapshot_hash'], content='人工确认候选', quote='合成来源', confirmed_by_human=True)
            async with sessions() as accept_session, sessions() as import_session:
                original_scalar = import_session.scalar

                async def pause_import(statement, *args, **kwargs):
                    result = await original_scalar(statement, *args, **kwargs)
                    if first == 'import' and getattr(statement, '_for_update_arg', None) is not None and result is not None and isinstance(result, KnowledgeEntry) and result.id == entry_id:
                        checked.set()
                        await resume.wait()
                    return result

                monkeypatch.setattr(import_session, 'scalar', pause_import)
                task = importing = None
                try:
                    if first == 'acceptance':
                        task = asyncio.create_task(acceptance.accept_candidate(accept_session, settings, entry_id, request))
                        await asyncio.wait_for(checked.wait(), timeout=10)
                        importing = asyncio.create_task(KnowledgeImportService(import_session, settings).run_import(job_id))
                        waiting = importing
                    else:
                        importing = asyncio.create_task(KnowledgeImportService(import_session, settings).run_import(job_id))
                        await asyncio.wait_for(checked.wait(), timeout=10)
                        task = asyncio.create_task(acceptance.accept_candidate(accept_session, settings, entry_id, request))
                        waiting = task
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(waiting), timeout=.3)
                    resume.set()
                    if first == 'acceptance':
                        accepted_id = await asyncio.wait_for(task, timeout=10)
                        await asyncio.wait_for(importing, timeout=10)
                    else:
                        await asyncio.wait_for(importing, timeout=10)
                        with pytest.raises(AppError) as exc:
                            await asyncio.wait_for(task, timeout=10)
                        assert exc.value.error_code == 'knowledge_version_conflict'
                finally:
                    resume.set()
                    for pending in (task, importing):
                        if pending is not None and not pending.done():
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
            async with sessions() as check:
                entry = await check.get(KnowledgeEntry, entry_id)
                job = await check.get(ImportJob, job_id)
                conflicts = (await check.scalars(select(ImportConflict).where(ImportConflict.job_id == job_id))).all()
                assert job.state == 'succeeded'
                assert entry.lock_version == expected + 1
                if first == 'acceptance':
                    assert entry.draft_revision_id == accepted_id
                    assert len(conflicts) == 1 and conflicts[0].current_revision_id == accepted_id
                    incoming = await check.get(KnowledgeRevision, conflicts[0].incoming_revision_id)
                else:
                    assert not conflicts and entry.draft_revision_id != revision_id
                    incoming = await check.get(KnowledgeRevision, entry.draft_revision_id)
                assert incoming.content == '更新的合成来源'
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
def test_opposite_section_order_concurrent_reimports(tmp_path, monkeypatch):
    from app.tests.test_knowledge_imports import _upload

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        locked, resume = asyncio.Event(), asyncio.Event()

        def payload(order, suffix):
            return json.dumps([{'title': name, 'content': name + suffix, 'section_path': name}
                               for name in order], ensure_ascii=False).encode()

        try:
            async with sessions() as seed:
                service = KnowledgeImportService(seed, settings)
                initial = await service.create_import([_upload('source.json', payload(['甲', '乙'], '原文'), 'application/json')], idempotency_key=uuid4().hex)
                await service.run_import(initial.jobs[0].id)
                version = await seed.get(SourceDocumentVersion, initial.jobs[0].document_version_id)
                document_id = version.document_id
                batches = []
                for order, suffix in [(['甲', '乙'], '更新一'), (['乙', '甲'], '更新二')]:
                    batch = await service.create_import([_upload('source.json', payload(order, suffix), 'application/json')], document_ids=[document_id], idempotency_key=uuid4().hex)
                    batches.append(batch.jobs[0].id)
            async with sessions() as first_session, sessions() as second_session:
                original_scalar = first_session.scalar
                paused = False

                async def pause_first(statement, *args, **kwargs):
                    nonlocal paused
                    result = await original_scalar(statement, *args, **kwargs)
                    if not paused and isinstance(result, KnowledgeEntry) and getattr(statement, '_for_update_arg', None) is not None:
                        paused = True
                        locked.set()
                        await resume.wait()
                    return result

                monkeypatch.setattr(first_session, 'scalar', pause_first)
                first = asyncio.create_task(KnowledgeImportService(first_session, settings).run_import(batches[0]))
                second = None
                try:
                    await asyncio.wait_for(locked.wait(), 10)
                    second = asyncio.create_task(KnowledgeImportService(second_session, settings).run_import(batches[1]))
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(second), .3)
                    resume.set()
                    await asyncio.wait_for(asyncio.gather(first, second), 15)
                finally:
                    resume.set()
                    for task in (first, second):
                        if task is not None and not task.done():
                            task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
            async with sessions() as check:
                jobs = [await check.get(ImportJob, job_id) for job_id in batches]
                assert [job.state for job in jobs] == ['succeeded', 'succeeded']
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('first', ['import', 'publication'])
def test_publication_and_reimport_serialize(tmp_path, monkeypatch, first):
    from app.models.knowledge_workspace import ImportConflict
    from app.schemas.knowledge import KnowledgeUpdate
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.knowledge.workspace import KnowledgeWorkspaceService
    from app.tests.test_knowledge_imports import _upload
    from app.tests.test_knowledge_publication import FakeEmbedder, FakeVectorStore

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        locked, resume, publishing = asyncio.Event(), asyncio.Event(), asyncio.Event()
        def payload(content):
            return json.dumps([{'title': '合成景点', 'content': content, 'section_path': '一'}], ensure_ascii=False).encode()
        try:
            async with sessions() as seed:
                imports = KnowledgeImportService(seed, settings)
                batch = await imports.create_import([_upload('source.json', payload('原始来源'), 'application/json')], idempotency_key=uuid4().hex)
                await imports.run_import(batch.jobs[0].id)
                version = await seed.get(SourceDocumentVersion, batch.jobs[0].document_version_id)
                revision = await seed.scalar(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == version.id))
                entry_id, document_id = revision.knowledge_entry_id, version.document_id
                entry = await seed.get(KnowledgeEntry, entry_id)
                entry, draft = await KnowledgeWorkspaceService(seed).save_draft(entry_id, KnowledgeUpdate(content='人工草稿'), expected_version=entry.lock_version)
                draft_id, expected = draft.id, entry.lock_version
                newer = await imports.create_import([_upload('source.json', payload('更新来源'), 'application/json')], document_ids=[document_id], idempotency_key=uuid4().hex)
                import_id = newer.jobs[0].id
            async with sessions() as db:
                service = KnowledgePublicationService(db, FakeEmbedder(), FakeVectorStore())
                job = await service.create_publication([{'entry_id': entry_id, 'revision_id': draft_id, 'expected_version': expected}], idempotency_key=uuid4().hex)
                publication_id = job.id
            async with sessions() as importer, sessions() as publisher:
                original_scalar = importer.scalar
                async def pause_import(statement, *args, **kwargs):
                    result = await original_scalar(statement, *args, **kwargs)
                    if first == 'import' and isinstance(result, KnowledgeEntry) and result.id == entry_id and getattr(statement, '_for_update_arg', None) is not None:
                        locked.set()
                        await resume.wait()
                    return result
                monkeypatch.setattr(importer, 'scalar', pause_import)
                publisher_scalar = publisher.scalar
                async def pause_publication(statement, *args, **kwargs):
                    result = await publisher_scalar(statement, *args, **kwargs)
                    if first == 'publication' and isinstance(result, KnowledgeEntry) and result.id == entry_id and getattr(statement, '_for_update_arg', None) is not None:
                        locked.set()
                        await resume.wait()
                    return result
                monkeypatch.setattr(publisher, 'scalar', pause_publication)
                service = KnowledgePublicationService(publisher, FakeEmbedder(), FakeVectorStore())
                original_commit = service._commit_publication
                async def observe_commit(*args):
                    publishing.set()
                    return await original_commit(*args)
                monkeypatch.setattr(service, '_commit_publication', observe_commit)
                importing = task = None
                try:
                    if first == 'import':
                        importing = asyncio.create_task(KnowledgeImportService(importer, settings).run_import(import_id))
                        await asyncio.wait_for(locked.wait(), 10)
                        task = asyncio.create_task(service.run_publication(publication_id))
                        await asyncio.wait_for(publishing.wait(), 10)
                        waiting = task
                    else:
                        task = asyncio.create_task(service.run_publication(publication_id))
                        await asyncio.wait_for(locked.wait(), 10)
                        importing = asyncio.create_task(KnowledgeImportService(importer, settings).run_import(import_id))
                        waiting = importing
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(waiting), .3)
                    resume.set()
                    await asyncio.wait_for(asyncio.gather(importing, task), 15)
                finally:
                    resume.set()
                    for pending in (importing, task):
                        if pending is not None and not pending.done():
                            pending.cancel()
                            await asyncio.gather(pending, return_exceptions=True)
            async with sessions() as check:
                entry = await check.get(KnowledgeEntry, entry_id)
                conflict = await check.scalar(select(ImportConflict).where(ImportConflict.job_id == import_id))
                service = KnowledgePublicationService(check, FakeEmbedder(), FakeVectorStore())
                job = await service.get_publication(publication_id)
                if first == 'import':
                    assert conflict is not None and conflict.state == 'pending'
                    assert job.state == 'failed' and entry.published_revision_id is None and entry.draft_revision_id == draft_id
                else:
                    assert job.state == 'succeeded' and entry.published_revision_id == draft_id
                    assert conflict is None and entry.draft_revision_id != draft_id
                    incoming = await check.get(KnowledgeRevision, entry.draft_revision_id)
                    assert incoming.content == '更新来源' and incoming.base_revision_id == draft_id
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('first', ['import', 'publication'])
def test_multi_entry_publication_and_reverse_order_reimport(tmp_path, monkeypatch, first):
    from app.models.knowledge_workspace import ImportConflict
    from app.schemas.knowledge import KnowledgeUpdate
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.knowledge.workspace import KnowledgeWorkspaceService
    from app.tests.test_knowledge_imports import _upload
    from app.tests.test_knowledge_publication import FakeEmbedder, FakeVectorStore

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        locked, resume = asyncio.Event(), asyncio.Event()

        def payload(names, suffix):
            return json.dumps([{'title': name, 'content': name + suffix, 'section_path': name}
                               for name in names], ensure_ascii=False).encode()
        try:
            async with sessions() as seed:
                imports = KnowledgeImportService(seed, settings)
                batch = await imports.create_import([_upload('source.json', payload(['甲', '乙'], '原文'), 'application/json')], idempotency_key=uuid4().hex)
                await imports.run_import(batch.jobs[0].id)
                version = await seed.get(SourceDocumentVersion, batch.jobs[0].document_version_id)
                document_id = version.document_id
                revisions = (await seed.scalars(select(KnowledgeRevision).where(KnowledgeRevision.source_document_version_id == version.id))).all()
                assert len(revisions) == 2
                drafts = []
                for revision in revisions:
                    entry = await seed.get(KnowledgeEntry, revision.knowledge_entry_id)
                    entry, draft = await KnowledgeWorkspaceService(seed).save_draft(entry.id, KnowledgeUpdate(content='人工' + entry.title), expected_version=entry.lock_version)
                    drafts.append({'entry_id': entry.id, 'revision_id': draft.id, 'expected_version': entry.lock_version})
                newer = await imports.create_import([_upload('source.json', payload(['乙', '甲'], '更新'), 'application/json')], document_ids=[document_id], idempotency_key=uuid4().hex)
                import_id = newer.jobs[0].id
            async with sessions() as db:
                service = KnowledgePublicationService(db, FakeEmbedder(), FakeVectorStore())
                job = await service.create_publication(sorted(drafts, key=lambda x: x['entry_id'], reverse=True), idempotency_key=uuid4().hex)
                publication_id = job.id
            async with sessions() as importer, sessions() as publisher:
                holder = importer if first == 'import' else publisher
                original_scalar = holder.scalar
                paused = False
                async def pause_first(statement, *args, **kwargs):
                    nonlocal paused
                    result = await original_scalar(statement, *args, **kwargs)
                    if not paused and isinstance(result, KnowledgeEntry) and getattr(statement, '_for_update_arg', None) is not None:
                        paused = True
                        locked.set()
                        await resume.wait()
                    return result
                monkeypatch.setattr(holder, 'scalar', pause_first)
                service = KnowledgePublicationService(publisher, FakeEmbedder(), FakeVectorStore())
                import_task = publish_task = None
                try:
                    if first == 'import':
                        import_task = asyncio.create_task(KnowledgeImportService(importer, settings).run_import(import_id))
                        await asyncio.wait_for(locked.wait(), 10)
                        publish_task = asyncio.create_task(service.run_publication(publication_id))
                        waiting = publish_task
                    else:
                        publish_task = asyncio.create_task(service.run_publication(publication_id))
                        await asyncio.wait_for(locked.wait(), 10)
                        import_task = asyncio.create_task(KnowledgeImportService(importer, settings).run_import(import_id))
                        waiting = import_task
                    with pytest.raises(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(waiting), .3)
                    resume.set()
                    await asyncio.wait_for(asyncio.gather(import_task, publish_task), 15)
                finally:
                    resume.set()
                    for task in (import_task, publish_task):
                        if task is not None and not task.done():
                            task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
            async with sessions() as check:
                job = await KnowledgePublicationService(check, FakeEmbedder(), FakeVectorStore()).get_publication(publication_id)
                imported = await check.get(ImportJob, import_id)
                conflicts = (await check.scalars(select(ImportConflict).where(ImportConflict.job_id == import_id))).all()
                assert imported.state == 'succeeded'
                assert job.state == ('failed' if first == 'import' else 'succeeded')
                assert len(conflicts) == (2 if first == 'import' else 0)
                for item in drafts:
                    entry = await check.get(KnowledgeEntry, item['entry_id'])
                    if first == 'import':
                        assert entry.published_revision_id is None and entry.draft_revision_id == item['revision_id']
                    else:
                        assert entry.published_revision_id == item['revision_id']
                        incoming = await check.get(KnowledgeRevision, entry.draft_revision_id)
                        assert incoming.base_revision_id == item['revision_id'] and incoming.content == entry.title + '更新'
        finally:
            resume.set()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv('GUIDE_TEST_POSTGRES_URL'), reason='requires disposable PostgreSQL')
@pytest.mark.parametrize('mutation', ['unchanged', 'evidence', 'withdraw', 'during_snapshot', 'add_evidence', 'delete_subject_link', 'replace_subject_link', 'replace_same_subject_link', 'evidence_aba', 'withdraw_after_second_snapshot'])
def test_related_lookup_rechecks_committed_changes_before_return(monkeypatch, mutation):
    from app.models.knowledge_workspace import RevisionSubjectLink
    from app.services.knowledge import related_evidence

    async def scenario():
        engine = create_async_engine(_safe_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        paused, resume = asyncio.Event(), asyncio.Event()
        original = related_evidence._read_related_snapshot
        calls = 0
        async def pause(*args, **kwargs):
            nonlocal calls
            snapshot = await original(*args, **kwargs)
            calls += 1
            if ((calls == 1 and mutation not in ('during_snapshot', 'withdraw_after_second_snapshot'))
                    or (calls == 2 and mutation == 'withdraw_after_second_snapshot')):
                paused.set()
                await resume.wait()
            return snapshot
        monkeypatch.setattr(related_evidence, '_read_related_snapshot', pause)
        doc, version, subject_rev, revision, block, link, subject_link = [str(uuid4()) for _ in range(7)]
        digest = hashlib.sha256('合成来源'.encode()).hexdigest()
        try:
            async with sessions() as seed:
                seed.add(SourceDocument(id=doc, name='synthetic'))
                seed.add(SourceDocumentVersion(id=version, document_id=doc, sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain', parse_status='succeeded'))
                subject = KnowledgeEntry(title='subject', category='x', content='x', source='x')
                owner = KnowledgeEntry(title='owner', category='x', content='x', source='x')
                seed.add_all([subject, owner])
                await seed.flush()
                subject_id, owner_id = subject.id, owner.id
                seed.add_all([KnowledgeRevision(id=subject_rev, knowledge_entry_id=subject_id, title='subject', category='x', content='x', source='x'),
                              KnowledgeRevision(id=revision, knowledge_entry_id=owner_id, title='owner', category='x', content='候选', source='x', source_document_version_id=version),
                              DocumentBlock(id=block, document_version_id=version, block_index=1, content='合成来源', content_hash=digest),
                              RevisionEvidence(id=link, revision_id=revision, document_block_id=block, quote='来源'),
                              RevisionSubjectLink(id=subject_link, revision_id=revision, subject_entry_id=subject_id)])
                await seed.flush()
                subject.published_revision_id, owner.published_revision_id = subject_rev, revision
                await seed.commit()
            async with sessions() as reader, sessions() as writer:
                original_get = reader.get
                async def pause_get(entity, *args, **kwargs):
                    value = await original_get(entity, *args, **kwargs)
                    if mutation == 'during_snapshot' and entity is KnowledgeEntry and not paused.is_set():
                        paused.set()
                        await resume.wait()
                    return value
                monkeypatch.setattr(reader, 'get', pause_get)
                task = asyncio.create_task(related_evidence.published_related_revisions(reader, subject_id))
                try:
                    await asyncio.wait_for(paused.wait(), 10)
                    if mutation in ('evidence', 'during_snapshot'):
                        await writer.execute(update(DocumentBlock).where(DocumentBlock.id == block).values(content='更改来源'))
                    elif mutation in ('withdraw', 'withdraw_after_second_snapshot'):
                        await writer.execute(update(KnowledgeEntry).where(KnowledgeEntry.id == owner_id).values(withdrawn_at=datetime.now(UTC)))
                    elif mutation == 'add_evidence':
                        new_block = str(uuid4())
                        writer.add(DocumentBlock(id=new_block, document_version_id=version, block_index=2, content='另一来源', content_hash=hashlib.sha256('另一来源'.encode()).hexdigest()))
                        writer.add(RevisionEvidence(id=str(uuid4()), revision_id=revision, document_block_id=new_block, quote='来源'))
                    elif mutation == 'delete_subject_link':
                        existing = await writer.get(RevisionSubjectLink, subject_link)
                        await writer.delete(existing)
                    elif mutation in ('replace_subject_link', 'replace_same_subject_link'):
                        existing = await writer.get(RevisionSubjectLink, subject_link)
                        await writer.delete(existing)
                        await writer.flush()
                        writer.add(RevisionSubjectLink(id=subject_link if mutation == 'replace_same_subject_link' else str(uuid4()), revision_id=revision, subject_entry_id=subject_id))
                    elif mutation == 'evidence_aba':
                        await writer.execute(update(RevisionEvidence).where(RevisionEvidence.id == link).values(quote='合成'))
                        await writer.commit()
                        await writer.execute(update(RevisionEvidence).where(RevisionEvidence.id == link).values(quote='来源'))
                    await writer.commit()
                    resume.set()
                    result = await asyncio.wait_for(task, 10)
                    if mutation in ('unchanged', 'withdraw_after_second_snapshot'):
                        assert result == [{'revision_id': revision, 'entry_id': owner_id, 'content': '候选', 'evidence_ids': [link]}]
                        if mutation == 'withdraw_after_second_snapshot':
                            # Documents the delivery gap, not an acceptable production contract.
                            assert (await writer.get(KnowledgeEntry, owner_id, populate_existing=True)).withdrawn_at is not None
                    else:
                        assert result == []
                finally:
                    resume.set()
                    if not task.done():
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
        finally:
            await engine.dispose()
    asyncio.run(scenario())
