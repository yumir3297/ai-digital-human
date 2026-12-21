from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy import event

from app.api import evolution
from app.core.deps import get_db_session
from app.models.dynamic_evolution import EvolutionCandidate, EvolutionEvaluation, EvolutionPolicy, EvolutionRelease, EvolutionSample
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


def test_evaluator_reports_observed_statistics_without_claiming_candidate_effect() -> None:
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
    assert result.passed is False
    assert result.baseline["recall_quality"] == 0.0
    assert result.optimized is None
    assert result.baseline["latency_ms"]["count"] == 1
    assert result.metrics["validated"] is False
    assert result.metrics["evaluation_mode"] == "observational-sample-summary"
    assert "candidate_behavior_not_executed" in result.metrics["gate"]["reasons"]


def test_candidate_approval_and_publication_fail_closed() -> None:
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
            assert candidate.status == "evaluation_failed"
            assert evaluation.passed is False
            assert json.loads(evaluation.optimized_json) is None
            try:
                await service.review_candidate(candidate.id, type("Review", (), {"decision": "approved", "reviewer": "operator", "note": ""})())
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "evaluation_gate_failed"
            else:
                raise AssertionError("observational evaluation must not allow approval")
            candidate.status = "approved"
            candidate.reviewer = "operator"
            candidate.reviewed_at = datetime.now(UTC)
            await session.commit()
            state = await session.get(KnowledgeState, 1)
            before = (state.epoch, state.index_generation, state.index_profile)
            try:
                await service.publish_candidate(candidate.id)
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "evaluation_gate_failed"
            else:
                raise AssertionError("inconsistent approval must not publish")
            state = await session.get(KnowledgeState, 1)
            assert (state.epoch, state.index_generation, state.index_profile) == before
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_empty_candidate_generation_does_not_create_default_policy() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            assert await DynamicEvolutionService(session).generate_candidates(limit=20) == []
            assert await session.get(EvolutionPolicy, 1) is None
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_overview_and_candidate_generation_do_not_insert_policy() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        statements: list[str] = []
        @event.listens_for(engine.sync_engine, "before_cursor_execute")
        def capture(_conn, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                statements.append(statement.strip().upper())
        try:
            app = FastAPI()
            app.include_router(evolution.router, prefix="/api/evolution")
            app.dependency_overrides[get_db_session] = lambda: session
            from app.api.auth import require_admin_token
            app.dependency_overrides[require_admin_token] = lambda: None
            client = TestClient(app)
            overview = client.get("/api/evolution/overview")
            assert overview.status_code == 200
            empty_response = client.post("/api/evolution/candidates/generate", json={"limit": 20})
            assert empty_response.status_code == 201 and empty_response.json() == []
            session.add(EvolutionSample(session_id="hash", raw_query="q", normalized_query="q", signal_type="blind_spot", trigger_codes_json='["no_evidence"]', evidence_json="[]", answer_snapshot="", hit_level="rag_insufficient", guide_runtime_json="{}", retrieval_runtime_json="{}", latency_ms=1, cost_micros=0))
            await session.commit()
            response = await asyncio.to_thread(client.post, "/api/evolution/candidates/generate", json={"limit": 20})
            assert response.status_code == 201 and len(response.json()) == 1
            assert not any("RAG_EVOLUTION_POLICY" in sql for sql in statements)
            assert await session.get(EvolutionPolicy, 1) is None
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_historical_candidates_cannot_be_re_evaluated_or_reviewed() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            rows = [
                EvolutionCandidate(id="published-at", fingerprint="b" * 64, candidate_version="candidate-v1", kind="alias_faq", title="legacy", proposal_json="{}", source_sample_ids_json="[]", status="draft", published_at=datetime.now(UTC)),
                EvolutionCandidate(id="published-epoch", fingerprint="c" * 64, candidate_version="candidate-v1", kind="alias_faq", title="legacy", proposal_json="{}", source_sample_ids_json="[]", status="draft", published_epoch=2),
                EvolutionCandidate(id="released", fingerprint="d" * 64, candidate_version="candidate-v1", kind="alias_faq", title="legacy", proposal_json="{}", source_sample_ids_json="[]", status="draft"),
            ]
            session.add_all(rows)
            session.add(EvolutionRelease(id="legacy-release", candidate_id="released", release_type="candidate", status="active", policy_version=1, rules_json="{}", previous_rules_json="{}", index_refresh_state="ready", index_profile="current", previous_index_profile="current", knowledge_epoch=1, index_generation=1))
            await session.commit()
            service = DynamicEvolutionService(session)
            for row in rows:
                for action in (
                    lambda row=row: service.evaluate_candidate(row.id),
                    lambda row=row: service.review_candidate(row.id, type("Review", (), {"decision": "rejected", "reviewer": "operator", "note": ""})()),
                ):
                    try:
                        await action()
                    except Exception as exc:
                        assert getattr(exc, "error_code", None) in {"candidate_not_evaluable", "candidate_not_reviewable"}
                    else:
                        raise AssertionError("historical candidate must be immutable")
            assert await session.scalar(select(EvolutionEvaluation.id)) is None
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_default_policy_reference_protects_candidate_without_release() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            candidate = EvolutionCandidate(id="referenced-candidate", fingerprint="e" * 64, candidate_version="candidate-v1", kind="alias_faq", title="active legacy", proposal_json="{}", source_sample_ids_json="[]", status="draft")
            policy = EvolutionPolicy(id=1, policy_key="default", version=9, rules_json="{}", candidate_id=candidate.id, knowledge_epoch=3, index_generation=4)
            session.add_all([candidate, policy])
            await session.commit()
            before = (candidate.status, candidate.evaluation_id, candidate.reviewer, policy.candidate_id)
            service = DynamicEvolutionService(session)
            for action in (
                lambda: service.evaluate_candidate(candidate.id),
                lambda: service.review_candidate(candidate.id, type("Review", (), {"decision": "rejected", "reviewer": "new-reviewer", "note": "new note"})()),
            ):
                try:
                    await action()
                except Exception as exc:
                    assert getattr(exc, "error_code", None) in {"candidate_not_evaluable", "candidate_not_reviewable"}
                else:
                    raise AssertionError("policy-referenced candidate must remain historical")
            await session.refresh(candidate)
            assert (candidate.status, candidate.evaluation_id, candidate.reviewer, policy.candidate_id) == before
            assert await session.scalar(select(EvolutionEvaluation.id)) is None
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
                assert getattr(exc, "error_code", None) == "evaluation_gate_failed"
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
            assert evaluation.passed is False

            try:
                await service.publish_candidate(candidate.id)
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "evaluation_gate_failed"
            else:
                raise AssertionError("approved status without a valid evaluation must not publish")
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_historical_passing_evaluation_cannot_approve_or_publish_candidate() -> None:
    async def scenario() -> None:
        engine, session = await open_test_session()
        try:
            candidate = EvolutionCandidate(
                id="legacy-candidate", fingerprint="a" * 64, candidate_version="candidate-v1",
                kind="alias_faq", title="legacy", description="legacy", proposal_json="{}",
                source_sample_ids_json="[]", base_policy_version=1, base_epoch=1,
                base_index_generation=1, status="evaluated", evaluation_id="legacy-evaluation",
            )
            session.add(candidate)
            session.add(EvolutionEvaluation(
                id="legacy-evaluation", candidate_id=candidate.id, evaluator_version="dynamic-evolution-observational-v2",
                sample_count=1, baseline_json="{}", optimized_json="{}",
                metrics_json='{"evaluation_mode":"observational-sample-summary","validated":false}', passed=True,
            ))
            await session.commit()
            service = DynamicEvolutionService(session)
            try:
                await service.review_candidate(candidate.id, type("Review", (), {"decision": "approved", "reviewer": "operator", "note": ""})())
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "evaluation_gate_failed"
            else:
                raise AssertionError("legacy passing evaluation must not approve")
            candidate.status = "approved"
            candidate.reviewer = "operator"
            candidate.reviewed_at = datetime.now(UTC)
            await session.commit()
            try:
                await service.publish_candidate(candidate.id)
            except Exception as exc:
                assert getattr(exc, "error_code", None) == "evaluation_gate_failed"
            else:
                raise AssertionError("legacy passing evaluation must not publish")
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_evolution_rollback_is_disabled_for_historical_candidate_and_rollback_releases() -> None:
    async def scenario() -> None:
        from app.models.dynamic_evolution import EvolutionRelease

        engine, session = await open_test_session()
        try:
            session.add(KnowledgeState(id=1, epoch=9, index_generation=4, index_profile="balanced"))
            releases = [
                EvolutionRelease(id="old-candidate-release", candidate_id=None, release_type="candidate", status="active",
                                 policy_version=9, rules_json="{}", previous_rules_json="{}", index_refresh_state="ready",
                                 index_profile="balanced", previous_index_profile="current", knowledge_epoch=9, index_generation=4),
                EvolutionRelease(id="old-rollback-release", candidate_id=None, release_type="rollback", status="active",
                                 policy_version=9, rules_json="{}", previous_rules_json="{}", index_refresh_state="not_required",
                                 index_profile="current", previous_index_profile="balanced", knowledge_epoch=9, index_generation=4),
            ]
            session.add_all(releases)
            await session.commit()
            service = DynamicEvolutionService(session)
            for release in releases:
                try:
                    await service.rollback_release(release.id)
                except Exception as exc:
                    assert getattr(exc, "error_code", None) == "evolution_rollback_disabled"
                else:
                    raise AssertionError("historical strategy and rollback releases must not be rollbackable")
            state = await session.get(KnowledgeState, 1)
            assert state is not None and (state.epoch, state.index_generation, state.index_profile) == (9, 4, "balanced")
            assert all(item.status == "active" for item in releases)
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_rebuild_rejects_unimplemented_profile_before_index_work() -> None:
    async def scenario() -> None:
        try:
            await evolution.rebuild_evolution_index()
        except Exception as exc:
            assert getattr(exc, "error_code", None) == "evolution_index_rebuild_retired"
        else:
            raise AssertionError("evolution index rebuild must be retired")

    asyncio.run(scenario())


def test_normal_knowledge_index_rebuild_route_remains_available() -> None:
    from app.api import admin

    route = next(route for route in admin.router.routes if getattr(route, "path", None) == "/build-rag-index")
    assert "POST" in route.methods
