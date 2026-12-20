from __future__ import annotations

import asyncio
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import evolution
from app.core.deps import get_db_session
from app.models.dynamic_evolution import EvolutionSample
from app.models.knowledge_workspace import KnowledgeState
from app.services.evolution.evaluator import EvolutionOfflineEvaluator
from app.services.evolution.policy import EvolutionPolicyService, EvolutionRuntimePolicy, normalize_runtime_rules
from app.services.evolution.recorder import EvolutionSampleRecorder
from app.services.evolution.service import DynamicEvolutionService
from app.services.rag.base import RetrievalScope
from app.tests.async_db import open_test_session


def test_evolution_routes_require_admin_token() -> None:
    app = FastAPI()
    app.include_router(evolution.router, prefix="/api/evolution")
    client = TestClient(app)

    assert client.get("/api/evolution/overview").status_code == 401
    assert client.get(
        "/api/evolution/overview",
        headers={"Authorization": "Bearer forged-token"},
    ).status_code == 401


def test_recorder_redacts_secrets_and_keeps_aggregate_runtime_signals() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            sample = await EvolutionSampleRecorder(session).record_interaction(
                chat_log_id=None,
                session_id="visitor-session-42",
                raw_query="营业时间 api_key=secret-value",
                normalized_query="营业时间",
                answer="官方回答 authorization: Bearer secret-value",
                sources=[{"title": "景区公告", "snippet": "官方来源"}],
                hit_level="rag_insufficient",
                latency_ms=123,
                guide_runtime={"guide_match": {"decision": "clarify", "reason": "missing_date"}},
                retrieval_runtime={
                    "candidate_k": 20,
                    "last_fallback_used": True,
                    "llm_usage": {"total_tokens": 42},
                },
                scope={"active_subject": "灵山大佛"},
                knowledge_epoch=3,
                cost_micros=17,
                fallback_used=True,
            )

            assert len(sample.session_id) == 32
            assert sample.session_id != "visitor-session-42"
            assert "secret-value" not in sample.raw_query
            assert "secret-value" not in sample.answer_snapshot
            assert json.loads(sample.trigger_codes_json) == ["no_evidence", "retrieval_fallback", "guide_clarify"]
            assert json.loads(sample.retrieval_runtime_json)["candidate_k"] == 20
            assert json.loads(sample.retrieval_runtime_json)["llm_usage"] == {"total_tokens": 42}
            assert sample.cost_micros == 17
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_recorder_redacts_sensitive_json_keys_and_distinguishes_llm_fallback() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            sample = await EvolutionSampleRecorder(session).record_interaction(
                chat_log_id=None,
                session_id="visitor-session-43",
                raw_query="景点介绍",
                normalized_query="景点介绍",
                answer="官方回答",
                sources=[{"authorization": "Bearer should-not-persist", "title": "官方来源"}],
                hit_level="rag_llm_fallback",
                latency_ms=80,
                retrieval_runtime={"last_fallback_used": False},
                fallback_used=True,
            )

            assert "should-not-persist" not in sample.evidence_json
            assert json.loads(sample.evidence_json)[0]["authorization"] == "[REDACTED]"
            assert json.loads(sample.trigger_codes_json) == ["llm_fallback"]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_normalize_runtime_rules_rejects_unbounded_strategy_values() -> None:
    rules = normalize_runtime_rules(
        {
            "scope_mode": "widen_everything",
            "reranker_mode": "stable_order",
            "chunk_profile": "balanced",
            "retrieval": {"top_k": 99, "candidate_k": 0},
        }
    )

    assert rules["scope_mode"] == "preserve_explicit"
    assert rules["reranker_mode"] == "stable_order"
    assert rules["chunk_profile"] == "balanced"
    assert rules["retrieval"] == {"top_k": 10, "candidate_k": 1}


def test_runtime_policy_applies_scope_mode_and_cross_scope_guard() -> None:
    policy = EvolutionRuntimePolicy(
        rules=normalize_runtime_rules(
            {
                "scope_mode": "append_subject",
                "reject_cross_scope": True,
            }
        )
    )

    appended = policy.scope(RetrievalScope(category="景点信息"), subject_entry_id=13)
    assert appended == RetrievalScope(
        category="景点信息",
        subject_entry_id=13,
        reject_cross_scope=True,
    )

    preserved = policy.scope(
        RetrievalScope(subject_entry_id=8),
        subject_entry_id=13,
    )
    assert preserved == RetrievalScope(subject_entry_id=8, reject_cross_scope=True)

    permissive = EvolutionRuntimePolicy(
        rules=normalize_runtime_rules(
            {
                "scope_mode": "append_subject",
                "reject_cross_scope": False,
            }
        )
    )
    relaxed = permissive.scope(RetrievalScope(subject_entry_id=8), subject_entry_id=13)
    assert relaxed == RetrievalScope(subject_entry_id=8, reject_cross_scope=True)

    unbound = permissive.scope(RetrievalScope(category="景点信息"))
    assert unbound == RetrievalScope(category="景点信息", reject_cross_scope=False)


