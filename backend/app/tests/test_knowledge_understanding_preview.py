import asyncio
import hashlib
import json

import httpx
import pytest
from sqlalchemy import select

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, KnowledgeRevision, RevisionEvidence, SourceDocument, SourceDocumentVersion
from app.services.knowledge.understanding_preview import PreviewRequest, preview_understanding
from app.tests.async_db import open_test_session
from app.services.provider_budget import ProviderBudget, ProviderBudgetExceeded, provider_budget_scope


def test_preview_validates_quote_and_never_writes_candidate(tmp_path):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'preview.db'))
        try:
            session.add(SourceDocument(id='doc', name='synthetic'))
            session.add(SourceDocumentVersion(id='version', document_id='doc', sha256='a' * 64, storage_path='synthetic', original_filename='synthetic.json', mime_type='application/json'))
            entry = KnowledgeEntry(title='景点', category='待分类', content='原文内容', source='synthetic.json')
            session.add(entry)
            await session.flush()
            digest = hashlib.sha256('原文内容'.encode()).hexdigest()
            session.add(KnowledgeRevision(id='draft', knowledge_entry_id=entry.id, title='景点', category='待分类', content='原文内容', source='synthetic.json', source_document_version_id='version', section_path='section', content_hash=digest))
            session.add(DocumentBlock(id='block', document_version_id='version', block_index=1, content='原文内容', content_hash=digest))
            session.add(RevisionEvidence(id='evidence', revision_id='draft', document_block_id='block', quote='原文'))
            entry.draft_revision_id = 'draft'
            await session.commit()
            entry_id, version = entry.id, entry.lock_version
            request = PreviewRequest(expected_version=version, draft_revision_id='draft')
            settings = Settings(knowledge_understanding_enabled=True, llm_provider='stub')
            result = await preview_understanding(session, settings, entry_id, request)
            assert result['mode'] == 'synthetic_stub' and result['candidate']['quote'] == '原文内容'
            assert result['fact_checked'] is False and result['source_document_version_id'] == 'version'
            assert result['source_block_id'] == 'block'
            assert len((await session.scalars(select(KnowledgeRevision))).all()) == 1
            assert entry.published_revision_id is None

            async def bad_quote(_request):
                body = {'choices': [{'message': {'content': json.dumps({'content': '模型候选', 'quote': '不存在的原文'}, ensure_ascii=False)}}]}
                return httpx.Response(200, json=body)
            async with httpx.AsyncClient(transport=httpx.MockTransport(bad_quote)) as client:
                remote = Settings(knowledge_understanding_enabled=True, llm_provider='openai', llm_api_key='test-key', llm_base_url='https://example.invalid/v1', llm_model='test')
                with pytest.raises(AppError) as exc:
                    await preview_understanding(session, remote, entry_id, request, client=client)
                assert exc.value.error_code == 'understanding_unverified_quote'
            async def valid_quote(_request):
                body = {'choices': [{'message': {'content': json.dumps({'content': '候选，需要人工核对', 'quote': '原文'}, ensure_ascii=False)}}]}
                return httpx.Response(200, json=body)
            async with httpx.AsyncClient(transport=httpx.MockTransport(valid_quote)) as client:
                model_result = await preview_understanding(session, remote, entry_id, request, client=client)
                assert model_result['mode'] == 'model' and model_result['candidate']['quote'] == '原文'
                assert model_result['fact_checked'] is False
            async def truncated(http_request):
                assert json.loads(http_request.content)["thinking"] == {"type": "disabled"}
                body = (await valid_quote(http_request)).json()
                body["choices"][0]["finish_reason"] = "length"
                return httpx.Response(200, json=body)
            async with httpx.AsyncClient(transport=httpx.MockTransport(truncated)) as client:
                deepseek = remote.model_copy(update={"llm_provider": "deepseek", "llm_model": "deepseek-flash"})
                with pytest.raises(AppError) as error:
                    await preview_understanding(session, deepseek, entry_id, request, client=client)
                assert error.value.error_code == "understanding_failed"
            calls = 0
            async def timed_out(_request):
                nonlocal calls
                calls += 1
                raise httpx.ReadTimeout('unknown outcome')
            budget = ProviderBudget(enabled=True, provider_call_limit=3, llm_output_limit=1024)
            async with httpx.AsyncClient(transport=httpx.MockTransport(timed_out)) as client:
                with provider_budget_scope(budget):
                    with pytest.raises(AppError) as error:
                        await preview_understanding(session, remote, entry_id, request, client=client)
                    assert error.value.error_code == 'understanding_failed'
                    with pytest.raises(ProviderBudgetExceeded):
                        await preview_understanding(session, remote, entry_id, request, client=client)
            assert calls == 1 and budget.snapshot().stopped
            guarded = remote.model_copy(update={'provider_budget_enabled': True})
            calls = 0
            async def guarded_response(_request):
                nonlocal calls
                calls += 1
                return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'content': '候选', 'quote': '原文'}, ensure_ascii=False)}}], 'usage': {'prompt_tokens': 5, 'completion_tokens': 2, 'total_tokens': 7}})
            async with httpx.AsyncClient(transport=httpx.MockTransport(guarded_response)) as client:
                for scope in (None, ProviderBudget(enabled=False)):
                    with provider_budget_scope(scope), pytest.raises(ProviderBudgetExceeded):
                        await preview_understanding(session, guarded, entry_id, request, client=client)
                assert calls == 0
                budget = ProviderBudget(enabled=True, provider_call_limit=3, llm_output_limit=1024)
                with provider_budget_scope(budget):
                    result = await preview_understanding(session, guarded, entry_id, request, client=client)
                assert result['mode'] == 'model'
                assert budget.snapshot().llm_output_actual == 2 and not budget.snapshot().stopped
            async def missing_usage(_request):
                return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}]})
            budget = ProviderBudget(enabled=True, provider_call_limit=3, llm_output_limit=1024)
            async with httpx.AsyncClient(transport=httpx.MockTransport(missing_usage)) as client:
                with provider_budget_scope(budget), pytest.raises(AppError):
                    await preview_understanding(session, guarded, entry_id, request, client=client)
            assert budget.snapshot().stopped
            overrun_calls = []
            async def excessive_usage(_request):
                overrun_calls.append(1)
                return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '{}'}}],
                    'usage': {'prompt_tokens': 5, 'completion_tokens': 1025, 'total_tokens': 1030}})
            budget = ProviderBudget(enabled=True, provider_call_limit=3, llm_output_limit=3072)
            async with httpx.AsyncClient(transport=httpx.MockTransport(excessive_usage)) as client:
                with provider_budget_scope(budget):
                    with pytest.raises(AppError):
                        await preview_understanding(session, guarded, entry_id, request, client=client)
                    with pytest.raises(ProviderBudgetExceeded):
                        await preview_understanding(session, guarded, entry_id, request, client=client)
            assert budget.snapshot().stopped and len(overrun_calls) == 1
            async def changed_during_request(_request):
                from sqlalchemy import update
                other_engine, other_session = await open_test_session(str(tmp_path / 'preview.db'))
                try:
                    await other_session.execute(update(KnowledgeEntry).where(KnowledgeEntry.id == entry_id).values(lock_version=version + 1))
                    await other_session.commit()
                finally:
                    await other_session.close()
                    await other_engine.dispose()
                return await valid_quote(_request)
            async with httpx.AsyncClient(transport=httpx.MockTransport(changed_during_request)) as client:
                with pytest.raises(AppError) as changed:
                    await preview_understanding(session, remote, entry_id, request, client=client)
                assert changed.value.error_code == 'knowledge_version_conflict'
            with pytest.raises(AppError) as disabled:
                await preview_understanding(session, Settings(knowledge_understanding_enabled=False), entry_id, request)
            assert disabled.value.error_code == 'understanding_disabled'
            with pytest.raises(AppError) as stale:
                await preview_understanding(session, settings, entry_id, PreviewRequest(expected_version=version, draft_revision_id='draft'))
            assert stale.value.error_code == 'knowledge_version_conflict'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_preview_rejects_cross_source_evidence_and_missing_blocks(tmp_path):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'cross-source.db'))
        try:
            session.add_all([SourceDocument(id='doc', name='one'), SourceDocument(id='other', name='two')])
            session.add_all([
                SourceDocumentVersion(id='v1', document_id='doc', sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'),
                SourceDocumentVersion(id='v2', document_id='other', sha256='b'*64, storage_path='y', original_filename='y', mime_type='text/plain'),
            ])
            entry = KnowledgeEntry(title='x', category='x', content='原文', source='x')
            session.add(entry)
            await session.flush()
            digest = hashlib.sha256('原文'.encode()).hexdigest()
            session.add(KnowledgeRevision(id='r', knowledge_entry_id=entry.id, title='x', category='x', content='原文', source='x', source_document_version_id='v1', section_path='x', content_hash=digest))
            entry.draft_revision_id = 'r'
            await session.commit()
            request = PreviewRequest(expected_version=entry.lock_version, draft_revision_id='r')
            settings = Settings(knowledge_understanding_enabled=True, llm_provider='stub')
            with pytest.raises(AppError) as missing:
                await preview_understanding(session, settings, entry.id, request)
            assert missing.value.error_code == 'understanding_source_ambiguous'
            session.add(DocumentBlock(id='b', document_version_id='v2', block_index=1, content='原文', content_hash=digest))
            session.add(RevisionEvidence(id='e', revision_id='r', document_block_id='b', quote='原文'))
            await session.commit()
            with pytest.raises(AppError) as cross:
                await preview_understanding(session, settings, entry.id, request)
            assert cross.value.error_code == 'understanding_source_invalid'
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_preview_uses_evidenced_original_for_merged_draft_and_rechecks_evidence(tmp_path):
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import async_sessionmaker

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'merged.db'))
        other = async_sessionmaker(engine, expire_on_commit=False)()
        try:
            session.add(SourceDocument(id='doc', name='synthetic'))
            session.add(SourceDocumentVersion(id='v', document_id='doc', sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain'))
            entry = KnowledgeEntry(title='x', category='x', content='人工合并', source='x')
            session.add(entry)
            await session.flush()
            entry_id = entry.id
            digest = hashlib.sha256('来源原文'.encode()).hexdigest()
            session.add_all([
                KnowledgeRevision(id='original', knowledge_entry_id=entry_id, title='x', category='x', content='来源原文', source='x', source_document_version_id='v', section_path='one', content_hash=digest),
                KnowledgeRevision(id='merged', knowledge_entry_id=entry_id, title='x', category='x', content='人工合并', source='x', source_document_version_id='v', section_path='one', content_hash=hashlib.sha256('人工合并'.encode()).hexdigest()),
                DocumentBlock(id='b', document_version_id='v', block_index=1, content='来源原文', content_hash=digest),
                RevisionEvidence(id='e', revision_id='original', document_block_id='b', quote='原文'),
            ])
            entry.draft_revision_id = 'merged'
            await session.commit()
            request = PreviewRequest(expected_version=entry.lock_version, draft_revision_id='merged')
            result = await preview_understanding(session, Settings(knowledge_understanding_enabled=True, llm_provider='stub'), entry_id, request)
            assert result['source_text'] == '来源原文'

            async def change_evidence(_request):
                # The source transaction has ended before the network request.
                await other.execute(update(DocumentBlock).where(DocumentBlock.id == 'b').values(locator_json='{"changed": true}'))
                await other.commit()
                return httpx.Response(200, json={'choices': [{'message': {'content': json.dumps({'content': '候选', 'quote': '原文'}, ensure_ascii=False)}}]})
            remote = Settings(knowledge_understanding_enabled=True, llm_provider='openai', llm_api_key='test', llm_base_url='https://example.invalid/v1', llm_model='test')
            async with httpx.AsyncClient(transport=httpx.MockTransport(change_evidence)) as client:
                with pytest.raises(AppError) as exc:
                    await preview_understanding(session, remote, entry_id, request, client=client)
                assert exc.value.error_code == 'understanding_source_changed'
        finally:
            await other.close()
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_preview_endpoint_requires_admin_token(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.auth import create_admin_token
    from app.api.knowledge import router
    from app.core.deps import get_app_settings, get_db_session
    from app.core.exceptions import register_exception_handlers

    app = FastAPI()
    app.include_router(router, prefix='/api/knowledge')
    register_exception_handlers(app)
    settings = Settings(knowledge_understanding_enabled=True, llm_provider='stub', admin_token_secret='test-understanding-secret')
    app.dependency_overrides[get_app_settings] = lambda: settings
    async def database():
        engine, session = await open_test_session(str(tmp_path / 'auth.db'))
        try:
            yield session
        finally:
            await session.close()
            await engine.dispose()
    app.dependency_overrides[get_db_session] = database
    with TestClient(app) as client:
        body = {'expected_version': 1, 'draft_revision_id': 'draft'}
        assert client.post('/api/knowledge/1/understanding-preview', json=body).status_code == 401
        token = create_admin_token(settings.admin_token_secret)
        assert client.post('/api/knowledge/1/understanding-preview', json=body, headers={'Authorization': f'Bearer {token}'}).status_code == 404
