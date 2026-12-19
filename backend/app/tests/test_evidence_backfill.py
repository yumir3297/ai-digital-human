import asyncio
import json

import pytest
from sqlalchemy import delete, select

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.knowledge_workspace import DocumentBlock, EvidenceBackfillAudit, EvidenceBackfillFailure, ImportJob, KnowledgeRevision, RevisionEvidence, SourceDocumentVersion
from app.services.knowledge.evidence_backfill import backfill_revision_evidence
from app.services.knowledge.imports import KnowledgeImportService
from app.tests.async_db import open_test_session
from app.tests.test_knowledge_imports import _upload

REQUEST_ID = '12345678-1234-4234-8234-123456789abc'

@pytest.mark.parametrize('failure', [None, 'missing', 'hash', 'content', 'locator', 'metadata_missing', 'metadata_document', 'metadata_identity', 'title'])
def test_backfill_reconstructs_or_fails_closed(tmp_path, failure):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'legacy.db'))
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            payload = json.dumps([{'title': '景点', 'content': '可核验的来源文本', 'section_path': '敏感定位内容'}], ensure_ascii=False).encode()
            service = KnowledgeImportService(session, settings)
            batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key='legacy')
            await service.run_import(batch.jobs[0].id)
            job = await session.get(ImportJob, batch.jobs[0].id)
            assert job.state == 'succeeded'
            revision = await session.scalar(select(KnowledgeRevision))
            version = await session.get(SourceDocumentVersion, revision.source_document_version_id)
            revision_id = revision.id
            path = settings.knowledge_upload_root / version.storage_path
            await session.execute(delete(RevisionEvidence))
            await session.execute(delete(DocumentBlock))
            if failure == 'missing':
                path.unlink()
            elif failure == 'hash':
                path.write_bytes(b'changed')
            elif failure == 'content':
                revision.content = '人工修改'
            elif failure == 'locator':
                revision.section_path = '不存在'
            elif failure == 'metadata_missing':
                revision.metadata_json = None
            elif failure == 'metadata_document':
                metadata = json.loads(revision.metadata_json)
                metadata['source_document_id'] = 'different'
                revision.metadata_json = json.dumps(metadata)
            elif failure == 'metadata_identity':
                metadata = json.loads(revision.metadata_json)
                metadata['section_identity'] = 'path:other'
                revision.metadata_json = json.dumps(metadata)
            elif failure == 'title':
                revision.title = '人工更改'
            await session.commit()
            if failure:
                with pytest.raises(AppError) as exc:
                    await backfill_revision_evidence(session, settings, revision_id, request_id=REQUEST_ID)
                assert exc.value.error_code == 'evidence_backfill_unverified'
                await session.rollback()
                assert await session.scalar(select(RevisionEvidence.id)) is None
                assert await session.scalar(select(DocumentBlock.id)) is None
                assert await session.scalar(select(EvidenceBackfillAudit.id)) is None
                failure_audit = await session.scalar(select(EvidenceBackfillFailure))
                assert failure_audit.failure_kind == 'rejected' and failure_audit.actor_kind == 'unverified_caller'
            else:
                assert await backfill_revision_evidence(session, settings, revision_id, request_id=REQUEST_ID)
                evidence = await session.scalar(select(RevisionEvidence))
                block = await session.get(DocumentBlock, evidence.document_block_id)
                assert evidence.revision_id == revision_id and evidence.quote == '可核验的来源文本'
                assert json.loads(block.locator_json)['reconstructed'] is True
                audit = await session.scalar(select(EvidenceBackfillAudit))
                assert (audit.actor_kind, audit.request_id, audit.revision_id, audit.block_id) == ('unverified_caller', REQUEST_ID, revision_id, block.id)
                assert '可核验的来源文本' not in audit.locator_json
                assert '敏感定位内容' not in audit.locator_json
                import hashlib
                assert json.loads(audit.locator_json) == {'sha256': hashlib.sha256(block.locator_json.encode('utf-8')).hexdigest()}
                await session.rollback()
                assert not await backfill_revision_evidence(session, settings, revision_id, request_id=REQUEST_ID)
                assert len((await session.scalars(select(RevisionEvidence.id))).all()) == 1
                assert len((await session.scalars(select(EvidenceBackfillAudit.id))).all()) == 1
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_backfill_rejects_revision_changed_during_parse(tmp_path, monkeypatch):
    import threading
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.services.knowledge import evidence_backfill

    started, resume = threading.Event(), threading.Event()
    original_factory = evidence_backfill.parser_for_path

    def blocking_factory(path, **kwargs):
        parser = original_factory(path, **kwargs)

        class BlockingParser:
            def parse(self, source):
                sections = parser.parse(source)
                started.set()
                if not resume.wait(10):
                    raise RuntimeError('test barrier timed out')
                return sections
        return BlockingParser()

    monkeypatch.setattr(evidence_backfill, 'parser_for_path', blocking_factory)

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'concurrent.db'))
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            payload = json.dumps([{'title': '景点', 'content': '原文', 'section_path': '章节'}], ensure_ascii=False).encode()
            service = KnowledgeImportService(session, settings)
            batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key='race')
            await service.run_import(batch.jobs[0].id)
            revision_id = (await session.scalar(select(KnowledgeRevision))).id
            await session.execute(delete(RevisionEvidence))
            await session.execute(delete(DocumentBlock))
            await session.commit()
            task = asyncio.create_task(backfill_revision_evidence(session, settings, revision_id, request_id=REQUEST_ID))
            try:
                assert await asyncio.to_thread(started.wait, 10)
                async with async_sessionmaker(engine, expire_on_commit=False)() as other:
                    revision = await other.get(KnowledgeRevision, revision_id)
                    revision.content = '并发修改'
                    await other.commit()
            finally:
                resume.set()
            with pytest.raises(AppError) as exc:
                await task
            assert exc.value.error_code == 'evidence_backfill_unverified'
            assert await session.scalar(select(RevisionEvidence.id)) is None
            assert await session.scalar(select(DocumentBlock.id)) is None
        finally:
            resume.set()
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_audit_insert_failure_rolls_back_evidence(tmp_path):
    from sqlalchemy import event
    from sqlalchemy.exc import SQLAlchemyError

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'atomic.db'))
        settings = Settings(knowledge_upload_dir=str(tmp_path / 'uploads'))
        try:
            payload = json.dumps([{'title': '测试', 'content': '原文', 'section_path': '一'}], ensure_ascii=False).encode()
            service = KnowledgeImportService(session, settings)
            batch = await service.create_import([_upload('source.json', payload, 'application/json')], idempotency_key='atomic')
            await service.run_import(batch.jobs[0].id)
            revision_id = (await session.scalar(select(KnowledgeRevision))).id
            await session.execute(delete(RevisionEvidence))
            await session.execute(delete(DocumentBlock))
            await session.commit()

            @event.listens_for(engine.sync_engine, 'before_cursor_execute')
            def fail_audit(_conn, _cursor, statement, _parameters, _context, _many):
                if statement.lstrip().upper().startswith('INSERT INTO KNOWLEDGE_EVIDENCE_BACKFILL_AUDITS'):
                    raise SQLAlchemyError('synthetic audit failure')

            try:
                with pytest.raises(SQLAlchemyError, match='synthetic audit failure'):
                    await backfill_revision_evidence(session, settings, revision_id, request_id=REQUEST_ID)
            finally:
                event.remove(engine.sync_engine, 'before_cursor_execute', fail_audit)
            # The service owns the transaction and must clean it up itself.
            assert not session.in_transaction()
            assert await session.scalar(select(DocumentBlock.id)) is None
            assert await session.scalar(select(RevisionEvidence.id)) is None
            assert await session.scalar(select(EvidenceBackfillAudit.id)) is None
            assert (await session.scalar(select(EvidenceBackfillFailure))).failure_kind == 'internal_error'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize('enabled,expected', [(False, 404), (True, 503)])
def test_backfill_endpoint_requires_admin_and_remains_write_disabled(enabled, expected, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.auth import create_admin_token
    from app.api.knowledge_imports import router
    from app.core.deps import get_app_settings
    from app.services.knowledge import evidence_backfill

    def forbidden(*args, **kwargs):
        raise AssertionError('experimental backfill must not run through the gate')

    monkeypatch.setattr(evidence_backfill, 'backfill_revision_evidence', forbidden)
    settings = Settings(knowledge_evidence_backfill_enabled=enabled, admin_token_secret='synthetic-test-secret')
    app = FastAPI()
    app.include_router(router, prefix='/imports')
    app.dependency_overrides[get_app_settings] = lambda: settings
    path = '/imports/revisions/12345678-1234-4234-8234-123456789abc/evidence-backfill'
    with TestClient(app) as client:
        assert client.post(path).status_code == 401
        assert client.post(path, headers={'Authorization': 'Bearer invalid'}).status_code == 401
        token = create_admin_token(settings.admin_token_secret)
        assert client.post(path, headers={'Authorization': f'Bearer {token}'}).status_code == expected
