from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EvolutionSample(Base):
    """A replayable, privacy-bounded signal from one completed answer."""

    __tablename__ = "rag_evolution_samples"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    chat_log_id: Mapped[int | None] = mapped_column(
        ForeignKey("chat_logs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    session_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    raw_query: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_query: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    signal_type: Mapped[str] = mapped_column(String(40), default="observed", nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), default="observed", nullable=False, index=True)
    trigger_codes_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    scope_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    evidence_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    answer_snapshot: Mapped[str] = mapped_column(Text, default="", nullable=False)
    hit_level: Mapped[str] = mapped_column(String(60), default="rag", nullable=False, index=True)
    guide_runtime_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    retrieval_runtime_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    knowledge_epoch: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cost_micros: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    feedback_rating: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    feedback_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    feedback_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EvolutionCandidate(Base):
    """A human-reviewable improvement proposal; never an automatically published fact."""

    __tablename__ = "rag_evolution_candidates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    candidate_version: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    proposal_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    source_sample_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    base_policy_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    base_epoch: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    base_index_generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False, index=True)
    evaluation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    reviewer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_epoch: Mapped[int | None] = mapped_column(Integer, nullable=True)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EvolutionEvaluation(Base):
    """Immutable baseline/optimized result used by the release gate."""

    __tablename__ = "rag_evolution_evaluations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    candidate_id: Mapped[str] = mapped_column(
        ForeignKey("rag_evolution_candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    evaluator_version: Mapped[str] = mapped_column(String(40), nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    baseline_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    optimized_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EvolutionPolicy(Base):
    """The single active runtime policy for dynamic evidence selection."""

    __tablename__ = "rag_evolution_policy"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    policy_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    rules_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    candidate_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    knowledge_epoch: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    index_generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EvolutionRelease(Base):
    """Audit record for activation, index refresh, and rollback of a policy."""

    __tablename__ = "rag_evolution_releases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    candidate_id: Mapped[str | None] = mapped_column(
        ForeignKey("rag_evolution_candidates.id", ondelete="SET NULL"), nullable=True, index=True
    )
    release_type: Mapped[str] = mapped_column(String(24), default="candidate", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending_index", nullable=False, index=True)
    policy_version: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_policy_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rules_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    previous_rules_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    index_refresh_state: Mapped[str] = mapped_column(String(24), default="not_required", nullable=False)
    index_profile: Mapped[str] = mapped_column(String(40), default="current", nullable=False)
    previous_index_profile: Mapped[str] = mapped_column(String(40), default="current", nullable=False)
    knowledge_epoch: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    index_generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
