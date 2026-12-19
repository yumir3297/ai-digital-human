import asyncio
import hashlib

import pytest

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, KnowledgeRevision, RevisionEvidence, RevisionSubjectLink, SourceDocument, SourceDocumentVersion
from app.services.knowledge.related_evidence import _read_related_snapshot
from app.tests.async_db import open_test_session


@pytest.mark.parametrize('condition', ['valid', 'draft', 'withdrawn', 'missing', 'bad_hash', 'bad_quote', 'blank_quote', 'mixed_evidence', 'wrong_version', 'unparsed', 'subject_unpublished'])
def test_related_lookup_requires_published_entries_and_complete_evidence(tmp_path, condition):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'related.db'))
        try:
            session.add(SourceDocument(id='doc', name='synthetic'))
            session.add(SourceDocumentVersion(id='version', document_id='doc', sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain', parse_status='failed' if condition == 'unparsed' else 'succeeded'))
            session.add(SourceDocumentVersion(id='other', document_id='doc', sha256='b'*64, storage_path='y', original_filename='y', mime_type='text/plain', parse_status='succeeded'))
            subject = KnowledgeEntry(title='subject', category='x', content='x', source='x')
            owner = KnowledgeEntry(title='owner', category='x', content='x', source='x')
            session.add_all([subject, owner])
            await session.flush()
            subject_revision = KnowledgeRevision(id='subject-rev', knowledge_entry_id=subject.id, title='subject', category='x', content='x', source='x')
            revision = KnowledgeRevision(id='related-rev', knowledge_entry_id=owner.id, title='owner', category='x', content='人工候选', source='x', source_document_version_id='other' if condition == 'wrong_version' else 'version')
            session.add_all([subject_revision, revision])
            await session.flush()
            subject.published_revision_id = None if condition == 'subject_unpublished' else subject_revision.id
            owner.published_revision_id = None if condition == 'draft' else revision.id
            if condition == 'withdrawn':
                from datetime import UTC, datetime
                owner.withdrawn_at = datetime.now(UTC)
            source = '原始 来源'
            digest = hashlib.sha256(source.encode()).hexdigest()
            session.add(RevisionSubjectLink(id='subject-link', revision_id=revision.id, subject_entry_id=subject.id))
            if condition != 'missing':
                session.add(DocumentBlock(id='block', document_version_id='version', block_index=1, content=source, content_hash='0'*64 if condition == 'bad_hash' else digest))
                session.add(RevisionEvidence(id='evidence', revision_id=revision.id, document_block_id='block', quote='不存在' if condition == 'bad_quote' else ' ' if condition == 'blank_quote' else '来源'))
                if condition == 'mixed_evidence':
                    session.add(DocumentBlock(id='bad-block', document_version_id='version', block_index=2, content=source, content_hash='0'*64))
                    session.add(RevisionEvidence(id='bad-evidence', revision_id=revision.id, document_block_id='bad-block', quote='来源'))
            await session.commit()
            owner_id = owner.id
            result = [item[0] for item in await _read_related_snapshot(session, subject.id)]
            assert result == ([{'revision_id': 'related-rev', 'entry_id': owner_id, 'content': '人工候选', 'evidence_ids': ['evidence']}] if condition == 'valid' else [])
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_related_snapshot_fingerprint_detects_replaced_subject_link(tmp_path):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / 'link.db'))
        try:
            session.add(SourceDocument(id='doc', name='synthetic'))
            session.add(SourceDocumentVersion(id='version', document_id='doc', sha256='a'*64, storage_path='x', original_filename='x', mime_type='text/plain', parse_status='succeeded'))
            subject = KnowledgeEntry(title='subject', category='x', content='x', source='x')
            owner = KnowledgeEntry(title='owner', category='x', content='x', source='x')
            session.add_all([subject, owner])
            await session.flush()
            session.add_all([
                KnowledgeRevision(id='s', knowledge_entry_id=subject.id, title='s', category='x', content='x', source='x'),
                KnowledgeRevision(id='r', knowledge_entry_id=owner.id, title='r', category='x', content='x', source='x', source_document_version_id='version'),
                DocumentBlock(id='block', document_version_id='version', block_index=1, content='来源', content_hash=hashlib.sha256('来源'.encode()).hexdigest()),
                RevisionEvidence(id='evidence', revision_id='r', document_block_id='block', quote='来源'),
                RevisionSubjectLink(id='old-link', revision_id='r', subject_entry_id=subject.id),
            ])
            await session.flush()
            subject.published_revision_id, owner.published_revision_id = 's', 'r'
            await session.commit()
            first = await _read_related_snapshot(session, subject.id)
            old = await session.get(RevisionSubjectLink, 'old-link')
            await session.delete(old)
            await session.flush()
            session.add(RevisionSubjectLink(id='new-link', revision_id='r', subject_entry_id=subject.id))
            await session.commit()
            second = await _read_related_snapshot(session, subject.id)
            assert first[0][0] == second[0][0]
            assert first != second
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())
