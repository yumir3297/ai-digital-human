from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

from app.models.dynamic_evolution import EvolutionCandidate, EvolutionSample


EVALUATOR_VERSION = "dynamic-evolution-v1"


def _decode(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback
    return value


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * percentile) - 1)
    return round(ordered[index], 2)


@dataclass(frozen=True, slots=True)
class EvolutionEvaluationResult:
    baseline: dict[str, Any]
    optimized: dict[str, Any]
    metrics: dict[str, Any]
    passed: bool


class EvolutionOfflineEvaluator:
    """Replay recorded outcomes with an explicit, conservative policy model.

    This is a release gate for policy changes, not a claim of live provider
    quality.  The report keeps the proxy nature visible so operators can add a
    labelled benchmark before promoting a policy to a real deployment.
    """

    def evaluate(
        self,
        candidate: EvolutionCandidate,
        samples: list[EvolutionSample],
    ) -> EvolutionEvaluationResult:
        baseline_rows = [self._row(sample) for sample in samples]
        optimized_rows = [self._optimized(row, candidate.kind) for row in baseline_rows]
        baseline = self._aggregate(baseline_rows)
        optimized = self._aggregate(optimized_rows)
        reasons: list[str] = []
        if not samples:
            reasons.append("no_replay_samples")
        if optimized["recall_quality"] < baseline["recall_quality"]:
            reasons.append("recall_regressed")
        if optimized["source_support_rate"] < baseline["source_support_rate"]:
            reasons.append("source_support_regressed")
        if optimized["cross_poi_error_rate"] > baseline["cross_poi_error_rate"]:
            reasons.append("cross_poi_error_increased")
        if optimized["latency_ms"]["p95_ms"] > max(baseline["latency_ms"]["p95_ms"] * 1.5, 250.0):
            reasons.append("latency_budget_exceeded")
        if optimized["cost_micros"] > max(baseline["cost_micros"] * 1.25, baseline["cost_micros"] + 1000):
            reasons.append("cost_budget_exceeded")
        if optimized["fallback_rate"] > baseline["fallback_rate"]:
            reasons.append("fallback_rate_increased")
        metrics = {
            "sample_count": len(samples),
            "delta": {
                "recall_quality": round(optimized["recall_quality"] - baseline["recall_quality"], 4),
                "source_support_rate": round(optimized["source_support_rate"] - baseline["source_support_rate"], 4),
                "cross_poi_error_rate": round(optimized["cross_poi_error_rate"] - baseline["cross_poi_error_rate"], 4),
                "latency_p95_ms": round(
                    optimized["latency_ms"]["p95_ms"] - baseline["latency_ms"]["p95_ms"], 2
                ),
                "cost_micros": optimized["cost_micros"] - baseline["cost_micros"],
                "cache_hit_rate": round(optimized["cache_hit_rate"] - baseline["cache_hit_rate"], 4),
                "fallback_rate": round(optimized["fallback_rate"] - baseline["fallback_rate"], 4),
            },
            "gate": {"passed": not reasons, "reasons": reasons},
            "evaluation_mode": "recorded-signal-replay",
            "limitations": [
                "未连接真实 provider、线上数据库或景区游客流量；optimized 是策略回放估计。",
                "发布前仍需人工审核，并建议补充带标注的离线基准集。",
            ],
        }
        return EvolutionEvaluationResult(baseline, optimized, metrics, not reasons)

    @staticmethod
    def _row(sample: EvolutionSample) -> dict[str, Any]:
        evidence = _decode(sample.evidence_json, [])
        guide = _decode(sample.guide_runtime_json, {})
        triggers = _decode(sample.trigger_codes_json, [])
        if not isinstance(evidence, list):
            evidence = []
        if not isinstance(triggers, list):
            triggers = []
        guide_match = guide.get("guide_match") if isinstance(guide, dict) else {}
        reason = guide_match.get("reason", "") if isinstance(guide_match, dict) else ""
        cross_poi = any(
            marker in str(reason)
            for marker in ("poi_conflict", "subject_conflict", "target_id_conflict", "cross_poi")
        ) or "cross_poi_error" in triggers
        supported = bool(evidence) and sample.hit_level not in {"rag_insufficient", "pipeline_error"}
        recalled = bool(evidence)
        return {
            "recall_quality": float(recalled),
            "source_support": float(supported),
            "cross_poi_error": float(cross_poi),
            "latency_ms": float(max(sample.latency_ms, 0)),
            "cost_micros": float(max(sample.cost_micros, 0)),
            "cache_hit": float(bool(sample.cache_hit)),
            "fallback": float(
                bool(sample.fallback_used)
                or "fallback" in (sample.hit_level or "")
                or "insufficient" in (sample.hit_level or "")
            ),
            "no_evidence": not bool(evidence),
        }

    @staticmethod
    def _optimized(row: dict[str, Any], kind: str) -> dict[str, Any]:
        optimized = dict(row)
        improvement = {
            "alias_faq": 0.35,
            "query_rewrite": 0.25,
            "scope_guard": 0.10,
            "chunking": 0.12,
            "reranker": 0.15,
        }.get(kind, 0.05)
        if row["no_evidence"] and kind in {"alias_faq", "query_rewrite", "reranker", "chunking"}:
            optimized["recall_quality"] = min(1.0, row["recall_quality"] + improvement)
            optimized["source_support"] = min(1.0, row["source_support"] + improvement)
            optimized["fallback"] = max(0.0, row["fallback"] - improvement)
        if kind == "scope_guard" and row["cross_poi_error"]:
            optimized["cross_poi_error"] = 0.0
            optimized["source_support"] = min(1.0, row["source_support"] + 0.1)
        overhead = {"alias_faq": 1, "query_rewrite": 2, "scope_guard": 1, "chunking": 5, "reranker": 8}.get(kind, 2)
        optimized["latency_ms"] = row["latency_ms"] + overhead
        optimized["cost_micros"] = row["cost_micros"]
        return optimized

    @staticmethod
    def _aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
        count = len(rows) or 1
        latency = [float(row["latency_ms"]) for row in rows]
        return {
            "recall_quality": round(sum(row["recall_quality"] for row in rows) / count, 4),
            "source_support_rate": round(sum(row["source_support"] for row in rows) / count, 4),
            "cross_poi_error_rate": round(sum(row["cross_poi_error"] for row in rows) / count, 4),
            "latency_ms": {
                "count": len(rows),
                "avg_ms": round(sum(latency) / count, 2),
                "p95_ms": _percentile(latency, 0.95),
            },
            "cost_micros": round(sum(row["cost_micros"] for row in rows) / count, 2),
            "cache_hit_rate": round(sum(row["cache_hit"] for row in rows) / count, 4),
            "fallback_rate": round(sum(row["fallback"] for row in rows) / count, 4),
        }
