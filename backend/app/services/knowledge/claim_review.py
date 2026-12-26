"""Internal review receipts. No public write API.

The caller must authenticate a real reviewer, independently assess entailment,
and supply the decision. These checks establish identity and provenance, not
whether a quote really supports the submitted value or condition.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeEntry
from app.core.config import Settings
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


async def _record_claim_review_in_transaction(
    session: AsyncSession, *, reviewer_id: str, request: ClaimReviewRequest,
    confirmed_by_human: bool,
) -> str:
    """Internal insert/validation for synthetic tests and the locked writer.

    This helper does not authenticate or lock. Never expose it as a write route.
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


def _authenticate_reviewer(settings: Settings, reviewer_id: str, reviewer_key: str) -> None:
    """Separate, explicitly provisioned reviewer credentials; admin token is not enough."""
    try:
        credentials = json.loads(settings.claim_review_reviewer_key_sha256_json)
    except (ValueError, TypeError) as exc:
        raise RuntimeError("invalid claim reviewer credential configuration") from exc
    if not isinstance(credentials, dict) or any(
        not isinstance(name, str) or not name.strip() or not isinstance(key, str)
        or len(key) != 64 or any(char not in "0123456789abcdef" for char in key)
        for name, key in credentials.items()
    ):
        raise RuntimeError("invalid claim reviewer credential configuration")
    expected = credentials.get(reviewer_id, "0" * 64)
    # Equal work for missing reviewer; do not reveal whether a name is provisioned.
    if not reviewer_id or len(reviewer_key) < 32 or reviewer_id not in credentials or not hmac.compare_digest(
        hashlib.sha256(reviewer_key.encode()).hexdigest(), expected,
    ):
        raise PermissionError("claim reviewer authorization failed")


async def record_claim_review(
    session: AsyncSession, settings: Settings, *, reviewer_id: str, reviewer_key: str,
    request: ClaimReviewRequest, confirmed_by_human: bool,
) -> str:
    """Experimental authenticated writer; PostgreSQL READ COMMITTED only.

    Must be called with a clean session and private reviewer credentials, not
    merely a shared admin token. No HTTP write route exists.
    The reviewer, not the program, judges whether the complete claim is true.
    """
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise RuntimeError("claim review requires a clean session")
    _authenticate_reviewer(settings, reviewer_id, reviewer_key)
    if not confirmed_by_human:
        raise ValueError("explicit human confirmation required")
    try:
        connection = await session.connection()
        if connection.dialect.name != "postgresql" or await connection.get_isolation_level() != "READ COMMITTED":
            raise RuntimeError("claim review requires PostgreSQL READ COMMITTED")
        # Find the owner for lock ordering, then re-read it under the lock. The
        # parent entry lock fences revisions/draft changes while we review.
        owner_id = await session.scalar(select(KnowledgeRevision.knowledge_entry_id).where(
            KnowledgeRevision.id == request.revision_id))
        if owner_id is None:
            raise ValueError("revision does not exist")
        entry_ids = sorted({owner_id, request.subject_entry_id})
        locked_entries = (await session.scalars(select(KnowledgeEntry.id).where(
            KnowledgeEntry.id.in_(entry_ids)).order_by(KnowledgeEntry.id).with_for_update())).all()
        if locked_entries != entry_ids:
            raise ValueError("subject or owner entry does not exist")
        revision = await session.scalar(select(KnowledgeRevision).where(
            KnowledgeRevision.id == request.revision_id).with_for_update().execution_options(populate_existing=True))
        if revision is None or revision.knowledge_entry_id != owner_id:
            raise ValueError("revision owner changed")
        if revision.source_document_version_id:
            await session.execute(select(SourceDocumentVersion.id).where(
                SourceDocumentVersion.id == revision.source_document_version_id).with_for_update())
        await session.execute(select(DocumentBlock.id).where(
            DocumentBlock.id == request.document_block_id).with_for_update())
        await session.execute(select(RevisionEvidence.id).where(
            RevisionEvidence.revision_id == revision.id,
            RevisionEvidence.document_block_id == request.document_block_id,
        ).order_by(RevisionEvidence.id).with_for_update())
        if request.subject_entry_id != owner_id:
            await session.execute(select(RevisionSubjectLink.id).where(
                RevisionSubjectLink.revision_id == revision.id,
                RevisionSubjectLink.subject_entry_id == request.subject_entry_id,
            ).with_for_update())
        # The helper performs all provenance and live-draft checks again after
        # any lock wait and commits receipt and snapshot as a single transaction.
        return await _record_claim_review_in_transaction(
            session, reviewer_id=reviewer_id, request=request, confirmed_by_human=True,
        )
    except BaseException:
        await session.rollback()
        raise


async def visible_claim_reviews(session: AsyncSession, *, revision_id: str) -> list[ClaimReview]:
    """Read only approved, unconflicted claims on the exact live publication.

    A matching rejection vetoes the whole subject/attribute/condition, even
    when another reviewer approved it. Conflicts require independent resolution.
    This read is *not* a question parser or a generation support check.
    """
    rows = await _unconflicted_live_reviews(session, ClaimReview.revision_id == revision_id)
    return [receipt for receipt, _revision in rows]


async def visible_fact_reviews(
    session: AsyncSession, *, subject_entry_id: int, attribute: str, conditions: dict[str, str],
) -> list[tuple[ClaimReview, KnowledgeRevision]]:
    """Return a fact's unconflicted reviews and their currently published revisions."""
    return await _unconflicted_live_reviews(
        session, ClaimReview.subject_entry_id == subject_entry_id, ClaimReview.attribute == attribute,
        ClaimReview.conditions_json == json.dumps(conditions, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
    )


async def _unconflicted_live_reviews(session: AsyncSession, *filters) -> list[tuple[ClaimReview, KnowledgeRevision]]:
    rows = (await session.execute(
        select(ClaimReview, KnowledgeRevision, KnowledgeEntry, DocumentBlock, SourceDocumentVersion)
        .join(KnowledgeRevision, KnowledgeRevision.id == ClaimReview.revision_id)
        .join(KnowledgeEntry, KnowledgeEntry.id == ClaimReview.entry_id)
        .join(DocumentBlock, DocumentBlock.id == ClaimReview.document_block_id)
        .join(SourceDocumentVersion, SourceDocumentVersion.id == ClaimReview.document_version_id)
        .where(*filters, KnowledgeEntry.published_revision_id == ClaimReview.revision_id,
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
            valid.append((receipt, revision))
    grouped: dict[tuple[int, str, str], list[ClaimReview]] = {}
    for row, _revision in valid:
        grouped.setdefault((row.subject_entry_id, row.attribute, row.conditions_json), []).append(row)
    # Disagreement over either approval or value is not a fact certificate.
    safe_keys = {key for key, group in grouped.items() if all(row.decision == "approved" for row in group)
                 and len({row.value for row in group}) == 1}
    return [(row, revision) for row, revision in valid
            if (row.subject_entry_id, row.attribute, row.conditions_json) in safe_keys]
