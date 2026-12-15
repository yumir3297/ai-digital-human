"""Offline preflight for guide drafts; this does not publish or serve content.

Review attestations are input data, not authentication. A trusted workflow must
authenticate reviewers and protect the package before any production use.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.guide_package import GuidePackageReviewRecord
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FactBinding(StrictModel):
    fact_id: str = Field(min_length=1, max_length=100)
    claim: str = Field(min_length=1, max_length=1000)
    entry_id: int = Field(gt=0)
    revision_id: str = Field(min_length=1, max_length=36)
    chunk_id: str = Field(min_length=1, max_length=120)
    source_ref: str = Field(min_length=1, max_length=255)
    evidence_quote: str = Field(min_length=1, max_length=2000)
    valid_until: datetime | None = None


class Review(StrictModel):
    reviewer: str = Field(min_length=1, max_length=100)
    reviewed_at: datetime
    decision: Literal["approved", "rejected", "revoked"]
    binding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReviewedFact(StrictModel):
    binding: FactBinding
    review: Review


class EvidenceConflict(StrictModel):
    """Human-recorded unresolved conflict; absence does not prove consistency."""

    fact_id: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=1000)


class GuidePackage(StrictModel):
    package_id: str = Field(min_length=1, max_length=100)
    facts: list[ReviewedFact] = Field(min_length=1, max_length=100)
    unresolved_conflicts: list[EvidenceConflict] = Field(default_factory=list, max_length=100)


def binding_digest(binding: FactBinding) -> str:
    payload = json.dumps(binding.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def review_record_digest(
    *,
    package_id: str,
    fact_id: str,
    binding_sha256: str,
    reviewer: str,
    decision: str,
    reviewed_at: datetime,
    previous_record_hash: str | None,
) -> str:
    payload = json.dumps(
        {
            "package_id": package_id,
            "fact_id": fact_id,
            "binding_sha256": binding_sha256,
            "reviewer": reviewer,
            "decision": decision,
            "reviewed_at": _canonical_datetime(reviewed_at),
            "previous_record_hash": previous_record_hash,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _canonical_datetime(value: datetime) -> str:
    """Make the audit digest stable on SQLite, which may drop tzinfo."""
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


async def append_review_record(
    session: AsyncSession,
    *,
    package_id: str,
    fact: ReviewedFact,
) -> GuidePackageReviewRecord:
    """Append a review record; callers must commit in the protected workflow.

    This deliberately has no edit/delete operation. Production DB credentials
    should also deny UPDATE/DELETE on this table to the request worker.
    """
    records = (await session.execute(
        select(GuidePackageReviewRecord)
        .where(GuidePackageReviewRecord.package_id == package_id)
    )).scalars().all()
    errors, previous = _validate_chain(records)
    if errors:
        raise ValueError("Cannot append to an invalid review chain")
    binding = fact.binding
    review = fact.review
    record_hash = review_record_digest(
        package_id=package_id,
        fact_id=binding.fact_id,
        binding_sha256=binding_digest(binding),
        reviewer=review.reviewer,
        decision=review.decision,
        reviewed_at=review.reviewed_at,
        previous_record_hash=previous,
    )
    record = GuidePackageReviewRecord(
        record_id=str(uuid4()), package_id=package_id, fact_id=binding.fact_id,
        binding_sha256=binding_digest(binding), reviewer=review.reviewer,
        decision=review.decision, reviewed_at=review.reviewed_at,
        previous_record_hash=previous, record_hash=record_hash,
    )
    session.add(record)
    await session.flush()
    return record


async def append_conflict_record(
    session: AsyncSession, *, package_id: str, conflict: EvidenceConflict,
    reviewer: str, recorded_at: datetime,
) -> GuidePackageReviewRecord:
    """Record a conflict and its digest in the prototype chain; not an authenticated API.

    No resolution or deletion operation is provided, so a recorded conflict
    blocks the package. The caller is responsible for access control.
    """
    if not package_id.strip() or not conflict.fact_id.strip() or not conflict.description.strip() or not reviewer.strip():
        raise ValueError("package, conflict and reviewer must not be blank")
    if recorded_at.tzinfo is None or recorded_at.utcoffset() is None:
        raise ValueError("recorded_at must be timezone-aware")
    records = (await session.execute(
        select(GuidePackageReviewRecord).where(GuidePackageReviewRecord.package_id == package_id)
        .execution_options(populate_existing=True)
    )).scalars().all()
    errors, previous = _validate_chain(records)
    if errors:
        raise ValueError("Cannot append to an invalid review chain")
    payload = json.dumps(conflict.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    record_hash = review_record_digest(package_id=package_id, fact_id=conflict.fact_id,
        binding_sha256=digest, reviewer=reviewer, decision="conflict", reviewed_at=recorded_at,
        previous_record_hash=previous)
    record = GuidePackageReviewRecord(record_id=str(uuid4()), package_id=package_id,
        fact_id=conflict.fact_id, binding_sha256=digest, reviewer=reviewer, decision="conflict",
        conflict_description=conflict.description,
        reviewed_at=recorded_at, previous_record_hash=previous, record_hash=record_hash)
    session.add(record)
    await session.flush()
    return record


def _validate_chain(records: list[GuidePackageReviewRecord]) -> tuple[list[str], str | None]:
    """Follow links instead of timestamps; reject forks, gaps and cycles.

    This detects malformed chains, not a malicious rewrite or deletion of a
    valid suffix; external anchoring and serialized writers are still needed.
    """
    errors: list[str] = []
    successors: dict[str | None, GuidePackageReviewRecord] = {}
    for record in records:
        if record.decision == "conflict":
            if not record.conflict_description or not record.conflict_description.strip():
                errors.append(f"{record.record_id}: conflict description missing")
            else:
                payload = json.dumps({"fact_id": record.fact_id, "description": record.conflict_description},
                                     ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                if hashlib.sha256(payload.encode("utf-8")).hexdigest() != record.binding_sha256:
                    errors.append(f"{record.record_id}: conflict description mismatch")
        if record.previous_record_hash in successors:
            errors.append(f"{record.record_id}: review audit chain has a fork")
        successors[record.previous_record_hash] = record
    previous = None
    seen: set[str] = set()
    while previous in successors:
        record = successors[previous]
        if record.record_id in seen:
            errors.append(f"{record.record_id}: review audit chain has a cycle")
            break
        seen.add(record.record_id)
        expected = review_record_digest(
            package_id=record.package_id, fact_id=record.fact_id,
            binding_sha256=record.binding_sha256, reviewer=record.reviewer,
            decision=record.decision, reviewed_at=record.reviewed_at,
            previous_record_hash=record.previous_record_hash,
        )
        if record.previous_record_hash != previous or record.record_hash != expected:
            errors.append(f"{record.record_id}: review audit chain is invalid")
        previous = record.record_hash
    if len(seen) != len(records):
        errors.append("review audit chain has disconnected records")
    return errors, previous


async def _review_chain_errors(session: AsyncSession, package_id: str) -> list[str]:
    records = (await session.execute(
        select(GuidePackageReviewRecord)
        .where(GuidePackageReviewRecord.package_id == package_id)
    )).scalars().all()
    return _validate_chain(records)[0]


async def check_guide_package(
    session: AsyncSession,
    package: GuidePackage,
    *,
    now: datetime,
    require_protected_review: bool = False,
) -> list[str]:
    """Return failures; re-run against current DB before any eventual use.

    Exact quotation and identity checks do not establish semantic entailment;
    human reviewers must inspect whether the quoted source supports the claim.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    errors: list[str] = []
    if require_protected_review:
        audit_records = (await session.execute(
            select(GuidePackageReviewRecord)
            .where(GuidePackageReviewRecord.package_id == package.package_id)
            .execution_options(populate_existing=True)
        )).scalars().all()
        errors.extend(_validate_chain(audit_records)[0])
        if any(record.decision == "conflict" for record in audit_records):
            errors.append("package: recorded conflict requires resolution")
    else:
        audit_records = []
    ids: set[str] = set()
    # Explicitly recorded conflicts block the entire package. This is not a
    # contradiction detector and cannot replace review of other sources.
    for conflict in package.unresolved_conflicts:
        errors.append(f"{conflict.fact_id}: unresolved evidence conflict")
    for item in package.facts:
        b, r = item.binding, item.review
        prefix = b.fact_id
        if prefix in ids:
            errors.append(f"{prefix}: duplicate fact id")
        ids.add(prefix)
        if not b.claim.strip() or not b.evidence_quote.strip() or not b.source_ref.strip() or not r.reviewer.strip():
            errors.append(f"{prefix}: empty content")
        if r.decision != "approved" or r.binding_sha256 != binding_digest(b):
            errors.append(f"{prefix}: missing matching approval")
        if r.reviewed_at.tzinfo is None or r.reviewed_at.utcoffset() is None or r.reviewed_at > now:
            errors.append(f"{prefix}: invalid review time")
        if require_protected_review and not any(
            record.fact_id == b.fact_id
            and record.binding_sha256 == binding_digest(b)
            and record.reviewer == r.reviewer
            and _canonical_datetime(record.reviewed_at) == _canonical_datetime(r.reviewed_at)
            and record.decision == "approved"
            and record.revoked_at is None
            for record in audit_records
        ):
            errors.append(f"{prefix}: no active protected approval record")
        # Until an authenticated resolution workflow exists, any recorded
        # rejection or revocation blocks this fact regardless of ordering or
        # binding version. A previous approval cannot silently reinstate it.
        if require_protected_review and any(
            record.fact_id == b.fact_id and record.decision in {"rejected", "revoked"}
            for record in audit_records
        ):
            errors.append(f"{prefix}: recorded rejection or revocation requires resolution")
        if b.valid_until is not None:
            if b.valid_until.tzinfo is None or b.valid_until.utcoffset() is None or b.valid_until <= now:
                errors.append(f"{prefix}: evidence expired or invalid expiry")
        row = (await session.execute(
            select(KnowledgeEntry, KnowledgeRevision, KnowledgeChunk)
            .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeEntry.published_revision_id)
            .join(KnowledgeChunk, KnowledgeChunk.revision_id == KnowledgeRevision.id)
            .where(KnowledgeEntry.id == b.entry_id, KnowledgeEntry.withdrawn_at.is_(None),
                   KnowledgeRevision.id == b.revision_id, KnowledgeRevision.knowledge_entry_id == b.entry_id,
                   KnowledgeChunk.chunk_id == b.chunk_id, KnowledgeChunk.source_entry_id == b.entry_id)
            .execution_options(populate_existing=True)
        )).first()
        if row is None:
            errors.append(f"{prefix}: evidence is not current and published")
        else:
            _, revision, chunk = row
            if revision.source != b.source_ref or chunk.source != b.source_ref:
                errors.append(f"{prefix}: source mismatch")
            if b.evidence_quote not in chunk.content or b.evidence_quote not in revision.content:
                errors.append(f"{prefix}: quote not found in published evidence")
    return errors


