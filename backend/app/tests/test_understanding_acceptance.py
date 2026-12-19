import asyncio
import hashlib

import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, KnowledgeRevision, RevisionEvidence, SourceDocument, SourceDocumentVersion
from app.services.knowledge.understanding_acceptance import AcceptanceRequest, validate_acceptance
from app.services.knowledge.understanding_preview import PreviewRequest, preview_understanding
from app.tests.async_db import open_test_session


def test_acceptance_validation_fails_closed_without_writing(tmp_path):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'candidate.db'))
        try:
            digest = hashlib.sha256('来源原文'.encode()).hexdigest()
            session.add(SourceDocument(id='doc', name='synthetic'))
            session.add(SourceDocumentVersion(id='version', document_id='doc', sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'))
            entry = KnowledgeEntry(title='x', category='x', content='来源原文', source='x')
            session.add(entry)
            await session.flush()
            revision = KnowledgeRevision(id='draft', knowledge_entry_id=entry.id, title='x', category='x', content='来源原文', source='x', source_document_version_id='version', section_path='one', content_hash=digest)
            session.add_all([revision, DocumentBlock(id='block', document_version_id='version', block_index=1, content='来源原文', content_hash=digest), RevisionEvidence(id='link', revision_id='draft', document_block_id='block', quote='来源')])
            entry.draft_revision_id = 'draft'
            await session.commit()
            entry_id, version = entry.id, entry.lock_version
            preview = await preview_understanding(session, Settings(knowledge_understanding_enabled=True, llm_provider='stub'), entry_id, PreviewRequest(expected_version=version, draft_revision_id='draft'))
            request = AcceptanceRequest(request_id='12345678-1234-4234-8234-123456789abc', expected_version=version, draft_revision_id='draft', source_snapshot_hash=preview['source_snapshot_hash'], content='待人工核对', quote='来源', confirmed_by_human=True)
            assert (await validate_acceptance(session, entry_id, request))['block_id'] == 'block'
            for changes, error in [({'confirmed_by_human': False}, 'understanding_confirmation_required'), ({'quote': '不存在'}, 'understanding_unverified_quote'), ({'expected_version': version + 1}, 'knowledge_version_conflict'), ({'source_snapshot_hash': '0'*64}, 'understanding_source_changed')]:
                with pytest.raises(AppError) as exc:
                    await validate_acceptance(session, entry_id, request.model_copy(update=changes))
                assert exc.value.error_code == error
            block = await session.get(DocumentBlock, 'block')
            block.locator_json = '{"changed":true}'
            await session.commit()
            with pytest.raises(AppError) as exc:
                await validate_acceptance(session, entry_id, request)
            assert exc.value.error_code == 'understanding_source_changed'
            assert len((await session.scalars(select(KnowledgeRevision))).all()) == 1
            assert entry.published_revision_id is None and entry.draft_revision_id == 'draft'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize('enabled,expected', [(False, 404), (True, 503)])
def test_acceptance_gate_requires_admin_and_never_calls_writer(enabled, expected, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.auth import create_admin_token
    from app.api.knowledge import router
    from app.core.deps import get_app_settings
    from app.services.knowledge import understanding_acceptance

    def forbidden(*args, **kwargs):
        raise AssertionError('reserved route must not invoke acceptance writes')

    monkeypatch.setattr(understanding_acceptance, 'accept_candidate', forbidden)
    settings = Settings(knowledge_understanding_acceptance_enabled=enabled, admin_token_secret='synthetic-test-secret')
    app = FastAPI()
    app.include_router(router, prefix='/knowledge')
    app.dependency_overrides[get_app_settings] = lambda: settings
    body = {'request_id': '12345678-1234-4234-8234-123456789abc', 'expected_version': 1,
            'draft_revision_id': 'draft', 'source_snapshot_hash': 'a' * 64,
            'content': '人工审核候选', 'quote': '原文', 'confirmed_by_human': True}
    with TestClient(app) as client:
        path = '/knowledge/1/understanding-acceptance'
        assert client.post(path, json=body).status_code == 401
        assert client.post(path, json=body, headers={'Authorization': 'Bearer invalid'}).status_code == 401
        token = create_admin_token(settings.admin_token_secret)
        headers = {'Authorization': f'Bearer {token}'}
        assert client.post(path, json=body, headers=headers).status_code == expected
        assert client.post(path, json={**body, 'confirmed_by_human': 'true'}, headers=headers).status_code == 422
