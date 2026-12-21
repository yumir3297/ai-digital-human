from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import require_admin_token
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.models.dynamic_evolution import EvolutionPolicy
from app.models.knowledge_workspace import KnowledgeState
from app.schemas.dynamic_evolution import (
    EvolutionCandidateRead,
    EvolutionEvaluationRead,
    EvolutionGenerateRequest,
    EvolutionIndexRebuildRequest,
    EvolutionOverview,
    EvolutionPolicyRead,
    EvolutionReleaseRead,
    EvolutionReviewRequest,
    EvolutionSampleRead,
)
from app.services.evolution.service import DynamicEvolutionService
from app.services.rag.index_publication import rebuild_managed_index


router = APIRouter(dependencies=[Depends(require_admin_token)])


def _load(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback
    return value


def _policy_read(policy) -> EvolutionPolicyRead:
    return EvolutionPolicyRead(
        policy_key=policy.policy_key,
        version=policy.version,
        rules=_load(policy.rules_json, {}),
        candidate_id=policy.candidate_id,
        knowledge_epoch=policy.knowledge_epoch,
        index_generation=policy.index_generation,
        updated_at=policy.updated_at,
    )


def _sample_read(sample) -> EvolutionSampleRead:
    return EvolutionSampleRead(
        id=sample.id,
        chat_log_id=sample.chat_log_id,
        session_id=sample.session_id,
        raw_query=sample.raw_query,
        normalized_query=sample.normalized_query,
        signal_type=sample.signal_type,
        status=sample.status,
        trigger_codes=_load(sample.trigger_codes_json, []),
        scope=_load(sample.scope_json, {}),
        evidence=_load(sample.evidence_json, []),
        answer_snapshot=sample.answer_snapshot,
        hit_level=sample.hit_level,
        guide_runtime=_load(sample.guide_runtime_json, {}),
        retrieval_runtime=_load(sample.retrieval_runtime_json, {}),
        knowledge_epoch=sample.knowledge_epoch,
        latency_ms=sample.latency_ms,
        cost_micros=sample.cost_micros,
        cache_hit=sample.cache_hit,
        fallback_used=sample.fallback_used,
        feedback_rating=sample.feedback_rating,
        feedback_reason=sample.feedback_reason,
        feedback_comment=sample.feedback_comment,
        created_at=sample.created_at,
    )


def _candidate_read(candidate) -> EvolutionCandidateRead:
    return EvolutionCandidateRead(
        id=candidate.id,
        fingerprint=candidate.fingerprint,
        candidate_version=candidate.candidate_version,
        kind=candidate.kind,
        title=candidate.title,
        description=candidate.description,
        proposal=_load(candidate.proposal_json, {}),
        source_sample_ids=_load(candidate.source_sample_ids_json, []),
        base_policy_version=candidate.base_policy_version,
        base_epoch=candidate.base_epoch,
        base_index_generation=candidate.base_index_generation,
        status=candidate.status,
        evaluation_id=candidate.evaluation_id,
        reviewer=candidate.reviewer,
        review_note=candidate.review_note,
        reviewed_at=candidate.reviewed_at,
        published_at=candidate.published_at,
        published_epoch=candidate.published_epoch,
        withdrawn_at=candidate.withdrawn_at,
        created_at=candidate.created_at,
    )


def _evaluation_read(evaluation) -> EvolutionEvaluationRead:
    return EvolutionEvaluationRead(
        id=evaluation.id,
        candidate_id=evaluation.candidate_id,
        evaluator_version=evaluation.evaluator_version,
        sample_count=evaluation.sample_count,
        baseline=_load(evaluation.baseline_json, {}),
        optimized=_load(evaluation.optimized_json, {}),
        metrics=_load(evaluation.metrics_json, {}),
        passed=evaluation.passed,
        created_at=evaluation.created_at,
    )


def _release_read(release) -> EvolutionReleaseRead:
    return EvolutionReleaseRead(
        id=release.id,
        candidate_id=release.candidate_id,
        release_type=release.release_type,
        status=release.status,
        policy_version=release.policy_version,
        previous_policy_version=release.previous_policy_version,
        index_refresh_state=release.index_refresh_state,
        index_profile=release.index_profile,
        previous_index_profile=release.previous_index_profile,
        knowledge_epoch=release.knowledge_epoch,
        index_generation=release.index_generation,
        published_at=release.published_at,
        activated_at=release.activated_at,
        rolled_back_at=release.rolled_back_at,
    )


@router.get("/overview", response_model=EvolutionOverview)
async def evolution_overview(session: AsyncSession = Depends(get_db_session)) -> EvolutionOverview:
    data = await DynamicEvolutionService(session).overview()
    return EvolutionOverview(policy=_policy_read(data.pop("policy")), **data)


@router.get("/samples", response_model=list[EvolutionSampleRead])
async def list_evolution_samples(
    sample_status: Literal["observed", "feedback_received"] | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> list[EvolutionSampleRead]:
    samples = await DynamicEvolutionService(session).list_samples(limit=limit, status=sample_status)
    return [_sample_read(sample) for sample in samples]


@router.post("/candidates/generate", response_model=list[EvolutionCandidateRead], status_code=status.HTTP_201_CREATED)
async def generate_evolution_candidates(
    payload: EvolutionGenerateRequest,
    session: AsyncSession = Depends(get_db_session),
) -> list[EvolutionCandidateRead]:
    candidates = await DynamicEvolutionService(session).generate_candidates(limit=payload.limit)
    return [_candidate_read(candidate) for candidate in candidates]


@router.get("/candidates", response_model=list[EvolutionCandidateRead])
async def list_evolution_candidates(
    candidate_status: str | None = Query(default=None, alias="status", max_length=32),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> list[EvolutionCandidateRead]:
    candidates = await DynamicEvolutionService(session).list_candidates(limit=limit, status=candidate_status)
    return [_candidate_read(candidate) for candidate in candidates]


@router.post("/candidates/{candidate_id}/evaluate", response_model=EvolutionEvaluationRead)
async def evaluate_evolution_candidate(
    candidate_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> EvolutionEvaluationRead:
    _, evaluation = await DynamicEvolutionService(session).evaluate_candidate(candidate_id)
    return _evaluation_read(evaluation)


@router.post("/candidates/{candidate_id}/review", response_model=EvolutionCandidateRead)
async def review_evolution_candidate(
    candidate_id: str,
    payload: EvolutionReviewRequest,
    session: AsyncSession = Depends(get_db_session),
) -> EvolutionCandidateRead:
    candidate = await DynamicEvolutionService(session).review_candidate(candidate_id, payload)
    return _candidate_read(candidate)


@router.post("/candidates/{candidate_id}/publish", response_model=EvolutionReleaseRead)
async def publish_evolution_candidate(
    candidate_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> EvolutionReleaseRead:
    _, release, _ = await DynamicEvolutionService(session).publish_candidate(candidate_id)
    return _release_read(release)


@router.post("/releases/{release_id}/rollback", response_model=EvolutionReleaseRead)
async def rollback_evolution_release(
    release_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> EvolutionReleaseRead:
    release = await DynamicEvolutionService(session).rollback_release(release_id)
    return _release_read(release)


@router.get("/releases", response_model=list[EvolutionReleaseRead])
async def list_evolution_releases(
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> list[EvolutionReleaseRead]:
    releases = await DynamicEvolutionService(session).list_releases(limit=limit)
    return [_release_read(release) for release in releases]


@router.post("/index/rebuild")
async def rebuild_evolution_index(
    payload: EvolutionIndexRebuildRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, object]:
    """Rebuild the managed index and record the profile/generation boundary.

    The existing generation-checked publisher remains the only vector writer.
    This endpoint only adds the evolution workspace's profile bookkeeping after
    that publication succeeds.
    """
    if payload.profile != "current":
        from app.core.exceptions import AppError

        raise AppError("Only the implemented current index profile can be rebuilt.", error_code="unsupported_index_profile", status_code=409)
    report = await rebuild_managed_index(session, settings)
    state = await session.get(KnowledgeState, 1)
    if state is None:
        state = KnowledgeState(id=1, epoch=1, index_generation=1, index_profile="current")
        session.add(state)
    else:
        state.index_generation = max(state.index_generation + 1, 1)
        state.index_profile = "current"
    policy = await session.get(EvolutionPolicy, 1)
    if policy is not None:
        rules = _load(policy.rules_json, {})
        if not isinstance(rules, dict):
            rules = {}
        policy.index_generation = state.index_generation
        policy.rules_json = json.dumps(
            {**rules, "chunk_profile": "current"},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    await session.commit()
    return {
        "message": "Evolution RAG index rebuilt successfully.",
        "profile": "current",
        "index_generation": state.index_generation,
        "report": {
            "total_chunks": report.total_chunks,
            "indexed_chunks": report.indexed_chunks,
            "collection_name": report.collection_name,
            "embedding_model_name": report.embedding_model_name,
            "duration_ms": report.duration_ms,
        },
    }