def test_evaluator_records_release_gate_metrics() -> None:
    sample = EvolutionSample(
        session_id="hashed-session",
        raw_query="景点介绍",
        normalized_query="景点介绍",
        signal_type="blind_spot",
        trigger_codes_json='["no_evidence"]',
        evidence_json="[]",
        answer_snapshot="",
        hit_level="rag_insufficient",
        guide_runtime_json="{}",
        retrieval_runtime_json="{}",
        latency_ms=100,
        cost_micros=12,
        fallback_used=True,
    )
    from app.models.dynamic_evolution import EvolutionCandidate

    candidate = EvolutionCandidate(
        id="candidate-id",
        fingerprint="f" * 64,
        candidate_version="candidate-v1",
        kind="alias_faq",
        title="FAQ",
        description="FAQ",
        proposal_json="{}",
        source_sample_ids_json="[1]",
    )

    result = EvolutionOfflineEvaluator().evaluate(candidate, [sample])
    assert result.passed is True
    assert result.baseline["recall_quality"] == 0.0
    assert result.optimized["recall_quality"] == 0.35
    assert "cache_hit_rate" in result.metrics["delta"]
    assert "fallback_rate" in result.metrics["delta"]


def test_candidate_review_publish_and_rollback_update_epoch_and_cache() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            session.add(KnowledgeState(id=1, epoch=4, index_generation=7))
            sample = EvolutionSample(
                session_id="hashed-session",
                raw_query="景点介绍",
                normalized_query="景点介绍",
                signal_type="blind_spot",
                trigger_codes_json='["no_evidence"]',
                evidence_json="[]",
                answer_snapshot="",
                hit_level="rag_insufficient",
                guide_runtime_json="{}",
                retrieval_runtime_json="{}",
                latency_ms=100,
                cost_micros=12,
                fallback_used=True,
            )
            session.add(sample)
            await session.flush()
            service = DynamicEvolutionService(session)
            candidates = await service.generate_candidates(limit=1)
            assert len(candidates) == 1

            candidate, evaluation = await service.evaluate_candidate(candidates[0].id)
            assert candidate.status == "evaluated"
            assert evaluation.passed is True
            approved = await service.review_candidate(
                candidate.id,
                type("Review", (), {"decision": "approved", "reviewer": "operator", "note": "回放通过"})(),
            )
            assert approved.status == "approved"

            _, release, policy = await service.publish_candidate(candidate.id)
            assert release.status == "active"
            assert policy.version == 2
            assert policy.knowledge_epoch == 5
            assert policy.index_generation == 8

            rollback = await service.rollback_release(release.id)
            assert rollback.release_type == "rollback"
            assert rollback.status == "active"
            assert (await service.get_policy()).version == 3
            state = await session.get(KnowledgeState, 1)
            assert state is not None
            assert state.epoch == 6
            assert state.index_generation == 9
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_chunking_candidate_requires_matching_rebuilt_index_profile() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            session.add(KnowledgeState(id=1, epoch=1, index_generation=1, index_profile="current"))
            session.add(
                EvolutionSample(
                    session_id="hashed-session",
                    raw_query="景点介绍",
                    normalized_query="景点介绍",
                    signal_type="negative_feedback",
                    feedback_rating="negative",
                    feedback_reason="detail",
                    trigger_codes_json="[]",
                    evidence_json="[]",
                    answer_snapshot="",
                    hit_level="rag",
                    guide_runtime_json="{}",
                    retrieval_runtime_json="{}",
                    latency_ms=100,
                    cost_micros=0,
                )
            )
            await session.flush()
            service = DynamicEvolutionService(session)
            candidate = (await service.generate_candidates(limit=1))[0]
            candidate, evaluation = await service.evaluate_candidate(candidate.id)
            await service.review_candidate(
                candidate.id,
                type("Review", (), {"decision": "approved", "reviewer": "operator", "note": ""})(),
            )

            try:
                await service.publish_candidate(candidate.id)
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "index_refresh_required"
            else:
                raise AssertionError("chunking publication must require a matching rebuilt index")
        finally:
            await session.close()
            await engine.dispose()


def test_candidate_cannot_publish_without_explicit_human_approval() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            session.add(
                EvolutionSample(
                    session_id="hashed-session",
                    raw_query="景点介绍",
                    normalized_query="景点介绍",
                    signal_type="blind_spot",
                    trigger_codes_json='["no_evidence"]',
                    evidence_json="[]",
                    answer_snapshot="",
                    hit_level="rag_insufficient",
                    guide_runtime_json="{}",
                    retrieval_runtime_json="{}",
                    latency_ms=100,
                    cost_micros=0,
                    fallback_used=True,
                )
            )
            await session.flush()
            service = DynamicEvolutionService(session)
            candidate = (await service.generate_candidates(limit=1))[0]
            candidate, evaluation = await service.evaluate_candidate(candidate.id)
            assert evaluation.passed is True

            try:
                await service.publish_candidate(candidate.id)
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "candidate_not_approved"
            else:
                raise AssertionError("publication must require explicit human approval")
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
