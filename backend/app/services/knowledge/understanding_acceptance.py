"""Validation primitives for a future explicitly approved candidate workflow.

No write endpoint is exposed: a validated quote does not fact-check a claim.
"""
from __future__ import annotations

import hashlib
import json
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, KnowledgeRevision, RevisionEvidence, UnderstandingAcceptance
from app.services.knowledge.understanding_preview import PreviewRequest, _source_snapshot


class AcceptanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str
    expected_version: int = Field(ge=1)
    draft_revision_id: str = Field(min_length=1, max_length=36)
    source_snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    content: str = Field(min_length=1, max_length=4000)
    quote: str = Field(min_length=1, max_length=800)
    confirmed_by_human: bool = Field(strict=True)

    @field_validator("request_id")
    @classmethod
    def canonical_uuid(cls, value: str) -> str:
        if str(UUID(value)) != value:
            raise ValueError("request_id must be a canonical UUID")
        return value


def source_snapshot_hash(snapshot: dict) -> str:
    data = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


async def validate_acceptance(session: AsyncSession, entry_id: int, request: AcceptanceRequest) -> dict:
    """Check an explicit confirmation and current evidence; this never writes."""
    if not request.confirmed_by_human:
        raise AppError("需要人工确认候选内容。", error_code="understanding_confirmation_required", status_code=409)
    snapshot = await _source_snapshot(session, entry_id, PreviewRequest(
        expected_version=request.expected_version, draft_revision_id=request.draft_revision_id,
    ))
    if source_snapshot_hash(snapshot) != request.source_snapshot_hash:
        raise AppError("来源证据已变化，请重新预览。", error_code="understanding_source_changed", status_code=409)
    if request.quote not in snapshot["block_content"]:
        raise AppError("候选引用未在来源原文中找到。", error_code="understanding_unverified_quote", status_code=409)
    return snapshot


def _request_hash(entry_id: int, request: AcceptanceRequest) -> str:
    payload = {"entry_id": entry_id, **request.model_dump()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


async def accept_candidate(session: AsyncSession, settings: Settings, entry_id: int, request: AcceptanceRequest) -> str:
    """Create a draft and receipt atomically; caller must authenticate the human.

    PostgreSQL READ COMMITTED only until other isolation and storage modes are
    verified. There is intentionally no HTTP endpoint or automatic publication.
    """
    if not settings.knowledge_understanding_acceptance_enabled:
        raise AppError("人工采纳尚未启用。", error_code="understanding_acceptance_disabled", status_code=404)
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise RuntimeError("candidate acceptance requires a clean session")
    if not request.confirmed_by_human:
        raise AppError("需要人工确认候选内容。", error_code="understanding_confirmation_required", status_code=409)
    digest = _request_hash(entry_id, request)

    async def existing() -> str | None:
        receipt = await session.get(UnderstandingAcceptance, request.request_id, populate_existing=True)
        if receipt is None:
            return None
        if receipt.entry_id != entry_id or receipt.request_hash != digest:
            raise AppError("请求标识已用于不同内容。", error_code="idempotency_conflict", status_code=409)
        return receipt.revision_id

    try:
        connection = await session.connection()
        if connection.dialect.name != "postgresql" or await connection.get_isolation_level() != "READ COMMITTED":
            raise AppError("采纳需要 PostgreSQL READ COMMITTED。", error_code="understanding_acceptance_unsupported", status_code=503)
        prior = await existing()
        if prior:
            await session.rollback()
            return prior
        entry = await session.scalar(select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id).with_for_update().execution_options(populate_existing=True))
        # Check again after waiting for another acceptance on this entry.
        prior = await existing()
        if prior:
            await session.rollback()
            return prior
        if entry is None or entry.withdrawn_at is not None or entry.lock_version != request.expected_version or entry.draft_revision_id != request.draft_revision_id:
            raise AppError("草稿已变化，请刷新后重试。", error_code="knowledge_version_conflict", status_code=409)
        # A link added to *another existing revision* can change the set of
        # eligible originals. Lock all this entry's revisions before validating:
        # the parent entry lock fences insertion of new revisions, and these
        # revision locks fence new evidence links through their FK key-share.
        await session.execute(select(KnowledgeRevision.id).where(
            KnowledgeRevision.knowledge_entry_id == entry_id
        ).order_by(KnowledgeRevision.id).with_for_update())
        initial = await validate_acceptance(session, entry_id, request)
        for model, key in ((DocumentBlock, initial['block_id']), (RevisionEvidence, initial['link_id'])):
            await session.execute(select(model.id).where(model.id == key).with_for_update())
        snapshot = await validate_acceptance(session, entry_id, request)
        if snapshot != initial:
            raise AppError("来源证据已变化，请重新预览。", error_code="understanding_source_changed", status_code=409)
        draft = await session.get(KnowledgeRevision, request.draft_revision_id, populate_existing=True)
        revision = KnowledgeRevision(id=str(uuid4()), knowledge_entry_id=entry_id, base_revision_id=entry.published_revision_id,
            title=draft.title, category=draft.category, content=request.content, source=draft.source,
            aliases=draft.aliases, metadata_json=None, source_document_version_id=draft.source_document_version_id,
            page_start=draft.page_start, page_end=draft.page_end, section_path=draft.section_path, content_hash=None)
        session.add(revision)
        await session.flush()
        session.add(RevisionEvidence(id=str(uuid4()), revision_id=revision.id, document_block_id=snapshot['block_id'], quote=request.quote))
        result = await session.execute(update(KnowledgeEntry).where(
            KnowledgeEntry.id == entry_id, KnowledgeEntry.lock_version == request.expected_version,
            KnowledgeEntry.draft_revision_id == request.draft_revision_id, KnowledgeEntry.withdrawn_at.is_(None),
        ).values(draft_revision_id=revision.id, lock_version=KnowledgeEntry.lock_version + 1))
        if result.rowcount != 1:
            raise AppError("草稿已变化，请刷新后重试。", error_code="knowledge_version_conflict", status_code=409)
        session.add(UnderstandingAcceptance(request_id=request.request_id, request_hash=digest, entry_id=entry_id, revision_id=revision.id))
        await session.commit()
        return revision.id
    except IntegrityError as exc:
        await session.rollback()
        prior = await existing()
        await session.rollback()
        if prior:
            return prior
        raise exc
    except BaseException:
        await session.rollback()
        raise
