from __future__ import annotations

import json
from collections import defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any
from uuid import uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.dynamic_evolution import EvolutionCandidate, EvolutionEvaluation, EvolutionPolicy, EvolutionRelease, EvolutionSample
from app.models.knowledge_workspace import KnowledgeState
from app.models.qa_cache import QACacheEntry
from app.schemas.dynamic_evolution import EvolutionReviewRequest
from app.services.evolution.evaluator import EVALUATOR_VERSION, EvolutionOfflineEvaluator
from app.services.evolution.policy import EvolutionPolicyService, normalize_runtime_rules


def _json(value: Any, fallback: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return json.dumps(fallback, ensure_ascii=False)


def _load(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback
    return value


class DynamicEvolutionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_policy(self) -> EvolutionPolicy:
        row = await EvolutionPolicyService(self.session).get_policy_row()
        if row is not None:
            return row
        state = await self.session.get(KnowledgeState, 1)
        row = EvolutionPolicy(
            id=1,
            policy_key="default",
            version=1,
            rules_json=_json(
                {
                    **normalize_runtime_rules(None),
                    "chunk_profile": state.index_profile if state is not None else "current",
                },
                {},
            ),
            knowledge_epoch=state.epoch if state else 1,
            index_generation=state.index_generation if state else 1,
        )
        self.session.add(row)
        await self.session.commit()
        await self.session.refresh(row)
        return row

    async def list_samples(self, *, limit: int = 50, status: str | None = None) -> list[EvolutionSample]:
        stmt = select(EvolutionSample).order_by(EvolutionSample.created_at.desc(), EvolutionSample.id.desc()).limit(limit)
        if status:
            stmt = stmt.where(EvolutionSample.status == status)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_candidates(self, *, limit: int = 50, status: str | None = None) -> list[EvolutionCandidate]:
        stmt = select(EvolutionCandidate).order_by(EvolutionCandidate.created_at.desc()).limit(limit)
        if status:
            stmt = stmt.where(EvolutionCandidate.status == status)
        return list((await self.session.execute(stmt)).scalars().all())

    async def list_releases(self, *, limit: int = 50) -> list[EvolutionRelease]:
        stmt = select(EvolutionRelease).order_by(EvolutionRelease.published_at.desc()).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_candidate(self, candidate_id: str) -> EvolutionCandidate:
        candidate = await self.session.get(EvolutionCandidate, candidate_id)
        if candidate is None:
            raise NotFoundError("Evolution candidate not found.")
        return candidate

    async def get_evaluation(self, candidate: EvolutionCandidate) -> EvolutionEvaluation | None:
        if not candidate.evaluation_id:
            return None
        return await self.session.get(EvolutionEvaluation, candidate.evaluation_id)

    async def generate_candidates(self, *, limit: int = 20) -> list[EvolutionCandidate]:
        samples = await self.list_samples(limit=200)
        groups: dict[tuple[str, str], list[EvolutionSample]] = defaultdict(list)
        for sample in samples:
            kind = self._candidate_kind(sample)
            if kind is None:
                continue
            key = (kind, sample.normalized_query or sample.raw_query)
            groups[key].append(sample)

        policy = await self.get_policy()
        created: list[EvolutionCandidate] = []
        for (kind, query_key), grouped in list(groups.items())[:limit]:
            sample_ids = sorted({sample.id for sample in grouped})[:20]
            fingerprint = sha256(
                _json([kind, policy.version, query_key, sample_ids], []).encode("utf-8")
            ).hexdigest()
            existing = await self.session.scalar(
                select(EvolutionCandidate).where(EvolutionCandidate.fingerprint == fingerprint)
            )
            if existing is not None:
                continue
            proposal = self._proposal(kind, grouped)
            candidate = EvolutionCandidate(
                id=str(uuid4()),
                fingerprint=fingerprint,
                candidate_version="candidate-v1",
                kind=kind,
                title=self._title(kind, query_key),
                description=self._description(kind),
                proposal_json=_json(proposal, {}),
                source_sample_ids_json=_json(sample_ids, []),
                base_policy_version=policy.version,
                base_epoch=policy.knowledge_epoch,
                base_index_generation=policy.index_generation,
                status="draft",
            )
            self.session.add(candidate)
            created.append(candidate)
        await self.session.commit()
        for candidate in created:
            await self.session.refresh(candidate)
        return created

    async def review_candidate(self, candidate_id: str, payload: EvolutionReviewRequest) -> EvolutionCandidate:
        candidate = await self.get_candidate(candidate_id)
        if candidate.status in {"published", "withdrawn"}:
            raise AppError("Published or withdrawn candidates cannot be reviewed.", error_code="candidate_not_reviewable", status_code=409)
        evaluation = await self.get_evaluation(candidate)
        if payload.decision == "approved" and (
            evaluation is None or not evaluation.passed or evaluation.evaluator_version != EVALUATOR_VERSION
        ):
            raise AppError(
                "Run the offline evaluation before approving a candidate.",
                error_code="evaluation_required",
                status_code=409,
            )
        if payload.decision == "approved":
            raise AppError("Candidate evidence is observational only and cannot be approved.", error_code="evaluation_gate_failed", status_code=409)
        candidate.status = payload.decision
        candidate.reviewer = payload.reviewer.strip()[:120]
        candidate.review_note = payload.note.strip() if payload.note else None
        candidate.reviewed_at = datetime.now(UTC)
        await self.session.commit()
        await self.session.refresh(candidate)
        return candidate

    async def evaluate_candidate(self, candidate_id: str) -> tuple[EvolutionCandidate, EvolutionEvaluation]:
        candidate = await self.get_candidate(candidate_id)
        if candidate.status == "rejected":
            raise AppError("Rejected candidates cannot be evaluated.", error_code="candidate_rejected", status_code=409)
        sample_ids = _load(candidate.source_sample_ids_json, [])
        samples = list(
            (
                await self.session.execute(
                    select(EvolutionSample).where(EvolutionSample.id.in_(sample_ids))
                )
            ).scalars().all()
        ) if sample_ids else []
        result = EvolutionOfflineEvaluator().evaluate(candidate, samples)
        evaluation = EvolutionEvaluation(
            id=str(uuid4()),
            candidate_id=candidate.id,
            evaluator_version=EVALUATOR_VERSION,
            sample_count=len(samples),
            baseline_json=_json(result.baseline, {}),
            optimized_json=_json(result.optimized, {}),
            metrics_json=_json(result.metrics, {}),
            passed=result.passed,
        )
        self.session.add(evaluation)
        candidate.evaluation_id = evaluation.id
        candidate.status = "evaluated" if result.passed else "evaluation_failed"
        await self.session.commit()
        await self.session.refresh(candidate)
        await self.session.refresh(evaluation)
        return candidate, evaluation

    async def publish_candidate(self, candidate_id: str) -> tuple[EvolutionCandidate, EvolutionRelease, EvolutionPolicy]:
        candidate = await self.get_candidate(candidate_id)
        evaluation = await self.get_evaluation(candidate)
        if candidate.reviewer is None or candidate.reviewed_at is None or candidate.status != "approved":
            raise AppError("A candidate needs human approval before publication.", error_code="candidate_not_approved", status_code=409)
        if evaluation is None or not evaluation.passed or evaluation.evaluator_version != EVALUATOR_VERSION:
            raise AppError("A passing offline evaluation is required before publication.", error_code="evaluation_gate_failed", status_code=409)

        policy = await self.get_policy()
        if candidate.base_policy_version != policy.version:
            raise AppError("The active policy changed. Regenerate and evaluate this candidate again.", error_code="policy_version_conflict", status_code=409)
        state = await self.session.get(KnowledgeState, 1)
        current_rules = normalize_runtime_rules(_load(policy.rules_json, {}))
        if state is not None and state.index_profile in {"current", "balanced"}:
            current_rules["chunk_profile"] = state.index_profile
        proposal = _load(candidate.proposal_json, {})
        if candidate.kind == "chunking":
            current_generation = state.index_generation if state is not None else policy.index_generation
            current_profile = state.index_profile if state is not None else current_rules["chunk_profile"]
            proposed_profile = normalize_runtime_rules(proposal.get("runtime_rules"))["chunk_profile"]
            if current_generation <= candidate.base_index_generation or current_profile != proposed_profile:
                raise AppError(
                    "Chunking candidates require a rebuilt RAG index with the proposed profile before publication.",
                    error_code="index_refresh_required",
                    status_code=409,
                )
        previous_rules = _json(current_rules, {})
        runtime_rules = normalize_runtime_rules(proposal.get("runtime_rules"))
        if candidate.kind != "chunking":
            runtime_rules["chunk_profile"] = current_rules["chunk_profile"]
        previous_index_profile = state.index_profile if state is not None else current_rules["chunk_profile"]
        next_index_profile = runtime_rules["chunk_profile"]
        previous_epoch = state.epoch if state else policy.knowledge_epoch
        previous_generation = state.index_generation if state else policy.index_generation
        next_epoch = previous_epoch + 1
        next_generation = previous_generation + 1
        now = datetime.now(UTC)
        policy.version += 1
        policy.rules_json = _json(runtime_rules, {})
        policy.candidate_id = candidate.id
        policy.knowledge_epoch = next_epoch
        policy.index_generation = next_generation
        if state is None:
            self.session.add(
                KnowledgeState(
                    id=1,
                    epoch=next_epoch,
                    index_generation=next_generation,
                    index_profile=next_index_profile,
                )
            )
        else:
            state.epoch = next_epoch
            state.index_generation = next_generation
            state.index_profile = next_index_profile
        await self.session.execute(delete(QACacheEntry))
        await self.session.execute(
            update(EvolutionRelease)
            .where(EvolutionRelease.status == "active")
            .values(status="superseded")
        )
        release = EvolutionRelease(
            id=str(uuid4()),
            candidate_id=candidate.id,
            release_type="candidate",
            status="active",
            policy_version=policy.version,
            previous_policy_version=policy.version - 1,
            rules_json=_json(runtime_rules, {}),
            previous_rules_json=previous_rules,
            index_refresh_state="ready" if candidate.kind == "chunking" else "not_required",
            index_profile=next_index_profile,
            previous_index_profile=previous_index_profile,
            knowledge_epoch=next_epoch,
            index_generation=next_generation,
            activated_at=now,
        )
        self.session.add(release)
        candidate.status = "published"
        candidate.published_at = now
        candidate.published_epoch = next_epoch
        await self.session.commit()
        await self.session.refresh(candidate)
        await self.session.refresh(release)
        await self.session.refresh(policy)
        return candidate, release, policy

    async def rollback_release(self, release_id: str) -> EvolutionRelease:
        release = await self.session.get(EvolutionRelease, release_id)
        if release is None:
            raise NotFoundError("Evolution release not found.")
        if release.status == "rolled_back":
            return release
        policy = await self.get_policy()
        if policy.version != release.policy_version:
            raise AppError("Another policy is active; rollback it explicitly first.", error_code="release_version_conflict", status_code=409)
        state = await self.session.get(KnowledgeState, 1)
        previous_rules = release.previous_rules_json or _json(normalize_runtime_rules(None), {})
        previous_index_profile = release.previous_index_profile or "current"
        previous_epoch = state.epoch if state else policy.knowledge_epoch
        previous_generation = state.index_generation if state else policy.index_generation
        if release.index_profile != previous_index_profile:
            current_profile = state.index_profile if state is not None else "current"
            current_generation = state.index_generation if state is not None else policy.index_generation
            if current_profile != previous_index_profile or current_generation <= release.index_generation:
                raise AppError(
                    "Rebuild the previous chunking profile before rolling back this release.",
                    error_code="index_refresh_required",
                    status_code=409,
                )
        now = datetime.now(UTC)
        policy.version += 1
        policy.rules_json = previous_rules
        policy.candidate_id = None
        policy.knowledge_epoch = previous_epoch + 1
        policy.index_generation = previous_generation + 1
        if state is None:
            self.session.add(
                KnowledgeState(
                    id=1,
                    epoch=policy.knowledge_epoch,
                    index_generation=policy.index_generation,
                    index_profile=previous_index_profile,
                )
            )
        else:
            state.epoch = policy.knowledge_epoch
            state.index_generation = policy.index_generation
            state.index_profile = previous_index_profile
        await self.session.execute(delete(QACacheEntry))
        release.status = "rolled_back"
        release.rolled_back_at = now
        rollback = EvolutionRelease(
            id=str(uuid4()),
            candidate_id=None,
            release_type="rollback",
            status="active",
            policy_version=policy.version,
            previous_policy_version=policy.version - 1,
            rules_json=previous_rules,
            previous_rules_json=release.rules_json,
            index_refresh_state="not_required",
            index_profile=previous_index_profile,
            previous_index_profile=release.index_profile,
            knowledge_epoch=policy.knowledge_epoch,
            index_generation=policy.index_generation,
            activated_at=now,
        )
        self.session.add(rollback)
        if release.candidate_id:
            candidate = await self.session.get(EvolutionCandidate, release.candidate_id)
            if candidate is not None:
                candidate.status = "withdrawn"
                candidate.withdrawn_at = now
        await self.session.commit()
        await self.session.refresh(rollback)
        return rollback

    async def overview(self) -> dict[str, Any]:
        policy = await self.get_policy()
        counts = {}
        for name, model in (("sample_count", EvolutionSample), ("candidate_count", EvolutionCandidate)):
            counts[name] = int((await self.session.execute(select(func.count()).select_from(model))).scalar_one() or 0)
        pending = await self.session.scalar(
            select(func.count()).select_from(EvolutionSample).where(EvolutionSample.status == "observed")
        ) or 0
        review = await self.session.scalar(
            select(func.count()).select_from(EvolutionCandidate).where(EvolutionCandidate.status.in_(["draft", "approved"]))
        ) or 0
        evaluated = await self.session.scalar(
            select(func.count()).select_from(EvolutionCandidate).where(EvolutionCandidate.status.in_(["evaluated", "evaluation_failed"]))
        ) or 0
        published = await self.session.scalar(
            select(func.count()).select_from(EvolutionCandidate).where(EvolutionCandidate.status == "published")
        ) or 0
        negative = await self.session.scalar(
            select(func.count()).select_from(EvolutionSample).where(EvolutionSample.feedback_rating == "negative")
        ) or 0
        blind = await self.session.scalar(
            select(func.count()).select_from(EvolutionSample).where(EvolutionSample.signal_type == "blind_spot")
        ) or 0
        return {
            **counts,
            "pending_sample_count": int(pending),
            "review_count": int(review),
            "evaluated_count": int(evaluated),
            "published_count": int(published),
            "negative_feedback_count": int(negative),
            "blind_spot_count": int(blind),
            "policy": policy,
        }

    @staticmethod
    def _candidate_kind(sample: EvolutionSample) -> str | None:
        triggers = _load(sample.trigger_codes_json, [])
        if not isinstance(triggers, list):
            triggers = []
        if sample.feedback_rating == "negative":
            if sample.feedback_reason == "accuracy":
                return "scope_guard"
            if sample.feedback_reason == "detail":
                return "chunking"
            if sample.feedback_reason == "latency":
                return "query_rewrite"
            if sample.feedback_reason == "recommendation":
                return "scope_guard"
        if "no_evidence" in triggers:
            return "alias_faq"
        if "guide_clarify" in triggers or "guide_distinct" in triggers:
            return "query_rewrite"
        if "llm_fallback" in triggers or "retrieval_fallback" in triggers or "pipeline_error" in triggers:
            return "reranker"
        return None

    @staticmethod
    def _proposal(kind: str, samples: list[EvolutionSample]) -> dict[str, Any]:
        observed_queries = list(dict.fromkeys(sample.raw_query for sample in samples if sample.raw_query))[:10]
        normalized_queries = list(dict.fromkeys(sample.normalized_query for sample in samples if sample.normalized_query))[:10]
        aliases = {
            raw: normalized
            for raw, normalized in zip(observed_queries, normalized_queries)
            if raw != normalized
        }
        runtime_rules: dict[str, Any] = {
            "query_aliases": aliases,
            "query_rewrites": {},
            "retrieval": {"top_k": 5, "candidate_k": 20},
            "scope_mode": "preserve_explicit",
            "reject_cross_scope": True,
            "reranker_mode": "resilient",
            "chunk_profile": "current",
        }
        if kind == "query_rewrite":
            runtime_rules["scope_mode"] = "append_subject"
        elif kind == "scope_guard":
            runtime_rules["scope_mode"] = "preserve_explicit"
            runtime_rules["reject_cross_scope"] = True
        elif kind == "reranker":
            runtime_rules["retrieval"] = {"top_k": 5, "candidate_k": 30}
        elif kind == "chunking":
            runtime_rules["chunk_profile"] = "balanced"
        return {
            "strategy": kind,
            "observed_queries": observed_queries,
            "normalized_queries": normalized_queries,
            "runtime_rules": runtime_rules,
            "safety_constraints": {
                "no_fact_generation": True,
                "require_published_sources": True,
                "guide_match_outputs_only": ["reuse", "distinct", "clarify"],
                "human_review_required": True,
            },
        }

    @staticmethod
    def _title(kind: str, query: str) -> str:
        labels = {
            "alias_faq": "补充问法与 FAQ 路由",
            "query_rewrite": "查询改写与上下文补全",
            "scope_guard": "景点范围隔离策略",
            "chunking": "知识分片优化策略",
            "reranker": "重排与回退策略",
        }
        return f"{labels.get(kind, kind)}：{query[:80]}"

    @staticmethod
    def _description(kind: str) -> str:
        return {
            "alias_faq": "仅增加经过审核的问法映射或 FAQ 路由，不自动生成事实答案。",
            "query_rewrite": "回放上下文与查询改写，避免把相似但不同的问题直接复用。",
            "scope_guard": "加强景点、目标和受众范围约束，降低跨景点错误复用。",
            "chunking": "以离线回放验证分片边界和证据支持率，发布前仍需索引刷新。",
            "reranker": "调整候选数量和重排回退路径，保留稳定顺序安全回退。",
        }.get(kind, "由问答信号生成的待审核检索策略。")
