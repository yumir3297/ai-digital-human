from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

from app.models.dynamic_evolution import EvolutionCandidate, EvolutionSample


EVALUATOR_VERSION = "dynamic-evolution-observational-v2"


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
        baseline = self._aggregate(baseline_rows)
        reasons = ["candidate_behavior_not_executed", "live_or_labelled_validation_required"]
        metrics = {
            "sample_count": len(samples),
            "gate": {"passed": not reasons, "reasons": reasons},
            "evaluation_mode": "observational-sample-summary",
            "validated": False,
            "limitations": [
                "仅统计已记录样本；未执行候选策略，也未测量候选效果。",
                "缺少真实或带标注对照验证，不能用于候选审批或发布。",
            ],
        }
        return EvolutionEvaluationResult(baseline, dict(baseline), metrics, False)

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
