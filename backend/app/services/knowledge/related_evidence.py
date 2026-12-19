"""Experimental read-only related-revision lookup; not connected to RAG or HTTP."""
from __future__ import annotations

import hashlib

from sqlalchemy import String, cast, literal, literal_column, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, KnowledgeRevision, RevisionEvidence, RevisionSubjectLink, SourceDocumentVersion


async def published_related_revisions(session: AsyncSession, subject_id: int) -> list[dict]:
    """Return only explicitly linked, published revisions with verifiable evidence.

    This is an internal prototype, not an authorization or delivery boundary.
    A concurrent commit after the second snapshot can make the result stale even
    before this function returns. Fresh validation alone cannot eliminate the
    subsequent delivery gap; do not connect this prototype to RAG or HTTP.
    """
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise RuntimeError('related lookup requires a clean session')
    try:
        connection = await session.connection()
        if connection.dialect.name != 'postgresql':
            raise RuntimeError('related lookup requires PostgreSQL snapshot isolation')
        await session.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        first = await _read_related_snapshot(session, subject_id)
        await session.rollback()
        await session.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        second = await _read_related_snapshot(session, subject_id)
        await session.rollback()
        return [item[0] for item in second] if first == second else []
    except BaseException:
        await session.rollback()
        raise


async def _read_related_snapshot(session: AsyncSession, subject_id: int) -> list:
    subject = await session.get(KnowledgeEntry, subject_id, populate_existing=True)
    if subject is None or subject.withdrawn_at is not None or not subject.published_revision_id:
        return []
    subject_revision = await session.get(KnowledgeRevision, subject.published_revision_id, populate_existing=True)
    if subject_revision is None or subject_revision.knowledge_entry_id != subject_id:
        return []
    # Tuple transaction IDs are only a short-lived comparison aid, not durable
    # version counters. Include every row whose state contributes to eligibility.
    def generation(table):
        return (cast(literal_column(f'{table}.xmin'), String)
                if session.get_bind().dialect.name == 'postgresql' else literal(''))

    subject_generations = (await session.execute(
        select(generation('knowledge_entries'), generation('knowledge_revisions'))
        .select_from(KnowledgeEntry)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeEntry.published_revision_id)
        .where(KnowledgeEntry.id == subject_id)
    )).one()
    rows = (await session.execute(
        select(KnowledgeRevision, DocumentBlock, RevisionEvidence, SourceDocumentVersion, RevisionSubjectLink,
               generation('knowledge_entries'), generation('knowledge_revisions'),
               generation('knowledge_document_blocks'), generation('knowledge_revision_evidence'),
               generation('source_document_versions'), generation('knowledge_revision_subject_links'))
        .join(KnowledgeEntry, KnowledgeEntry.published_revision_id == KnowledgeRevision.id)
        .join(RevisionSubjectLink, RevisionSubjectLink.revision_id == KnowledgeRevision.id)
        .join(RevisionEvidence, RevisionEvidence.revision_id == KnowledgeRevision.id)
        .join(DocumentBlock, DocumentBlock.id == RevisionEvidence.document_block_id)
        .join(SourceDocumentVersion, SourceDocumentVersion.id == DocumentBlock.document_version_id)
        .where(RevisionSubjectLink.subject_entry_id == subject_id,
               KnowledgeEntry.id == KnowledgeRevision.knowledge_entry_id,
               KnowledgeEntry.withdrawn_at.is_(None))
        .execution_options(populate_existing=True)
    )).all()
    # A revision with an additional missing or invalid link must not leak a
    # valid-looking subset. Count links separately, including dangling links.
    result = []
    grouped: dict[str, list] = {}
    for revision, block, link, version, subject_link, *generations in rows:
        grouped.setdefault(revision.id, []).append((revision, block, link, version, subject_link, tuple(generations)))
    for revision_id, evidence in grouped.items():
        links = (await session.scalars(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == revision_id))).all()
        if len(links) != len(evidence):
            continue
        valid = True
        for revision, block, link, version, subject_link, generation in evidence:
            digest = hashlib.sha256(block.content.encode('utf-8')).hexdigest()
            if (version.parse_status != 'succeeded' or revision.source_document_version_id != version.id
                    or block.content_hash != digest or not link.quote or not link.quote.strip()
                    or link.quote not in block.content):
                valid = False
                break
        if valid:
            revision = evidence[0][0]
            payload = {'revision_id': revision.id, 'entry_id': revision.knowledge_entry_id,
                       'content': revision.content, 'evidence_ids': sorted(item[2].id for item in evidence)}
            fingerprint = sorted((subject_link.id, generation, block.id, block.document_version_id, block.content, block.content_hash,
                                  block.locator_json or '', link.id, link.quote, version.id, version.sha256)
                                 for _, block, link, version, subject_link, generation in evidence)
            result.append((payload, (subject.published_revision_id, tuple(subject_generations), fingerprint)))
    return sorted(result, key=lambda item: item[0]['revision_id'])