async def check_guide_package_for_use(
    session: AsyncSession,
    package: GuidePackage,
    *,
    now: datetime,
    attestation=None,
    trusted_keys=None,
    current_packages=None,
) -> list[str]:
    """Fail-closed use-time check for any future guide-package consumer.

    Unlike the draft inspection helper, this path always requires a valid
    protected approval record and re-reads the current published revision,
    withdrawal state, source and quoted chunk in the same database session.
    It is intentionally not wired into tourist answers until a package
    consumer exists; callers must not substitute ``check_guide_package``.
    """
    # No registry or attestation means no authorization, never implicit trust.
    # Imports stay local to avoid a cycle with the signed package schema.
    from app.services.knowledge.guide_package_attestation import package_digest, verify_package_attestation

    if attestation is None or trusted_keys is None:
        return ["package: authenticated attestation unavailable"]
    if not verify_package_attestation(package, attestation, trusted_keys=trusted_keys):
        return ["package: authenticated attestation invalid"]
    if current_packages is None or current_packages.get(package.package_id) != package_digest(package):
        return ["package: current package anchor unavailable or mismatched"]
    # A single package signature authenticates only its signer; it must not
    # lend apparent authority to other reviewer names embedded in the package.
    # Multi-reviewer packages require independently authenticated attestations
    # and are not supported by this experimental gate.
    if any(item.review.reviewer != attestation.reviewer_id for item in package.facts):
        return ["package: reviewer does not match authenticated signer"]
    return await check_guide_package(
        session,
        package,
        now=now,
        require_protected_review=True,
    )
