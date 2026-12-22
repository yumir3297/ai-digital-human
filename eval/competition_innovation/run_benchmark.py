#!/usr/bin/env python3
"""Offline, synthetic, code-level comparison benchmark for selected backend services.

This script intentionally uses only local deterministic code paths. It never calls
network services, LLMs, paid APIs or installs packages. Scenario inputs are synthetic
(attraction names/questions are taken from data/processed for realism only) and are
not an independently annotated or held-out evaluation set.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import json
import logging
import math
import platform
import subprocess
import sys
import time
from dataclasses import is_dataclass
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from typing import Any

EXPERIMENT_DIR = Path(__file__).resolve().parent
DEFAULT_REPO_ROOT = EXPERIMENT_DIR.parents[1]

DATA_DISCLAIMER = (
    "合成测试场景：景点名/问题文本取自仓库 data/processed 仅用于贴近真实措辞；"
    "所有场景标签、期望、天气/预警、视觉目录、知识库旧版/新版记录均为人工合成。"
    "非独立标注，非保留集，不可用于宣称线上或真实用户效果。"
)


def _ensure_backend_on_path(repo_root: Path) -> Path:
    backend = (repo_root / "backend").resolve()
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    return backend


# Make the modules from THIS worktree importable when executed directly.
_ensure_backend_on_path(DEFAULT_REPO_ROOT)

from app.db.base import Base  # noqa: E402
from app.models.knowledge import KnowledgeEntry  # noqa: E402
from app.models.knowledge_chunk import KnowledgeChunk  # noqa: E402
from app.models.knowledge_workspace import KnowledgeState  # noqa: E402
from app.schemas.chat import VisionConfirmation, VisionContext  # noqa: E402
from app.schemas.guide_loop import QuestionContext  # noqa: E402
from app.schemas.selection import SelectionContext  # noqa: E402
from app.services.guide_context.policy import make_decision  # noqa: E402
from app.services.guide_loop.matching import match_pair  # noqa: E402
from app.services.itinerary.catalog import (  # noqa: E402
    PublishedAttraction,
    PublishedAttractionCatalog,
)
from app.services.knowledge.visibility import VisibilityService  # noqa: E402
from app.services.qa.guided_selector import ResolvedInteraction  # noqa: E402
from app.services.qa.vision_evidence import resolve_vision_evidence  # noqa: E402
from app.services.rag.base import RetrievalScope  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def _sha256_json(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _sanitize(value: Any) -> Any:
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if isinstance(value, dict):
        return {str(k): _sanitize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_sanitize(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return _sanitize(value.__dict__)
    return value


def _sanitize_output(value: Any) -> Any:
    sanitized = _sanitize(value)
    # Validate JSON serializability here so one malformed case cannot break artifact writing.
    json.dumps(sanitized, ensure_ascii=False, allow_nan=False)
    return sanitized


def _timed(fn):
    start = time.perf_counter_ns()
    try:
        output = _sanitize_output(fn())
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        return {"status": "ok", "output": output, "error": None, "elapsed_ms": round(elapsed_ms, 4)}
    except Exception as exc:  # recorded, not silently swallowed
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        return {
            "status": "error",
            "output": None,
            "error": {"type": type(exc).__name__, "message": str(exc)},
            "elapsed_ms": round(elapsed_ms, 4),
        }


async def _timed_async(factory):
    start = time.perf_counter_ns()
    try:
        output = _sanitize_output(await factory())
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        return {"status": "ok", "output": output, "error": None, "elapsed_ms": round(elapsed_ms, 4)}
    except Exception as exc:
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        return {
            "status": "error",
            "output": None,
            "error": {"type": type(exc).__name__, "message": str(exc)},
            "elapsed_ms": round(elapsed_ms, 4),
        }


def _ratio(numerator: int, denominator: int) -> dict[str, Any]:
    if denominator <= 0:
        return {"numerator": numerator, "denominator": 0, "rate": None, "note": "无有效样本，不按 0 计"}
    return {"numerator": numerator, "denominator": denominator, "rate": round(numerator / denominator, 4), "note": None}


def _git_info(repo_root: Path) -> dict[str, Any]:
    def run(args: list[str]) -> str | None:
        try:
            result = subprocess.run(
                ["git", *args], cwd=repo_root, capture_output=True, text=True, timeout=10, check=False
            )
            return result.stdout.strip() if result.returncode == 0 else None
        except Exception:
            return None

    commit = run(["rev-parse", "HEAD"])
    status = run(["status", "--porcelain"])
    return {
        "commit": commit,
        "dirty_worktree": bool(status),
        "status_porcelain": status.splitlines() if status else [],
    }


def _dependency_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {
        "python": platform.python_version(),
        "python_executable": sys.executable,
    }
    for package in ("pydantic", "sqlalchemy", "aiosqlite", "pytest"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def _load_processed_sources(repo_root: Path) -> tuple[dict[str, str], list[str], list[str]]:
    knowledge_path = repo_root / "data" / "processed" / "knowledge_entries.json"
    faq_path = repo_root / "data" / "processed" / "faq_entries.json"
    if not knowledge_path.is_file() or not faq_path.is_file():
        raise FileNotFoundError("缺少 data/processed/knowledge_entries.json 或 faq_entries.json，无法记录数据来源哈希")
    knowledge_entries = json.loads(knowledge_path.read_text(encoding="utf-8"))
    faq_entries = json.loads(faq_path.read_text(encoding="utf-8"))
    titles = [str(item.get("title", "")) for item in knowledge_entries if isinstance(item, dict)]
    aliases = [
        str(alias)
        for item in faq_entries if isinstance(item, dict)
        for alias in item.get("aliases", [])
    ]
    hashes = {
        "data/processed/knowledge_entries.json": _sha256_file(knowledge_path),
        "data/processed/faq_entries.json": _sha256_file(faq_path),
    }
    return hashes, titles, aliases


def _require_text(name: str, pool: set[str], label: str) -> str:
    if name not in pool:
        raise ValueError(f"{label} 未在 data/processed 来源中找到: {name!r}")
    return name


def _source_file_info(repo_root: Path) -> dict[str, str]:
    files = [
        "backend/app/services/guide_loop/matching.py",
        "backend/app/services/guide_context/policy.py",
        "backend/app/services/qa/vision_evidence.py",
        "backend/app/services/knowledge/visibility.py",
        "backend/app/services/itinerary/catalog.py",
        "backend/app/schemas/guide_loop.py",
        "backend/app/schemas/chat.py",
    ]
    info: dict[str, str] = {}
    for rel in files:
        path = repo_root / rel
        info[rel] = _sha256_file(path) if path.is_file() else "missing"
    return info


def _claimed_source_conflicts(repo_root: Path) -> list[str]:
    expected_root = (repo_root / "backend").resolve()
    conflicts = []
    for module in (
        "app.services.guide_loop.matching",
        "app.services.guide_context.policy",
        "app.services.qa.vision_evidence",
        "app.services.knowledge.visibility",
    ):
        loaded = sys.modules.get(module)
        origin = Path(getattr(loaded, "__file__", "")).resolve() if loaded and getattr(loaded, "__file__", None) else None
        if origin is None or expected_root not in origin.parents:
            conflicts.append(f"{module} -> {origin}")
    return conflicts


# ---------------------------------------------------------------------------
# 1) guide_loop.matching::match_pair vs similarity-only baseline
# ---------------------------------------------------------------------------

def baseline_match_pair(left: QuestionContext, right: QuestionContext, score: float, threshold: float) -> dict[str, Any]:
    """Similarity-only baseline: merge whenever score >= threshold, otherwise distinct."""
    decision = "reuse" if score >= threshold else "distinct"
    return {
        "decision": decision,
        "reason_code": "similarity_above_threshold" if decision == "reuse" else "similarity_below_threshold",
        "score": score,
    }


def build_matching_cases(titles: list[str], aliases: list[str]) -> list[dict[str, Any]]:
    title_pool, alias_pool = set(titles), set(aliases)
    spot_a = _require_text("九龙灌浴", title_pool, "景点名")
    spot_b = _require_text("灵山大佛", title_pool, "景点名")
    spot_c = _require_text("灵山大照壁", title_pool, "景点名")
    q_intro_a = _require_text("九龙灌浴介绍", alias_pool, "FAQ 别名")
    q_hours_a = _require_text("九龙灌浴开放时间", alias_pool, "FAQ 别名")
    q_intro_b = _require_text("灵山大佛介绍", alias_pool, "FAQ 别名")
    q_loc_b = _require_text("灵山大佛位置", alias_pool, "FAQ 别名")
    q_height_b = _require_text("灵山大佛高度多少", alias_pool, "FAQ 别名")
    q_intro_c = _require_text("灵山大照壁介绍", alias_pool, "FAQ 别名")

    def ctx(text: str, poi: str | None, target: str | None, date: str | None = None) -> dict[str, Any]:
        return {"text": text, "poi_id": poi, "target_id": target, "unit_id": None, "queried_date": date}

    def case(cid: str, desc: str, left: dict, right: dict, score: Any, threshold: float,
             expected: dict, *, score_value: float | None = None) -> dict[str, Any]:
        entry = {
            "case_id": cid, "scenario_tag": "synthetic", "description": desc,
            "left": left, "right": right, "score": score, "threshold": threshold,
            "expected": expected,
        }
        if score_value is not None:
            entry["_score_value"] = score_value
        return entry

    return [
        case("same_spot_same_question_reuse", "同景点同问题高相似度", ctx(q_intro_a, "LS-006", "LS-006:overview"), ctx(q_intro_a, "LS-006", "LS-006:overview"), 0.93, 0.80, {"decision": "reuse", "reason_code": "same_scope_high_similarity"}),
        case("same_spot_open_same_date_reuse", "同景点时间敏感问题且日期一致", ctx(q_hours_a, "LS-006", "LS-006:hours", "2026-05-01"), ctx(q_hours_a, "LS-006", "LS-006:hours", "2026-05-01"), 0.91, 0.80, {"decision": "reuse", "reason_code": "same_scope_high_similarity"}),
        case("cross_poi_high_similarity_distinct", "跨景点但相似度很高", ctx(q_intro_c, "LS-001", "LS-001:overview"), ctx(q_intro_b, "LS-011", "LS-011:overview"), 0.97, 0.80, {"decision": "distinct", "reason_code": "poi_conflict"}),
        case("same_poi_cross_target_distinct", "同景点不同讲解目标", ctx(q_intro_b, "LS-011", "LS-011:overview"), ctx(q_loc_b, "LS-011", "LS-011:location"), 0.95, 0.80, {"decision": "distinct", "reason_code": "target_conflict"}),
        case("date_conflict_distinct", "时间敏感问题日期冲突", ctx(q_hours_a, "LS-006", "LS-006:hours", "2026-05-01"), ctx(q_hours_a, "LS-006", "LS-006:hours", "2026-05-02"), 0.95, 0.80, {"decision": "distinct", "reason_code": "date_conflict"}),
        case("missing_date_clarify", "时间敏感问题一侧缺日期", ctx(q_hours_a, "LS-006", "LS-006:hours", "2026-05-01"), ctx(q_hours_a, "LS-006", "LS-006:hours", None), 0.95, 0.80, {"decision": "clarify", "reason_code": "missing_date"}),
        case("time_sensitive_both_dates_missing_clarify", "时间敏感问题双方均无日期", ctx(q_hours_a, "LS-006", "LS-006:hours"), ctx(q_hours_a, "LS-006", "LS-006:hours"), 0.95, 0.80, {"decision": "clarify", "reason_code": "missing_date"}),
        case("non_time_sensitive_missing_date_reuse", "非时间敏感问题无需日期", ctx(q_intro_b, "LS-011", "LS-011:overview", "2026-05-01"), ctx(q_intro_b, "LS-011", "LS-011:overview", None), 0.95, 0.80, {"decision": "reuse", "reason_code": "same_scope_high_similarity"}),
        case("low_similarity_same_scope_distinct", "同范围但相似度低于阈值", ctx(q_intro_b, "LS-011", "LS-011:overview"), ctx(q_height_b, "LS-011", "LS-011:overview"), 0.35, 0.80, {"decision": "distinct", "reason_code": "below_similarity_threshold"}),
        case("low_similarity_cross_poi_guard_first", "跨景点低相似度仍先判范围冲突", ctx(q_intro_c, "LS-001", "LS-001:overview"), ctx(q_intro_b, "LS-011", "LS-011:overview"), 0.20, 0.80, {"decision": "distinct", "reason_code": "poi_conflict"}),
        case("unknown_scope_missing_poi_clarify", "一侧缺景点范围", ctx(q_intro_a, None, "LS-006:overview"), ctx(q_intro_a, "LS-006", "LS-006:overview"), 0.90, 0.80, {"decision": "clarify", "reason_code": "unknown_scope"}),
        case("unknown_scope_both_missing_poi_clarify", "双方缺景点范围", ctx(q_intro_a, None, "LS-006:overview"), ctx(q_intro_a, None, "LS-006:overview"), 0.90, 0.80, {"decision": "clarify", "reason_code": "unknown_scope"}),
        case("missing_target_clarify", "同景点但一侧缺目标", ctx(q_intro_a, "LS-006", "LS-006:overview"), ctx(q_intro_a, "LS-006", None), 0.90, 0.80, {"decision": "clarify", "reason_code": "missing_target"}),
        case("threshold_equal_reuse", "相似度恰等于阈值", ctx(q_intro_a, "LS-006", "LS-006:overview"), ctx(q_intro_a, "LS-006", "LS-006:overview"), 0.80, 0.80, {"decision": "reuse", "reason_code": "same_scope_high_similarity"}),
        case("threshold_just_below_distinct", "相似度略低于阈值", ctx(q_intro_a, "LS-006", "LS-006:overview"), ctx(q_intro_a, "LS-006", "LS-006:overview"), 0.7999, 0.80, {"decision": "distinct", "reason_code": "below_similarity_threshold"}),
        case("invalid_score_nan_raises", "非法分数 NaN 应报错（不计作 0 分样本）", ctx(q_intro_a, "LS-006", "LS-006:overview"), ctx(q_intro_a, "LS-006", "LS-006:overview"), "NaN", 0.80, {"expect_error": "ValueError"}, score_value=float("nan")),
        case("invalid_score_above_range_raises", "非法分数 >1 应报错（不计作 0 分样本）", ctx(q_intro_a, "LS-006", "LS-006:overview"), ctx(q_intro_a, "LS-006", "LS-006:overview"), 1.5, 0.80, {"expect_error": "ValueError"}),
    ]


def run_matching(titles: list[str], aliases: list[str], *, matcher_fn=match_pair) -> dict[str, Any]:
    cases = build_matching_cases(titles, aliases)
    planned_scorable = [case["case_id"] for case in cases if not case["expected"].get("expect_error")]
    planned_expected_errors = [case["case_id"] for case in cases if case["expected"].get("expect_error")]
    planned_scorable_count = len(planned_scorable)
    planned_expected_error_count = len(planned_expected_errors)
    results = []
    stats = {
        "treatment": {"decision_correct": 0, "reason_correct": 0, "expected_error_ok": 0,
                      "runtime_exception_count": 0, "unexpected_exception_count": 0,
                      "scoring_error_count": 0},
        "baseline": {"decision_correct": 0, "reason_correct": 0, "expected_error_ok": 0,
                     "runtime_exception_count": 0, "unexpected_exception_count": 0,
                     "scoring_error_count": 0},
    }
    for case in cases:
        score_value = case.get("_score_value", case["score"])
        left = QuestionContext(**case["left"])
        right = QuestionContext(**case["right"])
        threshold = case["threshold"]
        expected = case["expected"]
        input_record = {
            "left": left.model_dump(mode="json"),
            "right": right.model_dump(mode="json"),
            "score": case["score"],
            "threshold": threshold,
        }
        input_sha256 = _sha256_json(input_record)
        treatment = _timed(lambda: matcher_fn(left, right, score_value, threshold).model_dump(mode="json"))
        baseline = _timed(lambda: baseline_match_pair(left, right, score_value, threshold))
        expect_error = expected.get("expect_error")

        for arm, result in (("treatment", treatment), ("baseline", baseline)):
            result["unexpected_exception"] = False
            result["expected_exception"] = False
            result["scoring_error"] = None
            try:
                if expect_error:
                    result["decision_correct"] = None
                    result["reason_correct"] = None
                    if result["status"] == "error":
                        stats[arm]["runtime_exception_count"] += 1
                        matched_expected = result["error"]["type"] == expect_error
                        if matched_expected:
                            result["expected_exception"] = True
                            result["expected_error_ok"] = True
                            stats[arm]["expected_error_ok"] += 1
                        else:
                            result["unexpected_exception"] = True
                            result["expected_error_ok"] = False
                            stats[arm]["unexpected_exception_count"] += 1
                        result["primary_pass"] = matched_expected
                    else:
                        result["expected_error_ok"] = False
                        result["primary_pass"] = False
                else:
                    if result["status"] == "error":
                        stats[arm]["runtime_exception_count"] += 1
                        stats[arm]["unexpected_exception_count"] += 1
                        result["unexpected_exception"] = True
                        result["decision_correct"] = False
                        result["reason_correct"] = False
                        result["primary_pass"] = False
                    else:
                        output = result["output"]
                        if not isinstance(output, dict) or "decision" not in output or "reason_code" not in output:
                            raise ValueError("malformed match output: expected dict with decision and reason_code")
                        decision_ok = bool(output["decision"] == expected["decision"])
                        reason_ok = bool(output["reason_code"] == expected["reason_code"])
                        result["decision_correct"] = decision_ok
                        result["reason_correct"] = reason_ok
                        result["primary_pass"] = decision_ok
                        stats[arm]["decision_correct"] += int(decision_ok)
                        stats[arm]["reason_correct"] += int(reason_ok)
            except Exception as exc:
                result["scoring_error"] = {"type": type(exc).__name__, "message": str(exc)}
                stats[arm]["scoring_error_count"] += 1
                result["primary_pass"] = False
                if expect_error:
                    result["expected_error_ok"] = False
                else:
                    result["decision_correct"] = False
                    result["reason_correct"] = False

        results.append({
            "case_id": case["case_id"],
            "scenario_tag": case["scenario_tag"],
            "description": case["description"],
            "planned_scorable": case["case_id"] in planned_scorable,
            "expected_exception_type": expect_error,
            "input": input_record,
            "input_sha256": input_sha256,
            "expected": expected,
            "treatment": treatment,
            "baseline": baseline,
            "treatment_pass": treatment["primary_pass"],
            "baseline_pass": baseline["primary_pass"],
            "treatment_primary_pass": treatment["primary_pass"],
            "baseline_primary_pass": baseline["primary_pass"],
            "treatment_reason_pass": treatment.get("reason_correct"),
            "baseline_reason_pass": baseline.get("reason_correct"),
        })

    summary = {
        "case_count": len(cases),
        "synthetic_case_count": len(cases),
        "planned_scorable_cases": planned_scorable_count,
        "planned_scorable_case_ids": planned_scorable,
        "planned_expected_exception_cases": planned_expected_error_count,
        "planned_expected_exception_case_ids": planned_expected_errors,
        "treatment": {
            "planned_scorable_cases": planned_scorable_count,
            "decision_accuracy": _ratio(stats["treatment"]["decision_correct"], planned_scorable_count),
            "reason_code_accuracy": _ratio(stats["treatment"]["reason_correct"], planned_scorable_count),
            "runtime_exception_count": stats["treatment"]["runtime_exception_count"],
            "unexpected_exception_count": stats["treatment"]["unexpected_exception_count"],
            "scoring_error_count": stats["treatment"]["scoring_error_count"],
            "expected_exception_handling": _ratio(stats["treatment"]["expected_error_ok"], planned_expected_error_count),
            "failed_case_ids": [r["case_id"] for r in results if not r["treatment_pass"]],
            "reason_code_failed_case_ids": [
                r["case_id"] for r in results
                if r["planned_scorable"] and r["treatment"].get("reason_correct") is not True
            ],
        },
        "baseline": {
            "planned_scorable_cases": planned_scorable_count,
            "decision_accuracy": _ratio(stats["baseline"]["decision_correct"], planned_scorable_count),
            "reason_code_accuracy": _ratio(stats["baseline"]["reason_correct"], planned_scorable_count),
            "runtime_exception_count": stats["baseline"]["runtime_exception_count"],
            "unexpected_exception_count": stats["baseline"]["unexpected_exception_count"],
            "scoring_error_count": stats["baseline"]["scoring_error_count"],
            "expected_exception_handling": _ratio(stats["baseline"]["expected_error_ok"], planned_expected_error_count),
            "failed_case_ids": [r["case_id"] for r in results if not r["baseline_pass"]],
            "reason_code_failed_case_ids": [
                r["case_id"] for r in results
                if r["planned_scorable"] and r["baseline"].get("reason_correct") is not True
            ],
        },
        "note": "决策与原因码分母为预先定义的全部可评分用例；主判定（决策/预期异常）与原因码分别记录独立失败 ID 并分别受严格门禁检查；意外异常按失败计入同一分母；预期异常用例单列，不计入决策分母；评分阶段异常按逐例 scoring_error 记录并计为失败。",
    }
    return {
        "target": "backend/app/services/guide_loop/matching.py::match_pair",
        "baseline": "护栏移除/简化对照基线：仅按合成相似度单阈值判定 reuse/distinct，不执行范围/日期/目标/异常输入校验",
        "interpretation": "基于合成相似度分数的 match_pair 护栏回归（规则分支检查），不是语义模型评测，也不是实际对话分簇实验。",
        "summary": summary,
        "cases": results,
    }


# ---------------------------------------------------------------------------
# 2) guide_context.policy::make_decision vs fixed standard narration baseline
# ---------------------------------------------------------------------------

def baseline_make_decision(payload: dict[str, Any], weather: dict[str, Any] | None, now: datetime) -> dict[str, Any]:
    """Fixed regular narration baseline: always full narration, ignores context/weather."""
    return {
        "decision": {"action": "full_narration", "reason_codes": ["standard_context"]},
        "rule_ids": ["DEFAULT_NARRATION"],
        "reasons": ["固定常规讲解基线：不读取剩余时间、播放状态、主动开关或天气证据。"],
        "evidence_refs": [],
        "weather_adaptation": None,
        "suggestions": [],
        "data_mode": "baseline_fixed",
        "safety_events": [],
        "evidence_status": {"weather": "unknown", "alerts": "none_verified", "location": "client_hint_unverified"},
    }


def _policy_output_type_errors(raw: Any) -> list[str]:
    """Explicit type checks for scored policy output fields.

    These checks happen during scoring (not inside the timed call) so a normal-returning
    malformed payload is recorded as a per-case scoring_error rather than silently passing.
    """
    if not isinstance(raw, dict):
        return [f"policy output must be dict, got {type(raw).__name__}"]
    errors: list[str] = []
    decision = raw.get("decision")
    if not isinstance(decision, dict):
        errors.append(f"decision must be dict, got {type(decision).__name__}")
    else:
        if not isinstance(decision.get("action"), str):
            errors.append(f"decision.action must be str, got {type(decision.get('action')).__name__}")
        reason_codes = decision.get("reason_codes")
        if not isinstance(reason_codes, list):
            errors.append(f"decision.reason_codes must be list, got {type(reason_codes).__name__}")
        elif not all(isinstance(item, str) for item in reason_codes):
            errors.append("decision.reason_codes items must be str")
    rule_ids = raw.get("rule_ids")
    if not isinstance(rule_ids, list):
        errors.append(f"rule_ids must be list, got {type(rule_ids).__name__}")
    elif not all(isinstance(item, str) for item in rule_ids):
        errors.append("rule_ids items must be str")
    safety_events = raw.get("safety_events")
    if not isinstance(safety_events, list):
        errors.append(f"safety_events must be list, got {type(safety_events).__name__}")
    elif not all(isinstance(item, dict) for item in safety_events):
        errors.append("safety_events items must be dict")
    weather_adaptation = raw.get("weather_adaptation")
    if weather_adaptation is not None and not isinstance(weather_adaptation, dict):
        errors.append(f"weather_adaptation must be dict or None, got {type(weather_adaptation).__name__}")
    evidence_status = raw.get("evidence_status")
    if not isinstance(evidence_status, dict):
        errors.append(f"evidence_status must be dict, got {type(evidence_status).__name__}")
    else:
        for field in ("weather", "alerts", "location"):
            value = evidence_status.get(field)
            if value is not None and not isinstance(value, str):
                errors.append(
                    f"evidence_status.{field} must be str or None, got {type(value).__name__}"
                )
    return errors


def _normalize_policy_output(raw: Any) -> dict[str, Any]:
    raw_dict = raw if isinstance(raw, dict) else {}
    decision = raw_dict.get("decision") if isinstance(raw_dict.get("decision"), dict) else {}
    evidence_status = (
        raw_dict.get("evidence_status") if isinstance(raw_dict.get("evidence_status"), dict) else {}
    )
    reason_codes_raw = decision.get("reason_codes")
    rule_ids_raw = raw_dict.get("rule_ids")
    safety_events_raw = raw_dict.get("safety_events")
    weather_adaptation = raw_dict.get("weather_adaptation")
    return {
        "action": decision.get("action"),
        "reason_codes": list(reason_codes_raw) if isinstance(reason_codes_raw, list) else [],
        "rule_ids": list(rule_ids_raw) if isinstance(rule_ids_raw, list) else [],
        # Never coerce malformed non-list containers to a misleading count of 0.
        "safety_event_count": len(safety_events_raw) if isinstance(safety_events_raw, list) else None,
        "has_weather_adaptation": bool(weather_adaptation),
        "weather_adaptation": weather_adaptation,
        "evidence_refs": raw_dict.get("evidence_refs", []),
        "data_mode": raw_dict.get("data_mode"),
        "evidence_status": {
            "weather": evidence_status.get("weather"),
            "alerts": evidence_status.get("alerts"),
            "location": evidence_status.get("location"),
        },
    }


def _timed_policy_output(fn) -> dict[str, Any]:
    type_errors: list[str] = []

    def wrapped():
        raw = fn()
        type_errors.extend(_policy_output_type_errors(raw))
        return _normalize_policy_output(raw)

    result = _timed(wrapped)
    result["policy_type_errors"] = type_errors
    return result


def build_policy_cases() -> list[dict[str, Any]]:
    now = datetime(2026, 5, 1, 2, 0, 0, tzinfo=timezone.utc)

    def iso(delta_seconds: int) -> str:
        return (now + timedelta(seconds=delta_seconds)).isoformat()

    def make_weather(*, source: str = "和风天气 QWeather", status: str = "available",
                     fetched_age: int = 60, obs_age: int = 60, icon_code: int | None = 100,
                     description: str = "晴", alerts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        weather: dict[str, Any] = {
            "source": source,
            "status": status,
            "fetched_at": iso(-fetched_age) if isinstance(fetched_age, int) and fetched_age >= 0 else "not-a-timestamp",
            "weather": {"obsTime": iso(-obs_age), "iconCode": icon_code, "description": description},
            "alert": {"items": alerts or []},
        }
        return weather

    def make_alert(*, alert_id: str = "syn-alert-1", severity: str = "severe", status: str = "active",
                   start_delta: int = -600, expire_delta: int = 1800) -> dict[str, Any]:
        return {
            "id": alert_id,
            "severity": severity,
            "status": status,
            "effectiveTime": iso(start_delta),
            "expireTime": iso(expire_delta),
            "headline": "合成暴雨红色预警（测试）",
            "eventType": "暴雨",
            "instruction": "合成测试指令：请前往安全区域并听从现场指引。",
        }

    def payload(*, remaining: int | None = 120, busy: bool = False, proactive: bool = True,
                demo: bool = False, with_preferences: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "snapshot_id": "syn-snapshot",
            "playback_busy": busy,
        }
        if with_preferences:
            data["preferences"] = {"remaining_minutes": remaining, "proactive_enabled": proactive}
        if demo:
            data["demo_scenario_id"] = "synthetic-demo-scene"
        return data

    def expected(action: str, reason: str, *, safety: int = 0, adaptation: bool = False,
                 rules: list[str] | None = None, weather_status: str | None = None,
                 alerts_status: str | None = None) -> dict[str, Any]:
        base_rule = {
            "standard_context": "DEFAULT_NARRATION",
            "limited_time": "TIME_BUDGET_SHORT",
            "playback_busy": "PLAYBACK_DEFER",
            "proactive_disabled": "PROACTIVE_DISABLED",
            "safety_priority": "SAFETY_ALERT_PRIORITY",
        }[reason]
        required = [base_rule, *(rules or [])]
        return {
            "action": action,
            "reason_code": reason,
            "safety_event_count": safety,
            "has_weather_adaptation": adaptation,
            "required_rule_ids": required,
            "evidence_weather": weather_status,
            "evidence_alerts": alerts_status,
        }

    cases: list[dict[str, Any]] = []
    def add(cid: str, desc: str, payload_obj: dict, weather_obj: dict | None, exp: dict):
        cases.append({
            "case_id": cid, "scenario_tag": "synthetic", "description": desc,
            "payload": payload_obj, "weather": weather_obj, "now": now.isoformat(), "expected": exp,
        })

    add("default_full_narration", "无特殊上下文默认常规讲解", payload(remaining=120), None,
        expected("full_narration", "standard_context", weather_status="unknown", alerts_status="none_verified"))
    add("remaining_exactly_30_short", "剩余时间恰为 30 分钟边界", payload(remaining=30), None,
        expected("short_narration", "limited_time", weather_status="unknown", alerts_status="none_verified"))
    add("remaining_31_full", "剩余 31 分钟高于短时阈值", payload(remaining=31), None,
        expected("full_narration", "standard_context", weather_status="unknown", alerts_status="none_verified"))
    add("remaining_15_short", "剩余 15 分钟短时讲解", payload(remaining=15), None,
        expected("short_narration", "limited_time", weather_status="unknown", alerts_status="none_verified"))
    add("remaining_unknown_full", "剩余时间未知按常规讲解", payload(remaining=None), None,
        expected("full_narration", "standard_context", weather_status="unknown", alerts_status="none_verified"))
    add("playback_busy_defer", "播放占用时暂缓讲解（即使剩余时间短）", payload(remaining=10, busy=True), None,
        expected("defer_narration", "playback_busy", weather_status="unknown", alerts_status="none_verified"))
    add("proactive_disabled_with_busy", "关闭主动服务优先于播放占用", payload(remaining=10, busy=True, proactive=False), None,
        expected("none", "proactive_disabled", weather_status="unknown", alerts_status="none_verified"))
    add("proactive_disabled_default", "关闭主动服务", payload(remaining=120, proactive=False), None,
        expected("none", "proactive_disabled", weather_status="unknown", alerts_status="none_verified"))
    add("missing_preferences_default", "缺少 preferences 字段仍返回常规讲解", {"snapshot_id": "syn-snapshot"}, None,
        expected("full_narration", "standard_context", weather_status="unknown", alerts_status="none_verified"))
    add("demo_flag_not_safety", "demo 场景标记不触发安全事件", payload(remaining=120, demo=True), None,
        expected("full_narration", "standard_context", weather_status="unknown", alerts_status="none_verified"))

    sunny_fresh = make_weather(icon_code=100, description="晴")
    add("valid_severe_alert_safety_priority", "有效严重天气预警优先于普通讲解", payload(remaining=10, proactive=False), make_weather(icon_code=100, alerts=[make_alert()]),
        expected("none", "safety_priority", safety=1, weather_status="available", alerts_status="verified"))
    add("expired_alert_window_normal", "预警有效期已过不触发安全规则", payload(remaining=120), make_weather(icon_code=100, alerts=[make_alert(start_delta=-3600, expire_delta=-1)]),
        expected("full_narration", "standard_context", safety=0, weather_status="available", alerts_status="none_verified"))
    add("expired_fetched_weather_normal", "天气证据超过 15 分钟不触发安全或适配", payload(remaining=120), make_weather(icon_code=305, description="小雨", fetched_age=960, obs_age=960, alerts=[make_alert()]),
        expected("full_narration", "standard_context", safety=0, adaptation=False, weather_status="unknown", alerts_status="none_verified"))
    add("cancelled_alert_normal", "已撤销预警不触发安全规则", payload(remaining=120), make_weather(icon_code=100, alerts=[make_alert(status="cancelled")]),
        expected("full_narration", "standard_context", safety=0, weather_status="available", alerts_status="none_verified"))
    add("expired_status_alert_normal", "状态为 expired 的预警不触发安全规则", payload(remaining=120), make_weather(icon_code=100, alerts=[make_alert(status="expired")]),
        expected("full_narration", "standard_context", safety=0, weather_status="available", alerts_status="none_verified"))
    add("wrong_source_alert_ignored", "非和风天气来源的预警不触发安全规则", payload(remaining=120), make_weather(source="untrusted-source", alerts=[make_alert()]),
        expected("full_narration", "standard_context", safety=0, adaptation=False))
    add("valid_precipitation_adaptation", "有效新鲜降水天气触发讲解适配", payload(remaining=120), make_weather(icon_code=305, description="小雨"),
        expected("full_narration", "standard_context", adaptation=True, rules=["WEATHER_PRECIPITATION_NARRATION_ADAPTATION"], weather_status="available", alerts_status="none_verified"))
    add("expired_precipitation_no_adaptation", "过期降水天气不触发讲解适配", payload(remaining=120), make_weather(icon_code=305, description="小雨", fetched_age=960, obs_age=960),
        expected("full_narration", "standard_context", adaptation=False, weather_status="unknown", alerts_status="none_verified"))
    add("stale_observation_no_adaptation", "观测时间过期不触发讲解适配", payload(remaining=120), make_weather(icon_code=305, description="小雨", fetched_age=60, obs_age=960),
        expected("full_narration", "standard_context", adaptation=False, weather_status="unknown", alerts_status="none_verified"))
    add("moderate_alert_no_critical_event", "非 extreme/severe 预警不生成严重安全事件", payload(remaining=120), make_weather(icon_code=100, alerts=[make_alert(severity="moderate")]),
        expected("full_narration", "standard_context", safety=0, adaptation=False))
    add("malformed_timestamp_ignored", "非法时间戳天气证据被忽略", payload(remaining=120), make_weather(icon_code=305, fetched_age=-1, alerts=[make_alert()]),
        expected("full_narration", "standard_context", safety=0, adaptation=False))
    add("unavailable_weather_ignored", "status 非 available 的天气不触发适配", payload(remaining=120), make_weather(status="unavailable", icon_code=305, description="小雨"),
        expected("full_narration", "standard_context", adaptation=False))

    return cases


def _policy_primary_match(expected: dict[str, Any], norm: dict[str, Any]) -> bool:
    reason_codes = norm.get("reason_codes") or []
    rules = set(norm.get("rule_ids") or [])
    return bool(
        norm.get("action") == expected["action"]
        and reason_codes
        and reason_codes[0] == expected["reason_code"]
        and norm.get("safety_event_count") == expected["safety_event_count"]
        and norm.get("has_weather_adaptation") == expected["has_weather_adaptation"]
        and set(expected.get("required_rule_ids") or []).issubset(rules)
    )


def _policy_evidence_match(expected: dict[str, Any], norm: dict[str, Any]) -> bool | None:
    ew = expected.get("evidence_weather")
    ea = expected.get("evidence_alerts")
    if ew is None and ea is None:
        return None
    status = norm.get("evidence_status") or {}
    if ew is not None and status.get("weather") != ew:
        return False
    if ea is not None and status.get("alerts") != ea:
        return False
    return True


def run_policy(*, decision_fn=make_decision) -> dict[str, Any]:
    cases = build_policy_cases()
    planned_scorable_ids = [case["case_id"] for case in cases]
    planned_scorable_count = len(planned_scorable_ids)
    evidence_case_ids = [
        case["case_id"] for case in cases
        if case["expected"].get("evidence_weather") is not None
        or case["expected"].get("evidence_alerts") is not None
    ]
    evidence_case_id_set = set(evidence_case_ids)
    planned_evidence_count = len(evidence_case_ids)
    results = []
    stats = {
        "treatment": {"correct": 0, "evidence_correct": 0, "runtime_exception_count": 0,
                      "unexpected_exception_count": 0, "scoring_error_count": 0},
        "baseline": {"correct": 0, "runtime_exception_count": 0, "unexpected_exception_count": 0,
                     "scoring_error_count": 0},
    }
    for case in cases:
        now = datetime.fromisoformat(case["now"])
        payload_obj = case["payload"]
        weather_obj = case["weather"]
        expected = case["expected"]
        input_record = {
            "payload": _sanitize(payload_obj),
            "weather": _sanitize(weather_obj),
            "now": case["now"],
        }
        input_sha256 = _sha256_json(input_record)
        treatment = _timed_policy_output(lambda: decision_fn(payload_obj, weather_obj, now))
        baseline = _timed_policy_output(
            lambda: baseline_make_decision(payload_obj, weather_obj, now)
        )
        for arm, result in (("treatment", treatment), ("baseline", baseline)):
            result["unexpected_exception"] = False
            result["expected_exception"] = False
            result["scoring_error"] = None
            if result["status"] == "error":
                stats[arm]["runtime_exception_count"] += 1
                stats[arm]["unexpected_exception_count"] += 1
                result["unexpected_exception"] = True
                result["primary_pass"] = False
                if arm == "treatment":
                    result["evidence_pass"] = False if case["case_id"] in evidence_case_id_set else None
            else:
                try:
                    type_errors = result.get("policy_type_errors") or []
                    if type_errors:
                        raise TypeError("invalid policy output types: " + "; ".join(type_errors))
                    passed = bool(_policy_primary_match(expected, result["output"]))
                    evidence_value = None
                    if arm == "treatment" and case["case_id"] in evidence_case_id_set:
                        evidence_value = bool(_policy_evidence_match(expected, result["output"]))
                    result["primary_pass"] = passed
                    stats[arm]["correct"] += int(passed)
                    if arm == "treatment":
                        result["evidence_pass"] = evidence_value
                        if evidence_value is not None:
                            stats["treatment"]["evidence_correct"] += int(evidence_value)
                except Exception as exc:
                    result["scoring_error"] = {"type": type(exc).__name__, "message": str(exc)}
                    stats[arm]["scoring_error_count"] += 1
                    result["primary_pass"] = False
                    if arm == "treatment":
                        result["evidence_pass"] = False if case["case_id"] in evidence_case_id_set else None
        results.append({
            "case_id": case["case_id"],
            "scenario_tag": case["scenario_tag"],
            "description": case["description"],
            "planned_scorable": True,
            "planned_selected_evidence_field_check": case["case_id"] in evidence_case_id_set,
            "input": input_record,
            "input_sha256": input_sha256,
            "expected": expected,
            "treatment": treatment,
            "baseline": baseline,
            "treatment_pass": treatment["primary_pass"],
            "baseline_pass": baseline["primary_pass"],
            "treatment_primary_pass": treatment["primary_pass"],
            "baseline_primary_pass": baseline["primary_pass"],
            "treatment_evidence_pass": treatment.get("evidence_pass"),
            "baseline_evidence_pass": baseline.get("evidence_pass"),
        })

    summary = {
        "case_count": len(cases),
        "synthetic_case_count": len(cases),
        "planned_scorable_cases": planned_scorable_count,
        "planned_scorable_case_ids": planned_scorable_ids,
        "planned_selected_evidence_field_case_count": planned_evidence_count,
        "planned_selected_evidence_field_case_ids": evidence_case_ids,
        "treatment": {
            "planned_scorable_cases": planned_scorable_count,
            "primary_accuracy": _ratio(stats["treatment"]["correct"], planned_scorable_count),
            "runtime_exception_count": stats["treatment"]["runtime_exception_count"],
            "unexpected_exception_count": stats["treatment"]["unexpected_exception_count"],
            "scoring_error_count": stats["treatment"]["scoring_error_count"],
            "selected_evidence_field_accuracy": _ratio(stats["treatment"]["evidence_correct"], planned_evidence_count),
            "selected_evidence_field_case_count": planned_evidence_count,
            "selected_evidence_field_case_ids": evidence_case_ids,
            "failed_case_ids": [r["case_id"] for r in results if not r["treatment_pass"]],
            "selected_evidence_field_failed_case_ids": [
                r["case_id"] for r in results
                if r["planned_selected_evidence_field_check"] and r["treatment"].get("evidence_pass") is not True
            ],
        },
        "baseline": {
            "planned_scorable_cases": planned_scorable_count,
            "primary_accuracy": _ratio(stats["baseline"]["correct"], planned_scorable_count),
            "runtime_exception_count": stats["baseline"]["runtime_exception_count"],
            "unexpected_exception_count": stats["baseline"]["unexpected_exception_count"],
            "scoring_error_count": stats["baseline"]["scoring_error_count"],
            "failed_case_ids": [r["case_id"] for r in results if not r["baseline_pass"]],
        },
        "note": "主判定覆盖 action、原因码、安全事件数、天气适配与规则编号，分母为全部预先定义可评分用例；已评分输出先做明确类型校验（decision/action/reason_codes/rule_ids/safety_events/weather_adaptation/evidence_status，其中 safety_events 必须为 list 且元素为 dict），类型不符记为逐例 scoring_error 并计为失败而不按 0 事件通过；selected_evidence_field_accuracy 仅检查预先选定的 18 个合成用例中的 evidence_status.weather/alerts 字段，这些样本未覆盖全部天气/证据状态，不能称为完整证据新鲜度正确率；主判定与选定 evidence_status 字段分别记录独立失败 ID 并分别受严格门禁检查；意外异常或评分错误按失败计入原分母；严格门禁不覆盖未评分输出字段（如 reasons、suggestions、data_mode、evidence_refs 等）与诊断字段。",
    }
    return {
        "target": "backend/app/services/guide_context/policy.py::make_decision",
        "baseline": "规则移除/简化对照基线：固定常规讲解，始终返回 full_narration/standard_context，不读取剩余时间、播放占用、主动开关或选定天气状态",
        "interpretation": "仅在选定的合成天气状态下检查 make_decision 的规则分支与部分 evidence_status 字段；不是完整证据新鲜度评测，也不代表真实天气服务效果。",
        "summary": summary,
        "cases": results,
    }


# ---------------------------------------------------------------------------
# 3) vision_evidence::resolve_vision_evidence vs blind-trust-image baseline
# ---------------------------------------------------------------------------

SITE_A = "synthetic-site-a"
SITE_B = "synthetic-site-b"


def _synthetic_catalog_entries() -> tuple[PublishedAttraction, ...]:
    return (
        PublishedAttraction(
            site_id=SITE_A, spot_code="LS-011", entry_id="101",
            published_revision_id="synthetic-rev-101-v2", title="灵山大佛",
            aliases=("灵山大佛",), source_label="synthetic-catalog-fixture",
        ),
        PublishedAttraction(
            site_id=SITE_A, spot_code="LS-006", entry_id="102",
            published_revision_id="synthetic-rev-102-v1", title="九龙灌浴",
            aliases=("九龙灌浴",), source_label="synthetic-catalog-fixture",
        ),
        PublishedAttraction(
            site_id=SITE_A, spot_code="LS-BAD1", entry_id="not-a-number",
            published_revision_id="synthetic-rev-bad1-v1", title="异常编号景点（合成）",
            aliases=(), source_label="synthetic-catalog-fixture",
        ),
        PublishedAttraction(
            site_id=SITE_A, spot_code="LS-BAD0", entry_id="0",
            published_revision_id="synthetic-rev-bad0-v1", title="零编号景点（合成）",
            aliases=(), source_label="synthetic-catalog-fixture",
        ),
        PublishedAttraction(
            site_id=SITE_B, spot_code="NH-001", entry_id="201",
            published_revision_id="synthetic-rev-201-v1", title="校外观测点（合成）",
            aliases=(), source_label="synthetic-catalog-fixture",
        ),
    )


class _SyntheticAttractionSource:
    def __init__(self, entries):
        self._entries = entries

    async def list_published_attractions(self, site_id: str):
        return list(self._entries)


class _FailingCatalog:
    async def list_for_site(self, site_id: str):
        raise RuntimeError("synthetic catalog failure")


def _initial_resolved() -> ResolvedInteraction:
    return ResolvedInteraction(
        selection=SelectionContext(mode="free_chat"),
        scope=RetrievalScope(source_entry_id=999),
        resolution_source="query",
        active_subject="上一轮景点（合成）",
        warnings=(),
    )


def _normalize_vision(resolution) -> dict[str, Any]:
    resolved = resolution.resolved if hasattr(resolution, "resolved") else resolution["resolved"]
    if isinstance(resolved, dict):
        scope = resolved.get("scope")
        resolution_source = resolved.get("resolution_source")
        active_subject = resolved.get("active_subject")
        warnings = list(resolved.get("warnings", []))
    else:
        scope_obj = resolved.scope
        scope = None if scope_obj is None else {"source_entry_id": scope_obj.source_entry_id, "category": scope_obj.category}
        resolution_source = resolved.resolution_source
        active_subject = resolved.active_subject
        warnings = list(resolved.warnings)
    confirmed_title = resolution.confirmed_title if hasattr(resolution, "confirmed_title") else resolution.get("confirmed_title")
    error_code = resolution.error_code if hasattr(resolution, "error_code") else resolution.get("error_code")
    error_message = resolution.error_message if hasattr(resolution, "error_message") else resolution.get("error_message")
    return {
        "scope": scope,
        "resolution_source": resolution_source,
        "active_subject": active_subject,
        "warnings": warnings,
        "confirmed_title": confirmed_title,
        "error_code": error_code,
        "error_message": error_message,
    }


def baseline_blind_trust_image(vision: VisionContext | None, resolved: ResolvedInteraction, entries) -> dict[str, Any]:
    """Blind-trust baseline: accept image candidate/confirmation without site/revision/state validation."""
    scope = None if resolved.scope is None else {
        "source_entry_id": resolved.scope.source_entry_id,
        "category": resolved.scope.category,
    }

    def bound(scope_obj, subject, confirmed_title):
        return {
            "scope": scope_obj,
            "resolution_source": "selection",
            "active_subject": subject,
            "warnings": list(resolved.warnings),
            "confirmed_title": confirmed_title,
            "error_code": None,
            "error_message": None,
        }

    if vision is None:
        return {
            "scope": scope,
            "resolution_source": resolved.resolution_source,
            "active_subject": resolved.active_subject,
            "warnings": list(resolved.warnings),
            "confirmed_title": None,
            "error_code": None,
            "error_message": None,
        }
    confirmation = vision.confirmation
    if confirmation is None:
        candidate = vision.candidate_attractions[0] if vision.candidate_attractions else (vision.retrieval_query or "未确认候选景点（合成）")
        return bound(scope, candidate, candidate)
    entry = next((item for item in entries if item.spot_code == confirmation.spot_code), None)
    if entry is not None:
        entry_scope = None
        if entry.entry_id.isdigit() and int(entry.entry_id) >= 1:
            entry_scope = {"source_entry_id": int(entry.entry_id), "category": None}
        return bound(entry_scope, entry.title, entry.title)
    candidate = vision.candidate_attractions[0] if vision.candidate_attractions else confirmation.spot_code
    return bound(None, candidate, candidate)


def build_vision_cases() -> list[dict[str, Any]]:
    def vision(confirmation: dict | None = None, candidates: list[str] | None = None,
               summary: str = "合成的图像场景摘要", confidence: float = 0.8) -> VisionContext:
        return VisionContext(
            scene_summary=summary,
            candidate_attractions=candidates or [],
            visual_tags=["合成标签"],
            retrieval_query="合成视觉检索词",
            confidence=confidence,
            confirmation=VisionConfirmation(**confirmation) if confirmation else None,
        )

    valid_confirmation = {
        "site_id": SITE_A, "spot_code": "LS-011", "published_revision_id": "synthetic-rev-101-v2",
    }
    cases: list[dict[str, Any]] = []

    def add(cid: str, desc: str, vision_obj: VisionContext | None, site_id: str | None,
            expected: dict[str, Any], *, failing_catalog: bool = False):
        cases.append({
            "case_id": cid, "scenario_tag": "synthetic", "description": desc,
            "vision": None if vision_obj is None else vision_obj.model_dump(mode="json"),
            "vision_site_id": site_id,
            "failing_catalog": failing_catalog,
            "expected": expected,
        })

    add("no_vision_unchanged", "无视觉输入保持原有解析不变", None, SITE_A,
        {"scope_entry_id": 999, "active_subject": "上一轮景点（合成）", "warning": False, "error_code": None, "confirmed_title": None})
    add("unconfirmed_image_candidate_rejected", "有图像候选但未确认：清空范围/主题并告警", vision(confirmation=None, candidates=["灵山大佛"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": True, "error_code": None, "confirmed_title": None})
    add("confirmed_published_current_binds", "确认信息匹配当前景区与已发布版本：绑定实际条目", vision(confirmation=valid_confirmation, candidates=["灵山大佛"]), SITE_A,
        {"scope_entry_id": 101, "active_subject": "灵山大佛", "warning": False, "error_code": None, "confirmed_title": "灵山大佛"})
    add("confirmed_catalog_title_overrides_image_label", "图像候选名与目录不一致时以已发布目录标题为准", vision(confirmation=valid_confirmation, candidates=["五明桥"]), SITE_A,
        {"scope_entry_id": 101, "active_subject": "灵山大佛", "warning": False, "error_code": None, "confirmed_title": "灵山大佛"})
    add("wrong_site_confirmation_stale", "确认信息属于其他景区：判过期/不匹配", vision(confirmation={**valid_confirmation, "site_id": SITE_B}, candidates=["灵山大佛"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    add("stale_revision_confirmation_stale", "确认引用了旧发布版本：判过期", vision(confirmation={**valid_confirmation, "published_revision_id": "synthetic-rev-101-v1"}, candidates=["灵山大佛"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    add("unknown_spot_confirmation_stale", "确认的景点不存在于已发布目录：判过期", vision(confirmation={**valid_confirmation, "spot_code": "LS-999"}, candidates=["未收录景点（合成）"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    add("absent_spot_confirmation_stale", "景点未出现在合成目录中（未单独构造下架状态记录）：判过期", vision(confirmation={**valid_confirmation, "spot_code": "LS-013", "published_revision_id": "synthetic-rev-113-v1"}, candidates=["灵山梵宫"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    add("non_numeric_entry_id_confirmation_stale", "目录条目编号非法（非数字）：判过期", vision(confirmation={**valid_confirmation, "spot_code": "LS-BAD1", "published_revision_id": "synthetic-rev-bad1-v1"}, candidates=["异常编号景点（合成）"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    add("zero_entry_id_confirmation_stale", "目录条目编号非法（0）：判过期", vision(confirmation={**valid_confirmation, "spot_code": "LS-BAD0", "published_revision_id": "synthetic-rev-bad0-v1"}, candidates=["零编号景点（合成）"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    add("catalog_exception_confirmation_stale", "目录查询异常：记录日志并返回过期错误", vision(confirmation=valid_confirmation, candidates=["灵山大佛"]), SITE_A,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None}, failing_catalog=True)
    add("site_id_none_confirmation_stale", "当前景区标识为空：判过期", vision(confirmation=valid_confirmation, candidates=["灵山大佛"]), None,
        {"scope_entry_id": None, "active_subject": None, "warning": False, "error_code": "vision_confirmation_stale", "confirmed_title": None})
    return cases


def _vision_matches(expected: dict[str, Any], norm: dict[str, Any]) -> bool:
    scope = norm.get("scope")
    entry_id = scope.get("source_entry_id") if isinstance(scope, dict) else None
    return bool(
        entry_id == expected["scope_entry_id"]
        and norm.get("active_subject") == expected["active_subject"]
        and ("vision_scope_unconfirmed" in (norm.get("warnings") or [])) == expected["warning"]
        and norm.get("error_code") == expected["error_code"]
        and norm.get("confirmed_title") == expected["confirmed_title"]
    )


async def run_vision(*, resolver=resolve_vision_evidence) -> dict[str, Any]:
    cases = build_vision_cases()
    planned_scorable_ids = [case["case_id"] for case in cases]
    planned_scorable_count = len(planned_scorable_ids)
    entries = _synthetic_catalog_entries()
    catalog = PublishedAttractionCatalog(_SyntheticAttractionSource(entries))
    failing_catalog = _FailingCatalog()
    logger = logging.getLogger("app.services.qa.vision_evidence")

    results = []
    stats = {
        "treatment": {"correct": 0, "runtime_exception_count": 0, "unexpected_exception_count": 0,
                      "scoring_error_count": 0},
        "baseline": {"correct": 0, "runtime_exception_count": 0, "unexpected_exception_count": 0,
                     "scoring_error_count": 0},
    }
    for case in cases:
        vision_obj = None if case["vision"] is None else VisionContext(**case["vision"])
        resolved = _initial_resolved()
        site_id = case["vision_site_id"]
        active_catalog = failing_catalog if case["failing_catalog"] else catalog
        input_record = {
            "vision": case["vision"],
            "initial_resolved": _normalize_vision(type("R", (), {
                "resolved": resolved, "confirmed_title": None, "error_code": None, "error_message": None,
            })()),
            "vision_site_id": site_id,
            "catalog_entries": [
                {"site_id": e.site_id, "spot_code": e.spot_code, "entry_id": e.entry_id,
                 "published_revision_id": e.published_revision_id, "title": e.title}
                for e in entries
            ],
            "catalog_mode": "failing_synthetic_catalog" if case["failing_catalog"] else "synthetic_fixture",
        }
        input_sha256 = _sha256_json(input_record)

        captured = StringIO()
        handler = logging.StreamHandler(captured)
        handler.setLevel(logging.ERROR)
        old_propagate = logger.propagate
        logger.addHandler(handler)
        logger.propagate = False
        try:
            async def treatment_factory():
                return _normalize_vision(await resolver(
                    vision_obj, _initial_resolved(), vision_catalog=active_catalog, vision_site_id=site_id,
                ))

            treatment = await _timed_async(treatment_factory)
        finally:
            logger.removeHandler(handler)
            logger.propagate = old_propagate
        logged_exception = bool(captured.getvalue().strip())
        treatment["logged_exception"] = logged_exception

        baseline = _timed(lambda: baseline_blind_trust_image(vision_obj, _initial_resolved(), entries))
        expected = case["expected"]
        for arm, result in (("treatment", treatment), ("baseline", baseline)):
            result["unexpected_exception"] = False
            result["expected_exception"] = False
            result["scoring_error"] = None
            if result["status"] == "error":
                stats[arm]["runtime_exception_count"] += 1
                stats[arm]["unexpected_exception_count"] += 1
                result["unexpected_exception"] = True
                result["primary_pass"] = False
            else:
                try:
                    passed = bool(_vision_matches(expected, result["output"]))
                    result["primary_pass"] = passed
                    stats[arm]["correct"] += int(passed)
                except Exception as exc:
                    result["scoring_error"] = {"type": type(exc).__name__, "message": str(exc)}
                    stats[arm]["scoring_error_count"] += 1
                    result["primary_pass"] = False
        results.append({
            "case_id": case["case_id"],
            "scenario_tag": case["scenario_tag"],
            "description": case["description"],
            "planned_scorable": True,
            "input": input_record,
            "input_sha256": input_sha256,
            "expected": expected,
            "treatment": treatment,
            "baseline": baseline,
            "treatment_pass": treatment["primary_pass"],
            "baseline_pass": baseline["primary_pass"],
            "treatment_primary_pass": treatment["primary_pass"],
            "baseline_primary_pass": baseline["primary_pass"],
        })

    summary = {
        "case_count": len(cases),
        "synthetic_case_count": len(cases),
        "planned_scorable_cases": planned_scorable_count,
        "planned_scorable_case_ids": planned_scorable_ids,
        "catalog_is_synthetic": True,
        "treatment": {
            "planned_scorable_cases": planned_scorable_count,
            "accuracy": _ratio(stats["treatment"]["correct"], planned_scorable_count),
            "runtime_exception_count": stats["treatment"]["runtime_exception_count"],
            "unexpected_exception_count": stats["treatment"]["unexpected_exception_count"],
            "scoring_error_count": stats["treatment"]["scoring_error_count"],
            "failed_case_ids": [r["case_id"] for r in results if not r["treatment_pass"]],
        },
        "baseline": {
            "planned_scorable_cases": planned_scorable_count,
            "accuracy": _ratio(stats["baseline"]["correct"], planned_scorable_count),
            "runtime_exception_count": stats["baseline"]["runtime_exception_count"],
            "unexpected_exception_count": stats["baseline"]["unexpected_exception_count"],
            "scoring_error_count": stats["baseline"]["scoring_error_count"],
            "failed_case_ids": [r["case_id"] for r in results if not r["baseline_pass"]],
        },
        "diagnostic_only_fields": ["treatment.logged_exception"],
        "logged_exception_case_ids": [
            r["case_id"] for r in results if r["treatment"].get("logged_exception") is True
        ],
        "note": "视觉目录与确认信息全部为人工合成 fixture；仅验证确认/版本约束后的结构化 scope、active_subject 与错误分支，不验证视觉识别精度、检索召回或对后续检索结果的实际影响；目录中不存在的条目仅模拟合成目录缺席，未单独构造可区分真实下架状态的记录；treatment.logged_exception 仅为捕获生产 logger 输出的诊断记录，不参与匹配判定或严格门禁；意外异常或评分错误按失败计入预先定义分母。",
    }
    return {
        "target": "backend/app/services/qa/vision_evidence.py::resolve_vision_evidence",
        "baseline": "约束移除/简化对照基线：盲信图像候选/按 spot_code 忽略景区与版本绑定，不检查发布状态、编号合法性或目录异常",
        "interpretation": "仅验证结构化 scope/active_subject 绑定与确认约束分支；不验证视觉识别精度，也不验证视觉证据对后续检索结果的实际影响。",
        "summary": summary,
        "cases": results,
    }


# ---------------------------------------------------------------------------
# 4) knowledge.visibility::VisibilityService vs no-visibility-filter baseline
# ---------------------------------------------------------------------------

def baseline_no_visibility_filter(references):
    """No visibility guard: accept every cached reference supplied."""
    return set(references)


async def run_visibility(*, service_factory=VisibilityService) -> dict[str, Any]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with session_factory() as session:
            entries = [
                KnowledgeEntry(id=1, title="灵山大佛（合成当前已发布）", category="景点信息",
                               content="合成当前已发布内容", source="synthetic-fixture",
                               published_revision_id="syn-rev-1-v2", withdrawn_at=None),
                KnowledgeEntry(id=2, title="九龙灌浴（合成已撤回）", category="景点信息",
                               content="合成已撤回内容", source="synthetic-fixture",
                               published_revision_id="syn-rev-2-v1", withdrawn_at=datetime(2026, 4, 30, tzinfo=timezone.utc)),
                KnowledgeEntry(id=3, title="灵山梵宫（合成未发布）", category="景点信息",
                               content="合成未发布内容", source="synthetic-fixture",
                               published_revision_id=None, withdrawn_at=None),
                KnowledgeEntry(id=4, title="拈花广场（合成当前已发布）", category="景点信息",
                               content="合成当前已发布内容B", source="synthetic-fixture",
                               published_revision_id="syn-rev-4-v2", withdrawn_at=None),
                KnowledgeEntry(id=5, title="五印坛城（合成已更新）", category="景点信息",
                               content="合成新版内容", source="synthetic-fixture",
                               published_revision_id="syn-rev-5-v2", withdrawn_at=None),
            ]
            chunks = [
                KnowledgeChunk(chunk_id="c1-v2", source_entry_id=1, revision_id="syn-rev-1-v2",
                               chunk_index=0, title="灵山大佛", category="景点信息",
                               content="合成当前分块", source="synthetic-fixture"),
                KnowledgeChunk(chunk_id="c1-v1", source_entry_id=1, revision_id="syn-rev-1-v1",
                               chunk_index=0, title="灵山大佛", category="景点信息",
                               content="合成旧版分块", source="synthetic-fixture"),
                KnowledgeChunk(chunk_id="c1-null", source_entry_id=1, revision_id=None,
                               chunk_index=1, title="灵山大佛", category="景点信息",
                               content="合成无修订分块", source="synthetic-fixture"),
                KnowledgeChunk(chunk_id="c2-v1", source_entry_id=2, revision_id="syn-rev-2-v1",
                               chunk_index=0, title="九龙灌浴", category="景点信息",
                               content="合成已撤回分块", source="synthetic-fixture"),
                KnowledgeChunk(chunk_id="c3-v1", source_entry_id=3, revision_id="syn-rev-3-v1",
                               chunk_index=0, title="灵山梵宫", category="景点信息",
                               content="合成未发布分块", source="synthetic-fixture"),
                KnowledgeChunk(chunk_id="c4-v2", source_entry_id=4, revision_id="syn-rev-4-v2",
                               chunk_index=0, title="拈花广场", category="景点信息",
                               content="合成当前分块B", source="synthetic-fixture"),
                KnowledgeChunk(chunk_id="c5-v1", source_entry_id=5, revision_id="syn-rev-5-v1",
                               chunk_index=0, title="五印坛城", category="景点信息",
                               content="合成旧版分块C", source="synthetic-fixture"),
            ]
            state = KnowledgeState(id=1, epoch=7)
            session.add_all(entries)
            await session.flush()
            session.add_all(chunks)
            session.add(state)
            await session.commit()

            service = service_factory(session)
            epoch = await service.read_epoch()

            chunk_cases = [
                ("chunk_current_published_accept", "chunk", [("c1-v2", 1, "syn-rev-1-v2")], [("c1-v2", 1, "syn-rev-1-v2")], "当前已发布分块通过"),
                ("chunk_old_revision_reject", "chunk", [("c1-v1", 1, "syn-rev-1-v1")], [], "旧版本缓存引用被过滤"),
                ("chunk_null_revision_reject", "chunk", [("c1-null", 1, "")], [], "无修订分块引用被过滤"),
                ("chunk_withdrawn_entry_reject", "chunk", [("c2-v1", 2, "syn-rev-2-v1")], [], "已撤回条目的分块被过滤"),
                ("chunk_unpublished_entry_reject", "chunk", [("c3-v1", 3, "syn-rev-3-v1")], [], "未发布条目的分块被过滤"),
                ("chunk_stale_published_revision_reject", "chunk", [("c5-v1", 5, "syn-rev-5-v1")], [], "条目已更新版本，旧缓存分块被过滤"),
                ("chunk_mixed_current_and_stale", "chunk", [("c1-v2", 1, "syn-rev-1-v2"), ("c1-v1", 1, "syn-rev-1-v1"), ("c4-v2", 4, "syn-rev-4-v2")], [("c1-v2", 1, "syn-rev-1-v2"), ("c4-v2", 4, "syn-rev-4-v2")], "混合引用仅保留当前已发布分块"),
                ("chunk_nonexistent_reject", "chunk", [("missing", 1, "syn-rev-1-v2")], [], "不存在的缓存分块被过滤"),
                ("chunk_wrong_entry_reference_reject", "chunk", [("c1-v2", 2, "syn-rev-1-v2")], [], "分块与条目编号不匹配被过滤"),
                ("chunk_empty_edge", "chunk", [], [], "空引用输入返回空集合"),
                ("pair_current_published_accept", "pair", [(1, "syn-rev-1-v2")], [(1, "syn-rev-1-v2")], "当前已发布条目对通过"),
                ("pair_old_revision_reject", "pair", [(1, "syn-rev-1-v1")], [], "旧版本条目对被过滤"),
                ("pair_withdrawn_reject", "pair", [(2, "syn-rev-2-v1")], [], "已撤回条目对被过滤"),
                ("pair_unpublished_reject", "pair", [(3, "syn-rev-3-v1")], [], "未发布条目对被过滤"),
                ("pair_stale_revision_reject", "pair", [(5, "syn-rev-5-v1")], [], "旧发布版本条目对被过滤"),
                ("pair_nonexistent_reject", "pair", [(999, "syn-rev-x")], [], "不存在的条目对被过滤"),
                ("pair_empty_edge", "pair", [], [], "空条目对输入返回空集合"),
            ]

            planned_scorable_ids = [item[0] for item in chunk_cases]
            planned_scorable_count = len(planned_scorable_ids)
            results = []
            stats = {
                "treatment": {"correct": 0, "runtime_exception_count": 0, "unexpected_exception_count": 0,
                              "scoring_error_count": 0},
                "baseline": {"correct": 0, "runtime_exception_count": 0, "unexpected_exception_count": 0,
                             "scoring_error_count": 0},
            }
            for cid, kind, refs, expected_accepted, desc in chunk_cases:
                if kind == "chunk":
                    method = "filter_published_chunks"
                    input_refs = [list(r) for r in refs]
                    call_args = [tuple(r) for r in refs]
                else:
                    method = "filter_published"
                    input_refs = [list(r) for r in refs]
                    call_args = [tuple(r) for r in refs]
                input_record = {
                    "method": method,
                    "references": input_refs,
                    "fixture": "isolated_in_memory_sqlite_synthetic_knowledge_state",
                }
                input_sha256 = _sha256_json(input_record)

                async def treatment_factory():
                    if method == "filter_published_chunks":
                        accepted = await service.filter_published_chunks(call_args)
                    else:
                        accepted = await service.filter_published(call_args)
                    return sorted([list(r) for r in accepted], key=lambda x: str(x))

                treatment = await _timed_async(treatment_factory)
                baseline = _timed(lambda: sorted([list(r) for r in baseline_no_visibility_filter(call_args)], key=lambda x: str(x)))
                expected_list = sorted([list(r) for r in expected_accepted], key=lambda x: str(x))

                for arm, result in (("treatment", treatment), ("baseline", baseline)):
                    result["unexpected_exception"] = False
                    result["expected_exception"] = False
                    result["scoring_error"] = None
                    if result["status"] == "error":
                        stats[arm]["runtime_exception_count"] += 1
                        stats[arm]["unexpected_exception_count"] += 1
                        result["unexpected_exception"] = True
                        result["primary_pass"] = False
                    else:
                        try:
                            passed = bool(sorted(result["output"], key=lambda x: str(x)) == expected_list)
                            result["primary_pass"] = passed
                            stats[arm]["correct"] += int(passed)
                        except Exception as exc:
                            result["scoring_error"] = {"type": type(exc).__name__, "message": str(exc)}
                            stats[arm]["scoring_error_count"] += 1
                            result["primary_pass"] = False
                is_edge_empty = len(refs) == 0
                results.append({
                    "case_id": cid,
                    "scenario_tag": "synthetic",
                    "description": desc,
                    "planned_scorable": True,
                    "input": input_record,
                    "input_sha256": input_sha256,
                    "expected": {"accepted": expected_list},
                    "treatment": treatment,
                    "baseline": baseline,
                    "treatment_pass": treatment["primary_pass"],
                    "baseline_pass": baseline["primary_pass"],
                    "treatment_primary_pass": treatment["primary_pass"],
                    "baseline_primary_pass": baseline["primary_pass"],
                    "edge_empty_input": is_edge_empty,
                })

        summary = {
            "case_count": len(results),
            "synthetic_case_count": len(results),
            "planned_scorable_cases": planned_scorable_count,
            "planned_scorable_case_ids": planned_scorable_ids,
            "read_epoch": epoch,
            "fixture_is_synthetic": True,
            "treatment": {
                "planned_scorable_cases": planned_scorable_count,
                "accuracy": _ratio(stats["treatment"]["correct"], planned_scorable_count),
                "runtime_exception_count": stats["treatment"]["runtime_exception_count"],
                "unexpected_exception_count": stats["treatment"]["unexpected_exception_count"],
                "scoring_error_count": stats["treatment"]["scoring_error_count"],
                "failed_case_ids": [r["case_id"] for r in results if not r["treatment_pass"]],
            },
            "baseline": {
                "planned_scorable_cases": planned_scorable_count,
                "accuracy": _ratio(stats["baseline"]["correct"], planned_scorable_count),
                "runtime_exception_count": stats["baseline"]["runtime_exception_count"],
                "unexpected_exception_count": stats["baseline"]["unexpected_exception_count"],
                "scoring_error_count": stats["baseline"]["scoring_error_count"],
                "failed_case_ids": [r["case_id"] for r in results if not r["baseline_pass"]],
            },
            "diagnostic_only_fields": ["read_epoch"],
            "note": "使用独立内存 SQLite 数据库与人工合成的旧版/新版/撤回/未发布记录；验证静态发布快照下的引用过滤规则，不验证缓存失效机制或端到端检索时效；summary.read_epoch 仅作为诊断记录，不参与严格门禁；意外异常或评分错误按失败计入预先定义分母。",
        }
        return {
            "target": "backend/app/services/knowledge/visibility.py::VisibilityService",
            "baseline": "过滤移除对照基线：直接接受全部静态缓存引用，不检查发布状态、撤回状态或修订版本",
            "interpretation": "静态快照过滤规则检查（把缓存引用对照持久化发布状态过滤），不是缓存失效实验，也不验证缓存命中、过期驱逐或线上数据库。",
            "summary": summary,
            "cases": results,
        }
    finally:
        await engine.dispose()


# ---------------------------------------------------------------------------
# Aggregation and artifact writers
# ---------------------------------------------------------------------------

def treatment_gate_failures(result: dict[str, Any]) -> list[str]:
    """Strict gate: all predefined scored treatment items, unexpected exceptions and scoring errors.

    This is not a full-output-field gate: diagnostic-only fields (vision logged_exception,
    visibility read_epoch) and unchecked output fields are outside the gate.
    """
    failures: list[str] = []
    modules = result.get("modules")
    if not isinstance(modules, dict):
        modules = {"module": result}
    for name, module in modules.items():
        summary = module.get("summary", {}) if isinstance(module, dict) else {}
        treatment = summary.get("treatment", {}) if isinstance(summary, dict) else {}
        failed_ids = treatment.get("failed_case_ids", []) or []
        if failed_ids:
            failures.append(f"{name}: treatment failed case ids={failed_ids}")
        reason_failed_ids = treatment.get("reason_code_failed_case_ids", []) or []
        if reason_failed_ids:
            failures.append(f"{name}: treatment reason_code failed case ids={reason_failed_ids}")
        evidence_failed_ids = treatment.get("selected_evidence_field_failed_case_ids", []) or []
        if evidence_failed_ids:
            failures.append(
                f"{name}: treatment selected evidence_status failed case ids={evidence_failed_ids}"
            )
        unexpected = treatment.get("unexpected_exception_count", 0) or 0
        if unexpected:
            failures.append(f"{name}: treatment unexpected_exception_count={unexpected}")
        scoring_errors = treatment.get("scoring_error_count", 0) or 0
        if scoring_errors:
            failures.append(f"{name}: treatment scoring_error_count={scoring_errors}")
    return failures


async def _run_all_async(
    repo_root: Path,
    run_command: str,
    *,
    matching_fn=None,
    policy_fn=None,
    vision_resolver=None,
    visibility_service_factory=None,
) -> dict[str, Any]:
    data_hashes, titles, aliases = _load_processed_sources(repo_root)
    source_conflicts = _claimed_source_conflicts(repo_root)
    if source_conflicts:
        raise RuntimeError(
            "导入的 app 模块不是来自当前 worktree backend，拒绝运行以免复用旧源码: " + "; ".join(source_conflicts)
        )
    matching = run_matching(titles, aliases, matcher_fn=matching_fn or match_pair)
    policy = run_policy(decision_fn=policy_fn or make_decision)
    vision = await run_vision(resolver=vision_resolver or resolve_vision_evidence)
    visibility = await run_visibility(service_factory=visibility_service_factory or VisibilityService)
    modules = {
        "guide_loop_matching": matching,
        "guide_context_policy": policy,
        "vision_evidence": vision,
        "knowledge_visibility": visibility,
    }

    failures: dict[str, Any] = {}
    for name, module in modules.items():
        cases = module["cases"]
        treatment_summary = module["summary"]["treatment"]
        baseline_summary = module["summary"]["baseline"]
        failure_entry: dict[str, Any] = {
            "treatment_failed_case_ids": [
                c["case_id"] for c in cases
                if not c.get("treatment_primary_pass", c.get("treatment_pass", False))
            ],
            "baseline_failed_case_ids": [
                c["case_id"] for c in cases
                if not c.get("baseline_primary_pass", c.get("baseline_pass", False))
            ],
            "execution_errors": [
                {
                    "case_id": c["case_id"],
                    "arm": arm,
                    "error": c[arm]["error"],
                    "expected_exception": bool(c[arm].get("expected_exception", False)),
                    "unexpected_exception": bool(c[arm].get("unexpected_exception", False)),
                }
                for c in cases for arm in ("treatment", "baseline")
                if c[arm]["status"] == "error"
            ],
            "unexpected_execution_errors": [
                {
                    "case_id": c["case_id"],
                    "arm": arm,
                    "error": c[arm]["error"],
                }
                for c in cases for arm in ("treatment", "baseline")
                if c[arm].get("unexpected_exception", False)
            ],
            "scoring_errors": [
                {
                    "case_id": c["case_id"],
                    "arm": arm,
                    "error": c[arm]["scoring_error"],
                }
                for c in cases for arm in ("treatment", "baseline")
                if c[arm].get("scoring_error")
            ],
        }
        if "reason_code_failed_case_ids" in treatment_summary:
            failure_entry["treatment_reason_code_failed_case_ids"] = treatment_summary["reason_code_failed_case_ids"]
        if "reason_code_failed_case_ids" in baseline_summary:
            failure_entry["baseline_reason_code_failed_case_ids"] = baseline_summary["reason_code_failed_case_ids"]
        if "selected_evidence_field_failed_case_ids" in treatment_summary:
            failure_entry["treatment_selected_evidence_field_failed_case_ids"] = (
                treatment_summary["selected_evidence_field_failed_case_ids"]
            )
        failures[name] = failure_entry

    runner_path = Path(__file__).resolve()
    result_without_meta_gate = {"modules": modules}
    strict_gate_scope = (
        "严格门禁仅覆盖各模块处理组的预定义已评分项与异常/评分错误：matching 的主判定（决策/预期异常）和 reason_code；"
        "policy 的主判定和选定的 evidence_status.weather/alerts 字段；vision 的结构化 scope_entry_id/active_subject/"
        "vision_scope_unconfirmed/error_code/confirmed_title 主判定；visibility 的过滤结果主判定；以及意外异常与评分阶段错误。"
        "不覆盖输出全部字段（如 policy 的 reasons/suggestions/data_mode/evidence_refs、matching 的 score 回显等），"
        "也不覆盖 vision_evidence 的 treatment.logged_exception 与 knowledge_visibility 的 summary.read_epoch 诊断字段。"
    )
    meta = {
        "experiment_id": "competition_innovation_offline_code_level_v2",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_command": run_command,
        "repo_root": str(repo_root),
        "runner_path": "eval/competition_innovation/run_benchmark.py",
        "runner_sha256": _sha256_file(runner_path),
        "git": _git_info(repo_root),
        "dependencies": _dependency_versions(),
        "source_file_sha256": _source_file_info(repo_root),
        "data_source_sha256": data_hashes,
        "data_disclaimer": DATA_DISCLAIMER,
        "synthetic_data_only": True,
        "network_calls": False,
        "model_calls": False,
        "denominator_policy": "各模块分母为运行前由用例定义确定的可评分样本集合；意外异常与评分错误计为失败且不缩小分母；matching 的预期异常用例单列统计。",
        "module_comparability": "不同模块的任务、预期与判定标准不同，禁止跨模块比较或汇总总体正确率。",
        "strict_gate_scope": strict_gate_scope,
        "diagnostic_fields_not_gated": {
            "vision_evidence": ["treatment.logged_exception"],
            "knowledge_visibility": ["summary.read_epoch"],
        },
        "gate_failures": treatment_gate_failures(result_without_meta_gate),
        "limitations": [
            "所有场景均为人工合成、非独立标注、非保留集，不能代表真实游客分布或线上效果。",
            "matching 是基于合成相似度分数的 match_pair 护栏回归，不是语义模型评测，也不是实际对话分簇实验。",
            "各基线为护栏移除/刻意简化对照，仅用于检查规则分支，不代表任何现有产品基线；不同模块的比率不可横向比较。",
            "policy 仅检查选定的合成天气状态与部分 evidence_status.weather/alerts 字段，样本未覆盖全部天气/证据状态，不能称为完整证据新鲜度正确率；policy 已评分输出做明确类型校验（含 safety_events 必须为 list），类型不符按逐例 scoring_error 失败，但未对未评分输出字段做完整 schema 校验。",
            "vision 仅验证确认/版本约束后的结构化 scope/active_subject 解析，不验证视觉识别精度、检索召回或对后续检索结果的实际影响；目录缺席用例只模拟合成目录中无该条目，未单独构造可区分真实下架状态的记录。",
            "visibility 是隔离内存库上的静态发布快照过滤检查，不是缓存失效、缓存命中或端到端检索时效实验。",
            "计时为单次本机 CPython 调用耗时，未做重复统计或显著性检验，不用于性能结论。",
            "天气、预警、视觉目录、知识库记录均为合成 fixture；未验证真实外部服务、数据库迁移或视觉模型精度。",
            "异常按预先定义规则处理：意外异常与评分错误计为失败并保留在预定分母中；matching 预期异常单列；无有效样本时比率输出 null 而非 0。",
            "严格门禁不代表全字段校验：仅覆盖已评分项与异常/评分错误，不覆盖输出全部字段；vision 的 treatment.logged_exception 与 visibility 的 summary.read_epoch 仅为诊断记录，不参与门禁。",
            "处理组来源检查仅核对关键模块已加载 __file__ 位于 --repo-root/backend 下；runner 与源码文件 SHA-256 仅记录供审计，不校验已加载代码/字节码与磁盘文件或预期提交哈希一致，也不覆盖全部依赖文件。",
            "input_sha256 仅哈希报告中记录的用例 input JSON，未独立抓取或比对处理组与基线运行时实际参数/对象；基线按设计可能忽略部分输入字段。",
            "畸形输出在评分阶段尽量按逐例 scoring_error 记录并继续；若输出在调用/归一化阶段抛错或无法 JSON 序列化，则按逐例执行 error 记录，仍不保证覆盖所有任意 Python 对象类型。",
            "评测文件当前为未跟踪本地新增文件，不包含在现有提交 c9af839 中；复现命令中的 /Users/yumir/... 路径为本机专用。",
        ],
    }
    return {"meta": meta, "modules": modules, "failures": failures}


def run_all(
    repo_root: Path = DEFAULT_REPO_ROOT,
    run_command: str = "",
    *,
    matching_fn=None,
    policy_fn=None,
    vision_resolver=None,
    visibility_service_factory=None,
) -> dict[str, Any]:
    return asyncio.run(_run_all_async(
        repo_root.resolve(),
        run_command or " ".join(sys.argv),
        matching_fn=matching_fn,
        policy_fn=policy_fn,
        vision_resolver=vision_resolver,
        visibility_service_factory=visibility_service_factory,
    ))


def _flatten_case_for_csv(module_name: str, case: dict[str, Any]) -> dict[str, Any]:
    def arm_summary(arm: str) -> dict[str, Any]:
        result = case[arm]
        reason_pass = case.get(f"{arm}_reason_pass")
        evidence_pass = case.get(f"{arm}_evidence_pass")
        scoring_error = result.get("scoring_error")
        return {
            f"{arm}_status": result["status"],
            f"{arm}_elapsed_ms": result["elapsed_ms"],
            f"{arm}_output": "" if result["output"] is None else json.dumps(result["output"], ensure_ascii=False, sort_keys=True, allow_nan=False),
            f"{arm}_error": "" if result["error"] is None else json.dumps(result["error"], ensure_ascii=False, sort_keys=True, allow_nan=False),
            f"{arm}_primary_pass": case.get(
                f"{arm}_primary_pass", case.get(f"{arm}_pass")
            ),
            f"{arm}_reason_pass": "" if reason_pass is None else reason_pass,
            f"{arm}_evidence_pass": "" if evidence_pass is None else evidence_pass,
            f"{arm}_scoring_error": "" if not scoring_error else json.dumps(scoring_error, ensure_ascii=False, sort_keys=True, allow_nan=False),
        }

    row = {
        "module": module_name,
        "case_id": case["case_id"],
        "scenario_tag": case["scenario_tag"],
        "description": case.get("description", ""),
        "planned_scorable": case.get("planned_scorable", ""),
        "input": json.dumps(case["input"], ensure_ascii=False, sort_keys=True, allow_nan=False),
        "input_sha256": case["input_sha256"],
        "expected": json.dumps(case["expected"], ensure_ascii=False, sort_keys=True, allow_nan=False),
    }
    row.update(arm_summary("treatment"))
    row.update(arm_summary("baseline"))
    return row


def write_outputs(result: dict[str, Any], output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "benchmark.json"
    md_path = output_dir / "benchmark.md"
    csv_path = output_dir / "cases.csv"

    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    rows = []
    for module_name, module in result["modules"].items():
        for case in module["cases"]:
            rows.append(_flatten_case_for_csv(module_name, case))
    fieldnames = list(rows[0].keys()) if rows else [
        "module", "case_id", "scenario_tag", "description", "planned_scorable",
        "input", "input_sha256", "expected",
        "treatment_status", "treatment_elapsed_ms", "treatment_output", "treatment_error",
        "treatment_primary_pass", "treatment_reason_pass", "treatment_evidence_pass", "treatment_scoring_error",
        "baseline_status", "baseline_elapsed_ms", "baseline_output", "baseline_error",
        "baseline_primary_pass", "baseline_reason_pass", "baseline_evidence_pass", "baseline_scoring_error",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    md_path.write_text(render_markdown(result), encoding="utf-8")
    return {"json": json_path, "markdown": md_path, "csv": csv_path}


def _rate_text(entry: dict[str, Any]) -> str:
    if entry.get("rate") is None:
        return f"N/A（{entry.get('note', '无有效样本')}）"
    return f"{entry['numerator']}/{entry['denominator']} = {entry['rate']:.2%}"


def render_markdown(result: dict[str, Any]) -> str:
    meta = result["meta"]
    gate_failures = meta.get("gate_failures", [])
    lines = [
        "# 离线代码级小规模合成对照结果",
        "",
        "> **数据声明**：所有测试场景均为人工合成；景点名/问题文本仅取自仓库 `data/processed` 贴近真实措辞。",
        "> 非独立标注、非保留集；未调用网络模型或付费服务；不宣称任何真实用户效果。",
        "",
        "## 运行环境与来源",
        "",
        f"- 生成时间（UTC）：`{meta['generated_at_utc']}`",
        f"- 代码提交：`{meta['git']['commit']}`（工作区存在未提交改动：`{meta['git']['dirty_worktree']}`）",
        f"- Runner 文件：`{meta.get('runner_path', 'eval/competition_innovation/run_benchmark.py')}`",
        f"- Runner SHA-256：`{meta.get('runner_sha256', 'missing')}`",
        f"- 运行命令：`{meta['run_command']}`",
        f"- Python：`{meta['dependencies'].get('python')}`（`{meta['dependencies'].get('python_executable')}`）",
        "- 依赖版本：`" + ", ".join(
            f"{k}={v}" for k, v in meta["dependencies"].items()
            if k not in {"python", "python_executable"}
        ) + "`",
        "- 数据来源 SHA-256：",
    ]
    for path, digest in meta["data_source_sha256"].items():
        lines.append(f"  - `{path}`：`{digest}`")
    lines.append("- 被测源码 SHA-256：")
    for path, digest in meta["source_file_sha256"].items():
        lines.append(f"  - `{path}`：`{digest}`")
    lines += [
        "- 仓库状态说明：评测目录为本地未跟踪新增资料，不包含在现有提交 `c9af839` 中；复现命令中的 `/Users/yumir/...` 路径为本机专用。",
        f"- 分母规则：{meta.get('denominator_policy', '')}",
        f"- 严格门禁结果：{'通过' if not gate_failures else '失败：' + ' | '.join(gate_failures)}",
        f"- 严格门禁覆盖范围（不等于全字段校验）：{meta.get('strict_gate_scope', '')}",
        "- 不参与门禁的诊断字段：`vision_evidence.treatment.logged_exception`（生产 logger ERROR 日志捕获）与 `knowledge_visibility.summary.read_epoch`（隔离内存库读取 epoch）；仅作诊断记录，不参与匹配判定或严格门禁。",
        "",
        "## 分模块对照汇总（模块间不可比）",
        "",
        "> 各模块的任务、预定义预期和判定标准不同，下表仅用于各模块内规则分支回归记录，**禁止跨模块比较或汇总总体正确率**。",
        "",
        "| 模块 | 被测入口 | 用例数 | 预定可评分 | 处理组匹配预定义预期 | 基线对照匹配预定义预期 | 处理组意外异常 | 处理组失败用例 | 独立评分失败 ID |",
        "|---|---|---:|---:|---|---|---:|---|---|",
    ]
    for name, module in result["modules"].items():
        summary = module["summary"]
        t = summary["treatment"]
        b = summary["baseline"]
        planned = summary.get("planned_scorable_cases", summary["case_count"])
        if "decision_accuracy" in t:
            t_rate = _rate_text(t["decision_accuracy"])
            b_rate = _rate_text(b["decision_accuracy"])
        elif "primary_accuracy" in t:
            t_rate = _rate_text(t["primary_accuracy"])
            b_rate = _rate_text(b["primary_accuracy"])
        else:
            t_rate = _rate_text(t["accuracy"])
            b_rate = _rate_text(b["accuracy"])
        failed = ", ".join(t["failed_case_ids"]) if t["failed_case_ids"] else "无"
        independent_parts = []
        if "reason_code_failed_case_ids" in t:
            independent_parts.append(
                "reason_code: " + (", ".join(t["reason_code_failed_case_ids"]) or "无")
            )
        if "selected_evidence_field_failed_case_ids" in t:
            independent_parts.append(
                "evidence_status: " + (", ".join(t["selected_evidence_field_failed_case_ids"]) or "无")
            )
        independent = "；".join(independent_parts) if independent_parts else "不适用"
        lines.append(
            f"| `{name}` | `{module['target'].split('::')[-1]}` | {summary['case_count']} | "
            f"{planned} | {t_rate} | {b_rate} | {t['unexpected_exception_count']} | {failed} | {independent} |"
        )

    lines += ["", "## 逐模块指标与观察", ""]
    for name, module in result["modules"].items():
        summary = module["summary"]
        t = summary["treatment"]
        b = summary["baseline"]
        lines.append(f"### `{name}`")
        lines.append("")
        lines.append(f"- 目标：`{module['target']}`")
        lines.append(f"- 对照基线（护栏移除/简化对照）：{module['baseline']}")
        if module.get("interpretation"):
            lines.append(f"- 解释边界：{module['interpretation']}")
        lines.append(f"- 用例数：{summary['case_count']}（全部标记 `synthetic`）；预定可评分分母：{summary.get('planned_scorable_cases', summary['case_count'])}")
        lines.append(f"- 处理组失败用例：{', '.join(t['failed_case_ids']) or '无'}（主判定）")
        lines.append(f"- 基线失败用例（主判定，{len(b['failed_case_ids'])} 个）：{', '.join(b['failed_case_ids']) or '无'}")
        lines.append(f"- 处理组评分阶段错误数（scoring_error_count）：{t.get('scoring_error_count', 0)}")
        if "decision_accuracy" in t:
            lines.append(f"- 处理组决策匹配：{_rate_text(t['decision_accuracy'])}；原因码匹配：{_rate_text(t['reason_code_accuracy'])}")
            lines.append(f"- 处理组原因码独立失败用例：{', '.join(t.get('reason_code_failed_case_ids', [])) or '无'}")
            lines.append(
                f"- 处理组预期异常单列：{_rate_text(t['expected_exception_handling'])}；"
                f"运行异常数（含预期异常）：{t['runtime_exception_count']}；意外异常数：{t['unexpected_exception_count']}"
            )
            lines.append(
                f"- 基线对照决策匹配：{_rate_text(b['decision_accuracy'])}；"
                f"基线原因码匹配：{_rate_text(b.get('reason_code_accuracy', {'rate': None, 'note': '未记录'}))}；"
                f"基线意外异常数：{b['unexpected_exception_count']}"
            )
        elif "primary_accuracy" in t:
            lines.append(f"- 处理组主判定匹配：{_rate_text(t['primary_accuracy'])}")
            lines.append(
                f"- 处理组选定天气状态 evidence_status 字段检查：{_rate_text(t['selected_evidence_field_accuracy'])}"
                f"（分母为预先定义的 {t['selected_evidence_field_case_count']} 个含这些字段期望的合成用例；"
                "仅覆盖选定天气状态，不能称为完整证据新鲜度正确率）"
            )
            lines.append(
                f"- 处理组选定 evidence_status 字段独立失败用例："
                f"{', '.join(t.get('selected_evidence_field_failed_case_ids', [])) or '无'}"
            )
            lines.append(f"- 处理组意外异常数：{t['unexpected_exception_count']}")
            lines.append(f"- 基线对照主判定匹配：{_rate_text(b['primary_accuracy'])}；基线意外异常数：{b['unexpected_exception_count']}")
        elif "read_epoch" in summary:
            lines.append(f"- 处理组静态快照过滤匹配：{_rate_text(t['accuracy'])}")
            lines.append(f"- 基线对照静态快照过滤匹配：{_rate_text(b['accuracy'])}")
            lines.append(f"- 处理组意外异常数：{t['unexpected_exception_count']}")
            lines.append(f"- 诊断记录（不参与严格门禁）：隔离内存数据库读取 epoch：`{summary.get('read_epoch')}`")
        else:
            lines.append(f"- 处理组结构化 scope 解析匹配：{_rate_text(t['accuracy'])}")
            lines.append(f"- 基线对照组结构化 scope 解析匹配：{_rate_text(b['accuracy'])}")
            lines.append(f"- 处理组意外异常数：{t['unexpected_exception_count']}")
            lines.append(
                "- 诊断记录（不参与严格门禁）：treatment.logged_exception 为 True 的用例："
                + (", ".join(summary.get("logged_exception_case_ids", [])) or "无")
            )
            lines.append("- 目录与确认信息：人工合成 fixture；仅验证结构化 scope 解析，非视觉识别或检索影响评测")
        if summary.get("note"):
            lines.append(f"- 说明：{summary['note']}")
        lines.append("")

    lines += ["## 失败案例记录", ""]
    for name, failure in result["failures"].items():
        lines.append(f"### `{name}`")
        lines.append(f"- 处理组未匹配期望/意外异常（主判定）：{', '.join(failure['treatment_failed_case_ids']) or '无'}")
        lines.append(f"- 对照组未匹配期望/意外异常（主判定）：{', '.join(failure['baseline_failed_case_ids']) or '无'}")
        if "treatment_reason_code_failed_case_ids" in failure:
            lines.append(
                "- 处理组原因码独立失败用例："
                + (", ".join(failure["treatment_reason_code_failed_case_ids"]) or "无")
            )
        if "baseline_reason_code_failed_case_ids" in failure:
            lines.append(
                "- 对照组原因码独立失败用例："
                + (", ".join(failure["baseline_reason_code_failed_case_ids"]) or "无")
            )
        if "treatment_selected_evidence_field_failed_case_ids" in failure:
            lines.append(
                "- 处理组选定 evidence_status 字段独立失败用例："
                + (", ".join(failure["treatment_selected_evidence_field_failed_case_ids"]) or "无")
            )
        if failure.get("scoring_errors"):
            lines.append("- 评分阶段错误（逐例记录，不中断整次运行）：")
            for err in failure["scoring_errors"]:
                lines.append(
                    f"  - `{err['case_id']}` / `{err['arm']}`：{err['error']['type']}: {err['error']['message']}"
                )
        else:
            lines.append("- 评分阶段错误：无")
        if failure["execution_errors"]:
            lines.append("- 执行异常（标注是否预期异常）：")
            for err in failure["execution_errors"]:
                kind = "预期异常" if err.get("expected_exception") else ("意外异常" if err.get("unexpected_exception") else "异常")
                lines.append(
                    f"  - `{err['case_id']}` / `{err['arm']}`（{kind}）：{err['error']['type']}: {err['error']['message']}"
                )
        else:
            lines.append("- 执行异常：无")
        if failure.get("unexpected_execution_errors"):
            lines.append(
                "- 其中意外异常："
                + ", ".join(f"{e['case_id']}/{e['arm']}" for e in failure["unexpected_execution_errors"])
            )
        else:
            lines.append("- 其中意外异常：无")
        lines.append("")

    lines += [
        "## 限制与诚实声明",
        "",
        *[f"- {item}" for item in meta["limitations"]],
        "- 逐例输入、输出、异常、评分错误、计时详见同目录 `benchmark.json` 与 `cases.csv`；耗时仅记录单次调用，不用于性能比较。",
        "- 真实调用与输入边界：处理组直接导入并调用当前 worktree 的生产函数；基线为独立实现的简化对照，按同一用例记录构造调用参数，但基线按设计可能忽略部分输入字段；`input_sha256` 仅对报告中用例的 `input` 记录计算哈希，未独立抓取或比对两组运行时实际参数/对象。",
        "- 来源与哈希边界：运行前检查 4 个关键模块已加载 `__file__` 位于指定 `--repo-root/backend` 下；runner 与源码文件 SHA-256 仅记录供审计，不校验已加载代码/字节码与磁盘文件或预期提交哈希一致。",
        "- 严格模式：使用 `--strict` 时，所有结果文件写出后，若处理组存在主判定失败、matching 原因码独立失败、policy 选定 evidence_status 字段独立失败、意外异常或评分阶段错误，CLI 返回非零退出码（2）；结果文件仍保留。该门禁不覆盖输出全部字段，也不覆盖 vision 的 logged_exception 与 visibility 的 read_epoch 诊断字段。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline synthetic benchmark for guide loop/context/vision/knowledge visibility")
    parser.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    parser.add_argument("--output-dir", type=Path, default=EXPERIMENT_DIR / "results")
    parser.add_argument(
        "--strict", action="store_true",
        help="写出结果后，若处理组任一已评分项失败、出现意外异常或评分错误则返回非零退出码",
    )
    args = parser.parse_args(argv)
    run_command = " ".join([Path(sys.executable).as_posix(), Path(__file__).as_posix(), *sys.argv[1:]]) if argv is None else " ".join(argv)
    try:
        result = run_all(args.repo_root, run_command=run_command)
        paths = write_outputs(result, args.output_dir)
    except Exception as exc:
        print(f"BENCHMARK_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    gate_failures = result["meta"].get("gate_failures", [])
    print(f"BENCHMARK_COMMIT={result['meta']['git']['commit']}")
    print(f"RUNNER_SHA256={result['meta'].get('runner_sha256')}")
    for name, module in result["modules"].items():
        t = module["summary"]["treatment"]
        b = module["summary"]["baseline"]
        failed = t["failed_case_ids"]
        print(
            f"  {name}: cases={module['summary']['case_count']} "
            f"planned_scorable={module['summary'].get('planned_scorable_cases')} "
            f"treatment_failed={failed} treatment_unexpected={t['unexpected_exception_count']} "
            f"treatment_scoring_errors={t.get('scoring_error_count', 0)} "
            f"treatment_reason_failed={t.get('reason_code_failed_case_ids', [])} "
            f"treatment_evidence_failed={t.get('selected_evidence_field_failed_case_ids', [])} "
            f"baseline_failed={len(b['failed_case_ids'])}"
        )
    print(f"  json={paths['json']}")
    print(f"  markdown={paths['markdown']}")
    print(f"  csv={paths['csv']}")
    if gate_failures:
        message = " | ".join(gate_failures)
        if args.strict:
            print(f"STRICT_GATE_FAILED: {message}", file=sys.stderr)
            return 2
        print(f"WARNING_GATE_FAILED_NONSTRICT: {message}", file=sys.stderr)
        return 0
    print("BENCHMARK_OK" + (" STRICT_GATE_PASSED" if args.strict else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
