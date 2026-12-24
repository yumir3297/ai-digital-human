from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class KnowledgeRevision(Base):
    __tablename__ = "knowledge_revisions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    knowledge_entry_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    base_revision_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_revisions.id"), nullable=True, index=True
    )
    source_document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_document_versions.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    category: Mapped[str] = mapped_column(String(100), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    aliases: Mapped[str] = mapped_column(Text, default="", nullable=False)
    metadata_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SourceDocument(Base):
    __tablename__ = "source_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SourceDocumentVersion(Base):
    __tablename__ = "source_document_versions"
    __table_args__ = (UniqueConstraint("document_id", "sha256", name="uq_source_document_content"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_id: Mapped[str] = mapped_column(
        ForeignKey("source_documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    previous_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_document_versions.id"), nullable=True
    )
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    parse_status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False, index=True)
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DocumentBlock(Base):
    """Parser output retained independently from AI-derived draft text."""

    __tablename__ = "knowledge_document_blocks"
    __table_args__ = (UniqueConstraint("document_version_id", "block_index", name="uq_document_block_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("source_document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    block_index: Mapped[int] = mapped_column(Integer, nullable=False)
    block_type: Mapped[str] = mapped_column(String(32), server_default="text", nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    locator_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EvidenceBackfillAudit(Base):
    __tablename__ = "knowledge_evidence_backfill_audits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    revision_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_version_id: Mapped[str] = mapped_column(String(36), nullable=False)
    block_id: Mapped[str] = mapped_column(String(36), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    locator_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EvidenceBackfillFailure(Base):
    __tablename__ = "knowledge_evidence_backfill_failures"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    actor_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    failure_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UnderstandingAcceptance(Base):
    __tablename__ = "knowledge_understanding_acceptances"

    request_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class UnderstandingRun(Base):
    __tablename__ = "knowledge_understanding_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    document_version_id: Mapped[str] = mapped_column(
        ForeignKey("source_document_versions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(24), server_default="queued", nullable=False, index=True)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(32), server_default="knowledge-card-v1", nullable=False)
    output_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RevisionEvidence(Base):
    __tablename__ = "knowledge_revision_evidence"
    __table_args__ = (UniqueConstraint("revision_id", "document_block_id", name="uq_revision_evidence_block"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_revisions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    document_block_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_document_blocks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ClaimReview(Base):
    """Human review receipt; a literal quote alone never creates approval."""

    __tablename__ = "knowledge_claim_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entry_id: Mapped[int] = mapped_column(ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("knowledge_revisions.id", ondelete="CASCADE"), nullable=False, index=True)
    subject_entry_id: Mapped[int] = mapped_column(ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False)
    subject_revision_id: Mapped[str] = mapped_column(String(36), nullable=False)
    attribute: Mapped[str] = mapped_column(String(120), nullable=False)
    value: Mapped[str] = mapped_column(String(500), nullable=False)
    conditions_json: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    document_block_id: Mapped[str] = mapped_column(ForeignKey("knowledge_document_blocks.id", ondelete="CASCADE"), nullable=False)
    document_version_id: Mapped[str] = mapped_column(ForeignKey("source_document_versions.id", ondelete="CASCADE"), nullable=False)
    block_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RevisionSubjectLink(Base):
    """Links one immutable revision to an attraction knowledge entry."""

    __tablename__ = "knowledge_revision_subject_links"
    __table_args__ = (UniqueConstraint("revision_id", "subject_entry_id", name="uq_revision_subject_link"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    revision_id: Mapped[str] = mapped_column(
        ForeignKey("knowledge_revisions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_entry_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ImportJob(Base):
    __tablename__ = "knowledge_import_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_import_batches.id", ondelete="CASCADE"), nullable=True, index=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    item_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    document_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_document_versions.id"), nullable=True, index=True
    )
    state: Mapped[str] = mapped_column(String(24), default="queued", nullable=False, index=True)
    stage: Mapped[str] = mapped_column(String(40), default="queued", nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class ImportBatch(Base):
    __tablename__ = "knowledge_import_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="queued", nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class ImportConflict(Base):
    __tablename__ = "knowledge_import_conflicts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("knowledge_import_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    knowledge_entry_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_entries.id"), nullable=True, index=True)
    current_revision_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_revisions.id"), nullable=True)
    incoming_revision_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_revisions.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    resolution_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PublicationJob(Base):
    __tablename__ = "knowledge_publication_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="queued", nullable=False, index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class VectorPublicationIntent(Base):
    __tablename__ = "knowledge_vector_publication_intents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    index_identity: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_ids_json: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PublicationItem(Base):
    __tablename__ = "knowledge_publication_items"
    __table_args__ = (UniqueConstraint("job_id", "knowledge_entry_id", name="uq_publication_entry"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("knowledge_publication_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    knowledge_entry_id: Mapped[int] = mapped_column(ForeignKey("knowledge_entries.id"), nullable=False, index=True)
    revision_id: Mapped[str] = mapped_column(ForeignKey("knowledge_revisions.id"), nullable=False, index=True)
    expected_lock_version: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String(24), default="queued", nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class KnowledgeState(Base):
    __tablename__ = "knowledge_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    epoch: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    index_generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    index_profile: Mapped[str] = mapped_column(String(40), default="current", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
