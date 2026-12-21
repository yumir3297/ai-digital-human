from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class EvolutionSampleRead(BaseModel):
    id: int
    chat_log_id: int | None
    session_id: str
    raw_query: str
    normalized_query: str
    signal_type: str
    status: str
    trigger_codes: list[str] = Field(default_factory=list)
    scope: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    answer_snapshot: str
    hit_level: str
    guide_runtime: dict[str, Any] = Field(default_factory=dict)
    retrieval_runtime: dict[str, Any] = Field(default_factory=dict)
    knowledge_epoch: int | None
    latency_ms: int
    cost_micros: int
    cache_hit: bool
    fallback_used: bool
    feedback_rating: str | None
    feedback_reason: str | None
    feedback_comment: str | None
    created_at: datetime


class EvolutionCandidateRead(BaseModel):
    id: str
    fingerprint: str
    candidate_version: str
    kind: str
    title: str
    description: str
    proposal: dict[str, Any] = Field(default_factory=dict)
    source_sample_ids: list[int] = Field(default_factory=list)
    base_policy_version: int
    base_epoch: int
    base_index_generation: int
    status: str
    evaluation_id: str | None
    reviewer: str | None
    review_note: str | None
    reviewed_at: datetime | None
    published_at: datetime | None
    published_epoch: int | None
    withdrawn_at: datetime | None
    created_at: datetime


class EvolutionEvaluationRead(BaseModel):
    id: str
    candidate_id: str
    evaluator_version: str
    sample_count: int
    baseline: dict[str, Any] = Field(default_factory=dict)
    optimized: dict[str, Any] | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    passed: bool
    created_at: datetime


class EvolutionPolicyRead(BaseModel):
    policy_key: str
    version: int
    rules: dict[str, Any] = Field(default_factory=dict)
    candidate_id: str | None
    knowledge_epoch: int
    index_generation: int
    updated_at: datetime | None = None


class EvolutionReleaseRead(BaseModel):
    id: str
    candidate_id: str | None
    release_type: str
    status: str
    policy_version: int
    previous_policy_version: int | None
    index_refresh_state: str
    index_profile: str
    previous_index_profile: str
    knowledge_epoch: int
    index_generation: int
    published_at: datetime
    activated_at: datetime | None
    rolled_back_at: datetime | None


class EvolutionOverview(BaseModel):
    sample_count: int
    pending_sample_count: int
    candidate_count: int
    review_count: int
    evaluated_count: int
    published_count: int
    negative_feedback_count: int
    blind_spot_count: int
    policy: EvolutionPolicyRead
    runtime_policy: dict[str, Any] = Field(default_factory=dict)


class EvolutionGenerateRequest(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)


class EvolutionIndexRebuildRequest(BaseModel):
    profile: Literal["current", "balanced"] = "current"


class EvolutionReviewRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    reviewer: str = Field(default="admin", min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=2000)
