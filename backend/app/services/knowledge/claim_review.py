"""Internal review receipts only. No public write API and no production QA gate.

The caller must authenticate a real reviewer, independently assess entailment,
and supply the decision. These checks establish identity and provenance, not
whether a quote really supports the submitted value or condition.
"""

from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import (
    ClaimReview, DocumentBlock, KnowledgeRevision, RevisionEvidence, RevisionSubjectLink,
    SourceDocumentVersion,
)


class ClaimReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision_id: str = Field(min_length=1, max_length=36)
    subject_entry_id: int = Field(gt=0)
    attribute: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=500)
    conditions: dict[str, str]
    document_block_id: str = Field(min_length=1, max_length=36)
    quote: str = Field(min_length=1, max_length=800)
    decision: str = Field(pattern="^(approved|rejected)$")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def record_claim_review(
    session: AsyncSession, *, reviewer_id: str, request: ClaimReviewRequest,
    confirmed_by_human: bool,
) -> str:
    """Persist a draft-only review receipt; never infer approval from a quote.

    This is an internal primitive, not an authenticated endpoint. Callers must
    enforce reviewer identity and entitlement before use. The transaction is
    committed only after current best-effort provenance checks pass. This
    experimental API does not guarantee an atomic review snapshot under
    concurrent publication; do not wire it to a production approval endpoint.
    """
    reviewer_id = reviewer_id.strip()
    if not confirmed_by_human or not reviewer_id or len(reviewer_id) > 120:
        raise ValueError("an authenticated human reviewer is required")
    if not all(k.strip() and v.strip() and len(k) <= 120 and len(v) <= 500
               for k, v in request.conditions.items()):
        raise ValueError("conditions must have nonempty bounded keys and values")
    revision = await session.get(KnowledgeRevision, request.revision_id, populate_existing=True)
    if revision is None:
        raise ValueError("revision does not exist")
    entry = await session.get(KnowledgeEntry, revision.knowledge_entry_id, populate_existing=True)
    if entry is None or entry.withdrawn_at is not None or entry.draft_revision_id != revision.id:
        raise ValueError("review requires the active, non-withdrawn draft")
    if request.subject_entry_id != entry.id:
        subject_link = await session.scalar(select(RevisionSubjectLink.id).where(
            RevisionSubjectLink.revision_id == revision.id,
            RevisionSubjectLink.subject_entry_id == request.subject_entry_id,
        ))
        if subject_link is None:
            raise ValueError("subject is not related to this revision")
        subject = await session.get(KnowledgeEntry, request.subject_entry_id, populate_existing=True)
        if subject is None or subject.withdrawn_at is not None or not subject.published_revision_id:
            raise ValueError("related subject is not currently published")
        subject_revision_id = subject.published_revision_id
    else:
        subject_revision_id = revision.id
    block = await session.get(DocumentBlock, request.document_block_id, populate_existing=True)
    source = await session.get(SourceDocumentVersion, revision.source_document_version_id, populate_existing=True) if revision.source_document_version_id else None
    evidence_quotes = await session.scalars(select(RevisionEvidence.quote).where(
        RevisionEvidence.revision_id == revision.id,
        RevisionEvidence.document_block_id == request.document_block_id,
    ))
    if (block is None or source is None or not any(
            quote and request.quote in quote for quote in evidence_quotes)
            or block.document_version_id != source.id
            or block.content_hash != _digest(block.content)
            or request.quote not in block.content):
        raise ValueError("literal evidence does not match its linked source snapshot")
    receipt = ClaimReview(
        id=str(uuid4()), entry_id=entry.id, revision_id=revision.id,
        subject_entry_id=request.subject_entry_id, subject_revision_id=subject_revision_id,
        attribute=request.attribute,
        value=request.value,
        conditions_json=json.dumps(request.conditions, ensure_ascii=False,
                                   sort_keys=True, separators=(",", ":")),
        quote=request.quote, document_block_id=block.id,
        document_version_id=source.id, block_content_sha256=block.content_hash,
        revision_content_sha256=_digest(revision.content), source_sha256=source.sha256,
        reviewer_id=reviewer_id, decision=request.decision,
    )
    session.add(receipt)
    await session.commit()
    return receipt.id


async def visible_claim_reviews(session: AsyncSession, *, revision_id: str) -> list[ClaimReview]:
    """Read only approved, unconflicted claims on the exact live publication.

    A matching rejection vetoes the whole subject/attribute/condition, even
    when another reviewer approved it. Conflicts require independent resolution.
    This read is *not* a question parser or a generation support check.
    """
    rows = (await session.execute(
        select(ClaimReview, KnowledgeRevision, KnowledgeEntry, DocumentBlock, SourceDocumentVersion)
        .join(KnowledgeRevision, KnowledgeRevision.id == ClaimReview.revision_id)
        .join(KnowledgeEntry, KnowledgeEntry.id == ClaimReview.entry_id)
        .join(DocumentBlock, DocumentBlock.id == ClaimReview.document_block_id)
        .join(SourceDocumentVersion, SourceDocumentVersion.id == ClaimReview.document_version_id)
        .where(ClaimReview.revision_id == revision_id,
               KnowledgeEntry.published_revision_id == revision_id,
               KnowledgeEntry.withdrawn_at.is_(None))
        .execution_options(populate_existing=True)
    )).all()
    valid = []
    for receipt, revision, entry, block, source in rows:
        if (revision.knowledge_entry_id != entry.id or receipt.document_version_id != block.document_version_id
                or revision.source_document_version_id != source.id
                or block.content_hash != _digest(block.content)
                or receipt.block_content_sha256 != block.content_hash
                or receipt.revision_content_sha256 != _digest(revision.content)
                or receipt.source_sha256 != source.sha256
                or not receipt.quote or receipt.quote not in block.content):
            continue
        evidence_quotes = await session.scalars(select(RevisionEvidence.quote).where(
            RevisionEvidence.revision_id == revision.id,
            RevisionEvidence.document_block_id == block.id,
        ))
        subject_valid = receipt.subject_entry_id == entry.id and receipt.subject_revision_id == revision.id
        if not subject_valid:
            subject_valid = await session.scalar(select(RevisionSubjectLink.id).join(
                KnowledgeEntry, KnowledgeEntry.id == RevisionSubjectLink.subject_entry_id,
            ).where(RevisionSubjectLink.revision_id == revision.id,
                    RevisionSubjectLink.subject_entry_id == receipt.subject_entry_id,
                    KnowledgeEntry.withdrawn_at.is_(None),
                    KnowledgeEntry.published_revision_id == receipt.subject_revision_id)) is not None
        if subject_valid and any(quote and receipt.quote in quote for quote in evidence_quotes):
            valid.append(receipt)
    grouped: dict[tuple[int, str, str], list[ClaimReview]] = {}
    for row in valid:
        grouped.setdefault((row.subject_entry_id, row.attribute, row.conditions_json), []).append(row)
    # Disagreement over either approval or value is not a fact certificate.
    safe_keys = {key for key, group in grouped.items() if all(row.decision == "approved" for row in group)
                 and len({row.value for row in group}) == 1}
    return [row for row in valid if row.decision == "approved" and
            (row.subject_entry_id, row.attribute, row.conditions_json) in safe_keys]
