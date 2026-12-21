import os
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.exceptions import AppError
from app.schemas.knowledge_workspace import ParsedSection
from app.services.knowledge.ocr import parse_pdf_with_optional_ocr
from app.services.knowledge.parsers import BaseDocumentParser


class FakePDFParser(BaseDocumentParser):
    def parse(self, path: Path):
        if path.name != 'output.pdf':
            raise AppError('needs OCR', error_code='needs_ocr', status_code=422)
        assert path.read_text() == 'recognized'
        return [ParsedSection(title='页', content='识别内容', page_start=1, page_end=1, section_path='第 1 页')]


def test_ocr_is_disabled_by_default_and_does_not_run(tmp_path):
    source = tmp_path / 'source.pdf'
    source.write_text('synthetic')
    with pytest.raises(AppError) as exc:
        parse_pdf_with_optional_ocr(FakePDFParser(), source, Settings())
    assert exc.value.error_code == 'needs_ocr'


@pytest.mark.skipif(os.name != 'posix', reason='OCR subprocess isolation is POSIX only')
def test_ocr_success_marks_sections_and_failure_is_not_a_draft(tmp_path):
    source = tmp_path / 'source.pdf'
    source.write_text('synthetic')
    runner = tmp_path / 'fake-ocr'
    runner.write_text('#!/bin/sh\nfor last; do :; done\nprintf recognized > "$last"\n', encoding='utf-8')
    runner.chmod(0o755)
    settings = Settings(knowledge_ocr_enabled=True, knowledge_ocr_executable=str(runner))
    sections = parse_pdf_with_optional_ocr(FakePDFParser(), source, settings)
    assert sections[0].content == '识别内容'
    assert sections[0].extraction_method == 'ocr_mixed'
    assert source.read_text() == 'synthetic'
    runner.write_text('#!/bin/sh\nexit 1\n', encoding='utf-8')
    with pytest.raises(AppError) as exc:
        parse_pdf_with_optional_ocr(FakePDFParser(), source, settings)
    assert exc.value.error_code == 'ocr_failed'


@pytest.mark.skipif(os.name != 'posix', reason='OCR subprocess isolation is POSIX only')
def test_ocr_timeout_is_reported(tmp_path):
    source = tmp_path / 'source.pdf'
    source.write_text('synthetic')
    runner = tmp_path / 'slow-ocr'
    runner.write_text('#!/bin/sh\nsleep 20\n', encoding='utf-8')
    runner.chmod(0o755)
    settings = Settings(knowledge_ocr_enabled=True, knowledge_ocr_executable=str(runner), knowledge_ocr_timeout_seconds=1)
    with pytest.raises(AppError) as exc:
        parse_pdf_with_optional_ocr(FakePDFParser(), source, settings)
    assert exc.value.error_code == 'ocr_timeout'


@pytest.mark.parametrize('failure', ['ocr_unavailable', 'ocr_busy', 'ocr_timeout', 'ocr_failed'])
def test_ocr_failure_import_persistence_and_api(tmp_path, monkeypatch, failure):
    import asyncio
    import subprocess
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.auth import create_admin_token
    from app.api.knowledge_imports import router
    from app.core.config import get_settings
    from app.core.deps import get_app_settings, get_db_session
    from app.models.knowledge_workspace import ImportBatch, ImportJob, SourceDocumentVersion
    from app.services.knowledge import imports, ocr
    from app.services.knowledge.imports import KnowledgeImportService
    from app.tests.async_db import open_test_session
    from app.tests.test_knowledge_imports import _upload

    marker = 'PRIVATE_OCR_DIAGNOSTIC'
    executable = tmp_path / 'ocr'
    executable.write_text('synthetic')
    executable.chmod(0o755)
    settings = Settings(knowledge_upload_dir=str(tmp_path / 'files'), knowledge_ocr_enabled=True,
                        knowledge_ocr_executable=str(tmp_path / 'missing' if failure == 'ocr_unavailable' else executable))
    db_path = str(tmp_path / 'ocr.db')
    monkeypatch.setattr(imports, 'parser_for_path', lambda *args, **kwargs: FakePDFParser())
    if failure == 'ocr_busy':
        class BusyLock:
            def acquire(self, **kwargs):
                return False
        monkeypatch.setattr(ocr, '_OCR_LOCK', BusyLock())
    if failure in ('ocr_timeout', 'ocr_failed'):
        class FakeProcess:
            pid = 987654
            def wait(self, timeout=None):
                if failure == 'ocr_timeout' and timeout is not None:
                    raise subprocess.TimeoutExpired(marker, timeout)
                return 1
        monkeypatch.setattr(ocr.subprocess, 'Popen', lambda *args, **kwargs: FakeProcess())
        monkeypatch.setattr(ocr.os, 'killpg', lambda *args: None)

    async def run():
        engine, session = await open_test_session(db_path)
        try:
            service = KnowledgeImportService(session, settings)
            batch = await service.create_import([_upload('scan.pdf', b'%PDF-synthetic')], idempotency_key='ocr')
            await service.run_import(batch.jobs[0].id)
            job = await session.get(ImportJob, batch.jobs[0].id)
            version = await session.get(SourceDocumentVersion, job.document_version_id)
            stored_batch = await session.get(ImportBatch, batch.id)
            for error in (job.error, version.parse_error, stored_batch.error):
                assert error.startswith(failure + ':') and marker not in error
            assert job.state == 'failed' and version.parse_status == 'failed'
            return batch.id
        finally:
            await session.close()
            await engine.dispose()

    batch_id = asyncio.run(run())
    app = FastAPI()
    app.include_router(router, prefix='/api/knowledge-imports')
    async def override_session():
        engine, session = await open_test_session(db_path)
        try:
            yield session
        finally:
            await session.close()
            await engine.dispose()
    app.dependency_overrides[get_db_session] = override_session
    app.dependency_overrides[get_app_settings] = lambda: settings
    headers = {'Authorization': f'Bearer {create_admin_token(get_settings().admin_token_secret)}'}
    response = TestClient(app).get(f'/api/knowledge-imports/{batch_id}', headers=headers)
    assert response.status_code == 200 and marker not in response.text
    assert response.json()['jobs'][0]['error'].startswith(failure + ':')
    assert response.json()['error'].startswith(failure + ':')
