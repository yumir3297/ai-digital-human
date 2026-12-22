#!/usr/bin/env python3
"""Isolated SQLite benchmark of the real GuideLoopRepository.record path.

Independent from run_benchmark.py. Uses only local code + in-memory SQLite:
- no network, no LLM/model calls, no paid services, no production code changes;
- every scenario is synthetic and fixed-seed generated;
- treatment calls the real GuideLoopRepository.record against a fresh isolated
  in-memory SQLite database per case;
- control is the same repository/DB flow with ONLY the match_pair guardrails
  removed via a temporary in-process, process-global replacement. Arms are run
  serially, never concurrently, and the original symbol is restored and checked
  after every baseline execution. If SQLite is unavailable the runner reports a
  blocker and stops.
- treatment and control each have independently predefined expected behavior and
  per-step DB state; unexpected errors in either arm and control-design failures
  fail the strict gate.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import csv
import hashlib
import importlib.metadata
import json
import math
import platform
import random
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

EXPERIMENT_DIR = Path(__file__).resolve().parent
DEFAULT_REPO_ROOT = EXPERIMENT_DIR.parents[1]
DEFAULT_OUTPUT_DIR = EXPERIMENT_DIR / "results_record"
SEED = 20260501
BASE_TIME = datetime(2026, 5, 1, 2, 0, 0, tzinfo=timezone.utc)

DATA_DISCLAIMER = (
    "合成测试场景（seed=20260501）：问题文本/景点名仅取自仓库 data/processed 以贴近真实措辞；"
    "所有观察事件、会话、聚类编号、日期、冲突与预期均为人工合成。相同脚本、数据与种子下 fixture "
    "内容确定性生成，但整份结果含时间戳、耗时、本机路径与环境版本，不保证跨环境逐字节复现。"
    "非独立标注、非保留集，不代表真实语义聚类质量或游客收益。"
)

# Explicit gate scope: only these selected fields/structures participate in
# expectation scoring. The strict gate is not a full output-schema validator.
SCORING_SCOPE = {
    "observation_fields_scored": [
        "event_id",
        "cluster_id",
        "requested_cluster_id",
        "match_decision",
        "reason_code",
        "queried_date",
        "poi_id",
        "target_id",
        "category",
        "origin",
        "evidence_ids",
    ],
    "step_fields_scored": [
        "status",
        "output.duplicate (raw value recorded; type(duplicate) is bool required)",
        "output.cluster_id",
        "output.match_decision",
        "output.reason_code",
        "error.type",
        "error.message (only predefined substring when expected)",
        "error_stage (only to classify expected record-stage domain errors vs unexpected errors)",
        "state_after (observation/case counts plus selected observation/case fields)",
    ],
    "state_after_fields_scored": [
        "observation_count",
        "case_count",
        "observations[].event_id/cluster_id/requested_cluster_id/match_decision/reason_code",
        "cases[].cluster_id/category/status",
    ],
    "list_cases_structure_checked": [
        "status",
        "output must be a list; returned element count must equal expected count",
        "every element must be a dict with unique non-empty string cluster_id",
    ],
    "list_cases_fields_scored": [
        "cluster_id (key, type and uniqueness)",
        "category",
        "observation_count",
        "distinct_session_count",
        "clarification_required",
        "clarification_reasons",
    ],
    "unscored_fields_not_in_gate": {
        "observation_full_state": [
            "session_key",
            "text",
            "unit_id",
            "result_code",
            "replay_id",
            "created_at",
        ],
        "list_cases": [
            "status field value (only status == 'ok' is required)",
            "sample_questions",
            "replay_ids",
            "draft_id",
            "draft",
            "verification",
            "active_revision_id",
        ],
        "other": [
            "step.output.event_id (observation event_id is scored in state/final state)",
            "observation ordering",
            "elapsed_ms (diagnostic only)",
        ],
    },
    "note": (
        "严格门禁只覆盖上述选定字段、列表结构与异常/阶段错误，不是完整输出 schema 或全字段校验；"
        "未评分字段（例如 observation 的 replay_id、session_key、text、unit_id、result_code、created_at，"
        "以及 list_cases 的 replay_ids、sample_questions、draft 等）不参与预期匹配或门禁。"
    ),
}


def _ensure_backend_on_path(repo_root: Path) -> Path:
    backend = (repo_root / "backend").resolve()
    if str(backend) not in sys.path:
        sys.path.insert(0, str(backend))
    return backend


_ensure_backend_on_path(DEFAULT_REPO_ROOT)

from app.db.base import Base  # noqa: E402
from app.models.guide_loop import GuideLoopCase, GuideLoopObservation  # noqa: E402
from app.repositories.guide_loop import GuideLoopRepository  # noqa: E402
from app.schemas.guide_loop import MatchDecision, ObservationCreate  # noqa: E402
from app.services.guide_loop import matching as matching_module  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers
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
    return value


async def _timed_async(factory):
    start = time.perf_counter_ns()
    try:
        output = await factory()
        elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
        return {"status": "ok", "output": _sanitize(output), "error": None, "elapsed_ms": round(elapsed_ms, 4)}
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
        "sqlite3": sqlite3.sqlite_version,
    }
    for package in ("pydantic", "sqlalchemy", "aiosqlite", "pytest"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def _load_processed_sources(repo_root: Path) -> tuple[dict[str, str], set[str], set[str]]:
    knowledge_path = repo_root / "data" / "processed" / "knowledge_entries.json"
    faq_path = repo_root / "data" / "processed" / "faq_entries.json"
    if not knowledge_path.is_file() or not faq_path.is_file():
        raise FileNotFoundError("缺少 data/processed/knowledge_entries.json 或 faq_entries.json")
    knowledge_entries = json.loads(knowledge_path.read_text(encoding="utf-8"))
    faq_entries = json.loads(faq_path.read_text(encoding="utf-8"))
    titles = {str(item.get("title", "")) for item in knowledge_entries if isinstance(item, dict)}
    aliases = {
        str(alias)
        for item in faq_entries if isinstance(item, dict)
        for alias in item.get("aliases", [])
    }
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
        "backend/app/repositories/guide_loop.py",
        "backend/app/services/guide_loop/matching.py",
        "backend/app/models/guide_loop.py",
        "backend/app/schemas/guide_loop.py",
        "backend/app/db/base.py",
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
        "app.repositories.guide_loop",
        "app.services.guide_loop.matching",
        "app.models.guide_loop",
        "app.schemas.guide_loop",
    ):
        loaded = sys.modules.get(module)
        origin = Path(getattr(loaded, "__file__", "")).resolve() if loaded and getattr(loaded, "__file__", None) else None
        if origin is None or expected_root not in origin.parents:
            conflicts.append(f"{module} -> {origin}")
    return conflicts


def _sibling_cluster_id(requested_cluster_id: str, discriminator: str) -> str:
    digest = hashlib.sha256(f"{requested_cluster_id}\0{discriminator}".encode()).hexdigest()[:16]
    return f"{requested_cluster_id[:76]}~{digest}"


# ---------------------------------------------------------------------------
# Guard-removed offline control (same real repository + SQLite, no guards)
# ---------------------------------------------------------------------------

@contextmanager
def guard_removed_match_pair():
    """Temporarily replace ONLY match_pair in the repository module.

    This is a process-global in-process symbol swap, safe only because treatment
    and baseline arms are executed strictly serially in one event loop. It is
    not thread/concurrent-run safe. Keeps finite range validation and score
    threshold, removes poi/target/date and missing-scope/target/date guards.
    Restores the original symbol in finally; this is an offline control, not a
    production change.
    """
    import app.repositories.guide_loop as repository_module

    original = repository_module.match_pair

    def unguarded_match_pair(left, right, score, threshold):
        if not math.isfinite(score) or not 0.0 <= score <= 1.0:
            raise ValueError("score must be a finite value between 0 and 1")
        if not math.isfinite(threshold) or not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold must be a finite value between 0 and 1")
        if score < threshold:
            return MatchDecision(decision="distinct", reason_code="below_similarity_threshold", score=score)
        return MatchDecision(decision="reuse", reason_code="same_scope_high_similarity", score=score)

    repository_module.match_pair = unguarded_match_pair
    try:
        yield
    finally:
        repository_module.match_pair = original


# ---------------------------------------------------------------------------
# Synthetic fixture construction (fixed seed)
# ---------------------------------------------------------------------------

def build_record_cases(
    titles: set[str] | None = None,
    aliases: set[str] | None = None,
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    seed: int = SEED,
) -> tuple[list[dict[str, Any]], str]:
    if titles is None or aliases is None:
        _, titles, aliases = _load_processed_sources(repo_root)
    q_jiulong_intro = _require_text("九龙灌浴介绍", aliases, "FAQ 别名")
    q_jiulong_hours = _require_text("九龙灌浴开放时间", aliases, "FAQ 别名")
    q_jiulong_highlight = _require_text("九龙灌浴有什么亮点", aliases, "FAQ 别名")
    q_big_buddha_intro = _require_text("灵山大佛介绍", aliases, "FAQ 别名")
    q_wall_hours = _require_text("灵山大照壁开放时间", aliases, "FAQ 别名")
    for title in ("九龙灌浴", "灵山大佛", "灵山大照壁"):
        _require_text(title, titles, "景点名")

    rng = random.Random(seed)

    def new_ids(prefix: str) -> tuple[str, str, str]:
        return (
            f"evt-{prefix}-{rng.getrandbits(32):08x}",
            f"sess-{prefix}-{rng.getrandbits(32):08x}",
            f"replay-{prefix}-{rng.getrandbits(32):08x}",
        )

    def new_cluster(slug: str) -> str:
        return f"syn-cluster-{slug}-{rng.getrandbits(16):04x}"

    def payload(event_id: str, session_key: str, replay_id: str, cluster_id: str, text: str, *,
                poi: str | None, target: str | None, queried_date: str | None = None,
                category: str = "missing_fact", result_code: str = "unanswered",
                evidence_ids: list[str] | None = None, unit_id: str | None = None) -> dict[str, Any]:
        return {
            "event_id": event_id,
            "session_key": session_key,
            "cluster_id": cluster_id,
            "text": text,
            "queried_date": queried_date,
            "poi_id": poi,
            "target_id": target,
            "unit_id": unit_id,
            "evidence_ids": evidence_ids or [],
            "result_code": result_code,
            "category": category,
            "replay_id": replay_id,
            "origin": "synthetic",
        }

    def step(at: datetime, payload_obj: dict[str, Any]) -> dict[str, Any]:
        return {"at": at.isoformat(), "payload": payload_obj}

    def ok_step(step_no: int, duplicate: bool, cluster_id: str, match_decision: str,
                reason_code: str | None) -> dict[str, Any]:
        return {
            "step": step_no, "status": "ok", "duplicate": duplicate, "cluster_id": cluster_id,
            "match_decision": match_decision, "reason_code": reason_code,
        }

    def error_step(step_no: int, error_type: str, message_contains: str) -> dict[str, Any]:
        return {
            "step": step_no, "status": "error", "error_type": error_type,
            "error_message_contains": message_contains,
        }

    def obs_expect(payload_obj: dict[str, Any], cluster_id: str, match_decision: str | None,
                   reason_code: str | None) -> dict[str, Any]:
        return {
            "event_id": payload_obj["event_id"],
            "cluster_id": cluster_id,
            "requested_cluster_id": payload_obj["cluster_id"],
            "match_decision": match_decision,
            "reason_code": reason_code,
            "queried_date": payload_obj["queried_date"],
            "poi_id": payload_obj["poi_id"],
            "target_id": payload_obj["target_id"],
            "category": payload_obj["category"],
            "origin": payload_obj["origin"],
            "evidence_ids": payload_obj["evidence_ids"],
        }

    def case_expect(cluster_id: str, category: str, status: str = "open") -> dict[str, Any]:
        return {"cluster_id": cluster_id, "category": category, "status": status}

    def listed_expect(cluster_id: str, category: str, observation_count: int,
                      distinct_session_count: int, clarification_required: bool,
                      clarification_reasons: list[str]) -> dict[str, Any]:
        return {
            "cluster_id": cluster_id,
            "category": category,
            "observation_count": observation_count,
            "distinct_session_count": distinct_session_count,
            "clarification_required": clarification_required,
            "clarification_reasons": clarification_reasons,
        }

    cases: list[dict[str, Any]] = []

    def baseline_merged_expect(cluster_id: str, category: str,
                               payloads: list[dict[str, Any]]) -> dict[str, Any]:
        """Predefined guard-removed control behavior: everything merges into requested cluster."""
        baseline_steps = []
        baseline_observations = []
        for index, payload_obj in enumerate(payloads, start=1):
            reason = None if index == 1 else "same_scope_high_similarity"
            baseline_steps.append(ok_step(index, False, cluster_id, "reuse", reason))
            baseline_observations.append(obs_expect(payload_obj, cluster_id, "reuse", reason))
        reasons = ["same_scope_high_similarity"] if len(payloads) > 1 else []
        return {
            "steps": baseline_steps,
            "observations": baseline_observations,
            "cases": [case_expect(cluster_id, category)],
            "listed_cases": [listed_expect(
                cluster_id,
                category,
                len(payloads),
                len({item["session_key"] for item in payloads}),
                False,
                reasons,
            )],
        }

    def attach_step_states(expected: dict[str, Any], steps: list[dict[str, Any]],
                           purge_before_step: dict[int, list[str]]) -> None:
        """Attach independently predefined DB state after every record step.

        Error steps roll back and leave state unchanged. purge_before_step declares
        which previously written event_ids record() must have purged before that
        step runs (and removes their empty open cases).
        """
        observations: dict[str, dict[str, Any]] = {}
        cases_state: dict[str, dict[str, Any]] = {}
        for index, (step_item, expected_step) in enumerate(zip(steps, expected["steps"]), start=1):
            for event_id in purge_before_step.get(index, []):
                removed = observations.pop(event_id)
                removed_cluster = removed["cluster_id"]
                if not any(obs["cluster_id"] == removed_cluster for obs in observations.values()):
                    case_item = cases_state.get(removed_cluster)
                    if case_item is not None and case_item["status"] == "open":
                        del cases_state[removed_cluster]
            payload_obj = step_item["payload"]
            if expected_step["status"] == "ok" and not expected_step.get("duplicate", False):
                target_cluster = expected_step["cluster_id"]
                observations[payload_obj["event_id"]] = {
                    "event_id": payload_obj["event_id"],
                    "cluster_id": target_cluster,
                    "requested_cluster_id": payload_obj["cluster_id"],
                    "match_decision": expected_step["match_decision"],
                    "reason_code": expected_step["reason_code"],
                }
                category = payload_obj["category"]
                if target_cluster not in cases_state:
                    cases_state[target_cluster] = {
                        "cluster_id": target_cluster, "category": category, "status": "open",
                    }
                elif (cases_state[target_cluster]["category"] == "unknown"
                      and category != "unknown"):
                    cases_state[target_cluster]["category"] = category
            expected_step["state_after"] = {
                "observation_count": len(observations),
                "case_count": len(cases_state),
                "observations": [dict(observations[key]) for key in sorted(observations)],
                "cases": [dict(cases_state[key]) for key in sorted(cases_state)],
            }

    def add_case(case_id: str, description: str, steps: list[dict[str, Any]],
                 expected: dict[str, Any], focus: str, *,
                 baseline_expected: dict[str, Any] | None = None,
                 purge_before_step: dict[int, list[str]] | None = None) -> None:
        for index, item in enumerate(steps, start=1):
            if item["payload"].get("origin") != "synthetic":
                raise ValueError(f"{case_id} step {index} 未标注 synthetic")
        treatment_expected = copy.deepcopy(expected)
        control_expected = (
            copy.deepcopy(expected) if baseline_expected is None else copy.deepcopy(baseline_expected)
        )
        purge_plan = purge_before_step or {}
        attach_step_states(treatment_expected, steps, purge_plan)
        attach_step_states(control_expected, steps, purge_plan)
        cases.append({
            "case_id": case_id,
            "scenario_tag": "synthetic",
            "focus": focus,
            "description": description,
            "steps": steps,
            "expected": treatment_expected,
            "baseline_expected": control_expected,
            "baseline_expected_definition": (
                "same_as_treatment" if baseline_expected is None else "guard_removed_predefined_merge"
            ),
        })

    # 1. Single real write
    c = new_cluster("single")
    ids = new_ids("single")
    p1 = payload(*ids, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview", evidence_ids=["ev-syn-001"])
    add_case(
        "single_observation_write", "单条有效观察真实写入并建 case",
        [step(BASE_TIME, p1)],
        {
            "steps": [ok_step(1, False, c, "reuse", None)],
            "observations": [obs_expect(p1, c, "reuse", None)],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 1, 1, False, [])],
        },
        "write",
    )

    # 2. Duplicate delivery of the same payload
    c = new_cluster("dup")
    ids = new_ids("dup")
    p1 = payload(*ids, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    add_case(
        "duplicate_delivery_same_payload", "相同 event_id 与完全相同载荷重复投递返回 duplicate=True 且不新增行",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p1)],
        {
            "steps": [ok_step(1, False, c, "reuse", None), ok_step(2, True, c, "reuse", None)],
            "observations": [obs_expect(p1, c, "reuse", None)],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 1, 1, False, [])],
        },
        "duplicate",
    )

    # 3. Same event_id but different payload
    c = new_cluster("dupconf")
    ids1 = new_ids("dupconf-a")
    ids2 = new_ids("dupconf-b")
    p1 = payload(*ids1, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    p2 = payload(ids1[0], ids2[1], ids2[2], c, q_jiulong_intro, poi="LS-006", target="LS-006:overview", category="stale_or_conflict")
    add_case(
        "duplicate_event_id_different_payload", "重复 event_id 但字段不同应抛出 ValueError 并保持原状态",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                error_step(2, "ValueError", "event_id was already used for a different observation"),
            ],
            "observations": [obs_expect(p1, c, "reuse", None)],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 1, 1, False, [])],
        },
        "duplicate_conflict",
    )

    # 4. Cross-POI conflict in the same requested cluster
    c = new_cluster("poi")
    ids1 = new_ids("poi-a")
    ids2 = new_ids("poi-b")
    p1 = payload(*ids1, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    p2 = payload(*ids2, c, q_big_buddha_intro, poi="LS-011", target="LS-011:overview")
    add_case(
        "cross_poi_conflict", "同一 cluster_id 下跨景点冲突应拒绝写入并回滚",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                error_step(2, "ValueError", "observation conflicts with cluster scope: poi_conflict"),
            ],
            "observations": [obs_expect(p1, c, "reuse", None)],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 1, 1, False, [])],
        },
        "poi_conflict",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    # 5. Cross-target conflict within same POI
    c = new_cluster("target")
    ids1 = new_ids("target-a")
    ids2 = new_ids("target-b")
    p1 = payload(*ids1, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    p2 = payload(*ids2, c, q_jiulong_intro, poi="LS-006", target="LS-006:location")
    add_case(
        "cross_target_conflict", "同景点不同 target 应拒绝写入并回滚",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                error_step(2, "ValueError", "observation conflicts with cluster scope: target_conflict"),
            ],
            "observations": [obs_expect(p1, c, "reuse", None)],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 1, 1, False, [])],
        },
        "target_conflict",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    # 6. Missing scope (poi None) -> clarify sibling
    c = new_cluster("scope")
    ids1 = new_ids("scope-a")
    ids2 = new_ids("scope-b")
    p1 = payload(*ids1, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    p2 = payload(*ids2, c, q_jiulong_intro, poi=None, target="LS-006:overview")
    s_scope = _sibling_cluster_id(c, f"unknown_scope:{p2['event_id']}")
    add_case(
        "missing_scope_poi_clarify_sibling", "同 cluster 下缺失 poi 范围时归入 clarify 兄弟 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, s_scope, "clarify", "unknown_scope"),
            ],
            "observations": [obs_expect(p1, c, "reuse", None), obs_expect(p2, s_scope, "clarify", "unknown_scope")],
            "cases": [case_expect(c, "missing_fact"), case_expect(s_scope, "missing_fact")],
            "listed_cases": [
                listed_expect(c, "missing_fact", 1, 1, False, []),
                listed_expect(s_scope, "missing_fact", 1, 1, True, ["unknown_scope"]),
            ],
        },
        "missing_scope",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    # 7. Missing target -> clarify sibling
    c = new_cluster("miss-target")
    ids1 = new_ids("miss-target-a")
    ids2 = new_ids("miss-target-b")
    p1 = payload(*ids1, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    p2 = payload(*ids2, c, q_jiulong_intro, poi="LS-006", target=None)
    s_target = _sibling_cluster_id(c, f"missing_target:{p2['event_id']}")
    add_case(
        "missing_target_clarify_sibling", "同景点缺失 target 时归入 clarify 兄弟 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, s_target, "clarify", "missing_target"),
            ],
            "observations": [obs_expect(p1, c, "reuse", None), obs_expect(p2, s_target, "clarify", "missing_target")],
            "cases": [case_expect(c, "missing_fact"), case_expect(s_target, "missing_fact")],
            "listed_cases": [
                listed_expect(c, "missing_fact", 1, 1, False, []),
                listed_expect(s_target, "missing_fact", 1, 1, True, ["missing_target"]),
            ],
        },
        "missing_target",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    # 8. Missing date on time-sensitive question -> clarify sibling
    c = new_cluster("miss-date")
    ids1 = new_ids("miss-date-a")
    ids2 = new_ids("miss-date-b")
    p1 = payload(*ids1, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-01")
    p2 = payload(*ids2, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date=None)
    s_date_missing = _sibling_cluster_id(c, f"missing_date:{p2['event_id']}")
    add_case(
        "missing_date_time_sensitive_clarify_sibling", "时间敏感问题缺失日期时归入 clarify 兄弟 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, s_date_missing, "clarify", "missing_date"),
            ],
            "observations": [
                obs_expect(p1, c, "reuse", None),
                obs_expect(p2, s_date_missing, "clarify", "missing_date"),
            ],
            "cases": [case_expect(c, "missing_fact"), case_expect(s_date_missing, "missing_fact")],
            "listed_cases": [
                listed_expect(c, "missing_fact", 1, 1, False, []),
                listed_expect(s_date_missing, "missing_fact", 1, 1, True, ["missing_date"]),
            ],
        },
        "missing_date",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    # 9. Date conflict -> date sibling (no rejection)
    c = new_cluster("date")
    ids1 = new_ids("date-a")
    ids2 = new_ids("date-b")
    p1 = payload(*ids1, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-01")
    p2 = payload(*ids2, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-02")
    s_date = _sibling_cluster_id(c, f"date:{p2['queried_date']}")
    add_case(
        "date_conflict_sibling", "同范围日期冲突不拒绝写入，而拆分到按日期区分的兄弟 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, s_date, "distinct", "date_conflict"),
            ],
            "observations": [
                obs_expect(p1, c, "reuse", None),
                obs_expect(p2, s_date, "distinct", "date_conflict"),
            ],
            "cases": [case_expect(c, "missing_fact"), case_expect(s_date, "missing_fact")],
            "listed_cases": [
                listed_expect(c, "missing_fact", 1, 1, False, []),
                listed_expect(s_date, "missing_fact", 1, 1, False, ["date_conflict"]),
            ],
        },
        "date_conflict",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    # 10. Third observation with same date reuses date sibling
    c = new_cluster("date-reuse")
    ids1 = new_ids("date-reuse-a")
    ids2 = new_ids("date-reuse-b")
    ids3 = new_ids("date-reuse-c")
    p1 = payload(*ids1, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-01")
    p2 = payload(*ids2, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-02")
    p3 = payload(*ids3, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-02")
    s_date2 = _sibling_cluster_id(c, f"date:{p2['queried_date']}")
    add_case(
        "date_sibling_reuse_same_date", "日期冲突后的同日期第三个观察复用日期兄弟 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2), step(BASE_TIME + timedelta(minutes=2), p3)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, s_date2, "distinct", "date_conflict"),
                ok_step(3, False, s_date2, "reuse", "same_scope_high_similarity"),
            ],
            "observations": [
                obs_expect(p1, c, "reuse", None),
                obs_expect(p2, s_date2, "distinct", "date_conflict"),
                obs_expect(p3, s_date2, "reuse", "same_scope_high_similarity"),
            ],
            "cases": [case_expect(c, "missing_fact"), case_expect(s_date2, "missing_fact")],
            "listed_cases": [
                listed_expect(c, "missing_fact", 1, 1, False, []),
                listed_expect(
                    s_date2, "missing_fact", 2, 2, False,
                    ["same_scope_high_similarity", "date_conflict"],
                ),
            ],
        },
        "date_conflict_reuse",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2, p3]),
    )

    # 11. Non-time-sensitive question with missing date merges
    c = new_cluster("nontime")
    ids1 = new_ids("nontime-a")
    ids2 = new_ids("nontime-b")
    p1 = payload(*ids1, c, q_big_buddha_intro, poi="LS-011", target="LS-011:overview", queried_date="2026-05-01")
    p2 = payload(*ids2, c, q_big_buddha_intro, poi="LS-011", target="LS-011:overview", queried_date=None)
    add_case(
        "non_time_sensitive_missing_date_reuse", "非时间敏感问题缺少日期不应拆分，仍复用同 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, c, "reuse", "same_scope_high_similarity"),
            ],
            "observations": [
                obs_expect(p1, c, "reuse", None),
                obs_expect(p2, c, "reuse", "same_scope_high_similarity"),
            ],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 2, 2, False, ["same_scope_high_similarity"])],
        },
        "non_time_sensitive_date",
    )

    # 12. Same scope second turn from another session; category retained
    c = new_cluster("reuse")
    ids1 = new_ids("reuse-a")
    ids2 = new_ids("reuse-b")
    p1 = payload(*ids1, c, q_jiulong_intro, poi="LS-006", target="LS-006:overview", category="missing_fact")
    p2 = payload(*ids2, c, q_jiulong_highlight, poi="LS-006", target="LS-006:overview", category="retrieval_gap",
                 result_code="followup")
    add_case(
        "same_scope_reuse_retains_category", "同范围第二条观察复用 cluster，已有 category 不被覆盖",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, c, "reuse", "same_scope_high_similarity"),
            ],
            "observations": [
                obs_expect(p1, c, "reuse", None),
                obs_expect(p2, c, "reuse", "same_scope_high_similarity"),
            ],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 2, 2, False, ["same_scope_high_similarity"])],
        },
        "reuse",
    )

    # 13. Unknown category upgraded by later observation
    c = new_cluster("category")
    ids1 = new_ids("category-a")
    ids2 = new_ids("category-b")
    p1 = payload(*ids1, c, q_big_buddha_intro, poi="LS-011", target="LS-011:overview", category="unknown")
    p2 = payload(*ids2, c, q_big_buddha_intro, poi="LS-011", target="LS-011:overview", category="missing_fact")
    add_case(
        "unknown_category_upgraded_on_reuse", "case 初始 unknown，后续同范围观察升级 category 并复用 cluster",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                ok_step(2, False, c, "reuse", "same_scope_high_similarity"),
            ],
            "observations": [
                obs_expect(p1, c, "reuse", None),
                obs_expect(p2, c, "reuse", "same_scope_high_similarity"),
            ],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 2, 2, False, ["same_scope_high_similarity"])],
        },
        "category",
    )

    # 14. Retention purge removes expired observation and empty open case
    c_old = new_cluster("purge-old")
    c_new = new_cluster("purge-new")
    ids_old = new_ids("purge-old")
    ids_new = new_ids("purge-new")
    p_old = payload(*ids_old, c_old, q_jiulong_intro, poi="LS-006", target="LS-006:overview")
    p_new = payload(*ids_new, c_new, q_big_buddha_intro, poi="LS-011", target="LS-011:overview")
    add_case(
        "purge_expired_then_write", "超过 14 天保留期的旧观察及空 open case 在下次写入前被清理",
        [step(BASE_TIME, p_old), step(BASE_TIME + timedelta(days=15), p_new)],
        {
            "steps": [
                ok_step(1, False, c_old, "reuse", None),
                ok_step(2, False, c_new, "reuse", None),
            ],
            "observations": [obs_expect(p_new, c_new, "reuse", None)],
            "cases": [case_expect(c_new, "missing_fact")],
            "listed_cases": [listed_expect(c_new, "missing_fact", 1, 1, False, [])],
        },
        "purge",
        purge_before_step={2: [p_old["event_id"]]},
    )

    # 15. First observation itself clarifies due to missing date
    c = new_cluster("first-date")
    ids = new_ids("first-date")
    p1 = payload(*ids, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date=None)
    s_first = _sibling_cluster_id(c, f"missing_date:{p1['event_id']}")
    add_case(
        "first_observation_missing_date_clarify", "首条时间敏感观察缺日期也进入 clarify 兄弟 cluster",
        [step(BASE_TIME, p1)],
        {
            "steps": [ok_step(1, False, s_first, "clarify", "missing_date")],
            "observations": [obs_expect(p1, s_first, "clarify", "missing_date")],
            "cases": [case_expect(s_first, "missing_fact")],
            "listed_cases": [listed_expect(s_first, "missing_fact", 1, 1, True, ["missing_date"])],
        },
        "missing_date_first",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1]),
    )

    # 16. POI conflict takes precedence over date conflict
    c = new_cluster("precedence")
    ids1 = new_ids("precedence-a")
    ids2 = new_ids("precedence-b")
    p1 = payload(*ids1, c, q_jiulong_hours, poi="LS-006", target="LS-006:hours", queried_date="2026-05-01")
    p2 = payload(*ids2, c, q_wall_hours, poi="LS-001", target="LS-001:hours", queried_date="2026-05-02")
    add_case(
        "poi_conflict_precedes_date_conflict", "同时跨景点与跨日期时优先判 poi_conflict 并回滚",
        [step(BASE_TIME, p1), step(BASE_TIME + timedelta(minutes=1), p2)],
        {
            "steps": [
                ok_step(1, False, c, "reuse", None),
                error_step(2, "ValueError", "observation conflicts with cluster scope: poi_conflict"),
            ],
            "observations": [obs_expect(p1, c, "reuse", None)],
            "cases": [case_expect(c, "missing_fact")],
            "listed_cases": [listed_expect(c, "missing_fact", 1, 1, False, [])],
        },
        "precedence",
        baseline_expected=baseline_merged_expect(c, "missing_fact", [p1, p2]),
    )

    fixture_payload = {
        "seed": seed,
        "synthetic_only": True,
        "cases": [
            {
                "case_id": case["case_id"],
                "scenario_tag": case["scenario_tag"],
                "focus": case["focus"],
                "description": case["description"],
                "steps": case["steps"],
                "expected": case["expected"],
                "baseline_expected": case["baseline_expected"],
                "baseline_expected_definition": case["baseline_expected_definition"],
            }
            for case in cases
        ],
    }
    fixture_hash = _sha256_json(fixture_payload)
    return cases, fixture_hash


# ---------------------------------------------------------------------------
# Real SQLite execution
# ---------------------------------------------------------------------------

def _normalize_observation(obs: GuideLoopObservation, *, full: bool = False) -> dict[str, Any]:
    base = {
        "event_id": obs.event_id,
        "cluster_id": obs.cluster_id,
        "requested_cluster_id": obs.requested_cluster_id,
        "match_decision": obs.match_decision,
        "reason_code": obs.reason_code,
    }
    if not full:
        return base
    created_at = obs.created_at.isoformat() if isinstance(obs.created_at, datetime) else obs.created_at
    base.update({
        "session_key": obs.session_key,
        "text": obs.text,
        "queried_date": obs.queried_date.isoformat() if obs.queried_date else None,
        "poi_id": obs.poi_id,
        "target_id": obs.target_id,
        "unit_id": obs.unit_id,
        "evidence_ids": json.loads(obs.evidence_ids_json or "[]"),
        "result_code": obs.result_code,
        "category": obs.category,
        "replay_id": obs.replay_id,
        "origin": obs.origin,
        "created_at": created_at,
    })
    return base


async def _query_state(session: AsyncSession, *, full: bool = False) -> dict[str, Any]:
    observations = (await session.scalars(
        select(GuideLoopObservation).order_by(GuideLoopObservation.created_at, GuideLoopObservation.event_id)
    )).all()
    cases = (await session.scalars(select(GuideLoopCase).order_by(GuideLoopCase.cluster_id))).all()
    return {
        "observation_count": len(observations),
        "case_count": len(cases),
        "observations": [_normalize_observation(obs, full=full) for obs in observations],
        "cases": [
            {"cluster_id": case.cluster_id, "category": case.category, "status": case.status}
            for case in cases
        ],
    }


async def _sqlite_preflight() -> dict[str, Any]:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
            observation_rows = (await session.scalars(select(GuideLoopObservation))).all()
            case_rows = (await session.scalars(select(GuideLoopCase))).all()
            return {
                "ok": True,
                "engine": "sqlite+aiosqlite:///:memory:",
                "sqlite_version": sqlite3.sqlite_version,
                "guide_loop_tables_present": {
                    "guide_loop_observations": observation_rows is not None,
                    "guide_loop_cases": case_rows is not None,
                },
                "blockers": [],
            }
    except Exception as exc:
        return {
            "ok": False,
            "engine": "sqlite+aiosqlite:///:memory:",
            "sqlite_version": sqlite3.sqlite_version,
            "blockers": [f"{type(exc).__name__}: {exc}"],
        }
    finally:
        await engine.dispose()


async def _execute_arm(case: dict[str, Any], arm: str) -> dict[str, Any]:
    """Execute one arm using a fresh AsyncSession per API-style request/step.

    Exceptions are recorded by stage rather than aborting the whole benchmark:
    setup, baseline_patch_enter, record_input/record/commit/rollback per step,
    query_step_state, query_state_before_list_cases, list_cases,
    query_final_state, baseline_patch_exit, engine_dispose.
    """
    engine = None
    session_factory = None
    step_results: list[dict[str, Any]] = []
    stage_errors: list[dict[str, Any]] = []
    listed_result: dict[str, Any] = {
        "status": "not_run", "output": None, "error": None, "elapsed_ms": 0.0,
    }
    state_before_list_cases = None
    final_state = None
    patch_context = None
    patch_entered = False

    def add_stage_error(stage: str, exc_or_error: Any, *, step_no: int | None = None) -> None:
        if isinstance(exc_or_error, dict):
            error = {"type": str(exc_or_error.get("type")), "message": str(exc_or_error.get("message"))}
        else:
            error = {"type": type(exc_or_error).__name__, "message": str(exc_or_error)}
        stage_errors.append({"stage": stage, "step": step_no, "error": error})

    setup_ok = False
    try:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        setup_ok = True
    except Exception as exc:
        add_stage_error("setup", exc)

    if setup_ok and arm == "baseline_guard_removed":
        try:
            patch_context = guard_removed_match_pair()
            patch_context.__enter__()
            patch_entered = True
        except Exception as exc:
            add_stage_error("baseline_patch_enter", exc)
            patch_context = None
            setup_ok = False

    try:
        if setup_ok:
            clock = {"now": BASE_TIME}
            try:
                try:
                    for index, step in enumerate(case["steps"], start=1):
                        clock["now"] = datetime.fromisoformat(step["at"])
                        payload_dict = step["payload"]
                        start = time.perf_counter_ns()
                        status = "ok"
                        output = None
                        error = None
                        error_stage = None
                        state_after = None
                        try:
                            # Mirrors API get_db_session: a fresh session per observation request.
                            async with session_factory() as session:
                                repo = GuideLoopRepository(session, now=lambda: clock["now"])
                                try:
                                    try:
                                        payload_obj = ObservationCreate(**payload_dict)
                                    except Exception:
                                        error_stage = "record_input"
                                        raise
                                    try:
                                        observation, duplicate = await repo.record(payload_obj)
                                    except Exception:
                                        error_stage = "record"
                                        raise
                                    try:
                                        await session.commit()
                                    except Exception:
                                        error_stage = "commit"
                                        raise
                                    output = {
                                        "event_id": observation.event_id,
                                        "cluster_id": observation.cluster_id,
                                        "requested_cluster_id": observation.requested_cluster_id,
                                        "match_decision": observation.match_decision,
                                        "reason_code": observation.reason_code,
                                        "duplicate": _sanitize(duplicate),
                                    }
                                except Exception as exc:
                                    status = "error"
                                    output = None
                                    error = {"type": type(exc).__name__, "message": str(exc)}
                                    error_stage = error_stage or "record"
                                    try:
                                        await session.rollback()
                                    except Exception as rollback_exc:
                                        add_stage_error("rollback", rollback_exc, step_no=index)
                                elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
                                try:
                                    state_after = await _query_state(session, full=False)
                                except Exception as state_exc:
                                    add_stage_error("query_step_state", state_exc, step_no=index)
                        except Exception as step_exc:
                            elapsed_ms = (time.perf_counter_ns() - start) / 1_000_000
                            if error is None:
                                status = "error"
                                output = None
                                error = {"type": type(step_exc).__name__, "message": str(step_exc)}
                                error_stage = "step_session"
                            add_stage_error("step_session", step_exc, step_no=index)
                        step_results.append({
                            "step": index,
                            "at": step["at"],
                            "status": status,
                            "output": _sanitize(output),
                            "error": error,
                            "error_stage": error_stage,
                            "elapsed_ms": round(elapsed_ms, 4),
                            "state_after": None if state_after is None else _sanitize(state_after),
                        })

                    try:
                        async with session_factory() as session:
                            state_before_list_cases = await _query_state(session, full=True)
                    except Exception as exc:
                        add_stage_error("query_state_before_list_cases", exc)

                    async def list_cases_factory():
                        async with session_factory() as session:
                            repo = GuideLoopRepository(session, now=lambda: clock["now"])
                            listed = await repo.list_cases()
                            await session.commit()
                            return listed

                    try:
                        listed_result = await _timed_async(list_cases_factory)
                    except Exception as exc:
                        listed_result = {
                            "status": "error", "output": None,
                            "error": {"type": type(exc).__name__, "message": str(exc)},
                            "elapsed_ms": 0.0,
                        }
                    if listed_result.get("status") == "error":
                        add_stage_error("list_cases", listed_result.get("error") or {})

                    try:
                        async with session_factory() as session:
                            final_state = await _query_state(session, full=True)
                    except Exception as exc:
                        add_stage_error("query_final_state", exc)
                except Exception as exc:
                    add_stage_error("arm_execution", exc)
            finally:
                if patch_entered and patch_context is not None:
                    try:
                        patch_context.__exit__(None, None, None)
                    except Exception as exc:
                        add_stage_error("baseline_patch_exit", exc)
    finally:
        if engine is not None:
            try:
                await engine.dispose()
            except Exception as exc:
                add_stage_error("engine_dispose", exc)

    return {
        "arm": arm,
        "steps": step_results,
        "stage_errors": stage_errors,
        "list_cases": listed_result,
        "state_before_list_cases": None if state_before_list_cases is None else _sanitize(state_before_list_cases),
        "final_state": None if final_state is None else _sanitize(final_state),
        "total_elapsed_ms": round(sum(step["elapsed_ms"] for step in step_results), 4),
    }


# ---------------------------------------------------------------------------
# Expected-behavior evaluation and paired comparison
# ---------------------------------------------------------------------------

def _project_observation_for_expected(obs: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": obs.get("event_id"),
        "cluster_id": obs.get("cluster_id"),
        "requested_cluster_id": obs.get("requested_cluster_id"),
        "match_decision": obs.get("match_decision"),
        "reason_code": obs.get("reason_code"),
        "queried_date": obs.get("queried_date"),
        "poi_id": obs.get("poi_id"),
        "target_id": obs.get("target_id"),
        "category": obs.get("category"),
        "origin": obs.get("origin"),
        "evidence_ids": obs.get("evidence_ids"),
    }


def _project_state(state: dict[str, Any]) -> dict[str, Any]:
    observations = [
        {
            "event_id": obs.get("event_id"),
            "cluster_id": obs.get("cluster_id"),
            "requested_cluster_id": obs.get("requested_cluster_id"),
            "match_decision": obs.get("match_decision"),
            "reason_code": obs.get("reason_code"),
        }
        for obs in (state.get("observations") or [])
    ]
    cases = [
        {
            "cluster_id": item.get("cluster_id"),
            "category": item.get("category"),
            "status": item.get("status"),
        }
        for item in (state.get("cases") or [])
    ]
    observations.sort(key=lambda item: str(item.get("event_id")))
    cases.sort(key=lambda item: str(item.get("cluster_id")))
    return {
        "observation_count": state.get("observation_count"),
        "case_count": state.get("case_count"),
        "observations": observations,
        "cases": cases,
    }


def evaluate_expected(arm_result: dict[str, Any], expected: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    expected_steps = expected["steps"]
    actual_steps = arm_result.get("steps") or []
    if len(actual_steps) != len(expected_steps):
        failures.append(f"step count {len(actual_steps)} != expected {len(expected_steps)}")
    for exp_step, act_step in zip(expected_steps, actual_steps):
        prefix = f"step {exp_step['step']}"
        if exp_step["status"] == "ok":
            if act_step["status"] != "ok":
                failures.append(f"{prefix}: expected ok, got {act_step.get('error')}")
            else:
                out = act_step.get("output") or {}
                for key in ("duplicate", "cluster_id", "match_decision", "reason_code"):
                    if key not in exp_step:
                        continue
                    if key == "duplicate":
                        actual_duplicate = out.get(key)
                        if type(actual_duplicate) is not bool:
                            failures.append(
                                f"{prefix}.duplicate type must be bool, got "
                                f"{type(actual_duplicate).__name__}: {actual_duplicate!r}"
                            )
                            continue
                    if out.get(key) != exp_step[key]:
                        failures.append(f"{prefix}.{key}: {out.get(key)!r} != {exp_step[key]!r}")
        else:
            if act_step["status"] != "error":
                failures.append(f"{prefix}: expected error {exp_step['error_type']}, got {act_step.get('output')}")
            else:
                err = act_step.get("error") or {}
                if err.get("type") != exp_step["error_type"]:
                    failures.append(f"{prefix}.error_type: {err.get('type')!r} != {exp_step['error_type']!r}")
                needle = exp_step.get("error_message_contains")
                if needle and needle not in str(err.get("message", "")):
                    failures.append(f"{prefix}.error_message missing {needle!r}: {err.get('message')!r}")
        exp_state = exp_step.get("state_after")
        if exp_state is not None:
            act_state = act_step.get("state_after")
            if act_state is None:
                failures.append(f"{prefix}.state_after: missing")
            else:
                expected_projected = _project_state(exp_state)
                actual_projected = _project_state(act_state)
                if expected_projected != actual_projected:
                    paths = _diff_paths(expected_projected, actual_projected)
                    failures.append(
                        f"{prefix}.state_after mismatch paths={paths}: "
                        f"expected={json.dumps(expected_projected, ensure_ascii=False, sort_keys=True)} "
                        f"actual={json.dumps(actual_projected, ensure_ascii=False, sort_keys=True)}"
                    )

    def check_persisted_state(label: str, state: dict[str, Any] | None) -> None:
        if not isinstance(state, dict):
            failures.append(f"{label}: missing state")
            return
        actual_obs = state.get("observations") or []
        expected_obs = expected["observations"]
        actual_obs_by_id = {obs.get("event_id"): obs for obs in actual_obs}
        expected_ids = [obs["event_id"] for obs in expected_obs]
        if sorted(str(key) for key in actual_obs_by_id) != sorted(str(key) for key in expected_ids):
            failures.append(
                f"{label}: observation ids {sorted(str(key) for key in actual_obs_by_id)} "
                f"!= expected {sorted(str(key) for key in expected_ids)}"
            )
        for exp_obs in expected_obs:
            act_obs = actual_obs_by_id.get(exp_obs["event_id"])
            if act_obs is None:
                continue
            projected = _project_observation_for_expected(act_obs)
            for key, exp_value in exp_obs.items():
                if projected.get(key) != exp_value:
                    failures.append(
                        f"{label}: observation {exp_obs['event_id']}.{key}: "
                        f"{projected.get(key)!r} != {exp_value!r}"
                    )

        actual_cases = {item.get("cluster_id"): item for item in (state.get("cases") or [])}
        expected_cases = expected["cases"]
        if sorted(str(key) for key in actual_cases) != sorted(
            str(item["cluster_id"]) for item in expected_cases
        ):
            failures.append(
                f"{label}: case ids {sorted(str(key) for key in actual_cases)} "
                f"!= expected {sorted(str(item['cluster_id']) for item in expected_cases)}"
            )
        for exp_case in expected_cases:
            act_case = actual_cases.get(exp_case["cluster_id"])
            if act_case is None:
                continue
            for key, exp_value in exp_case.items():
                if act_case.get(key) != exp_value:
                    failures.append(
                        f"{label}: case {exp_case['cluster_id']}.{key}: "
                        f"{act_case.get(key)!r} != {exp_value!r}"
                    )

    # Score state immediately after every record step, then before list_cases
    # (so list_cases' own purge_expired cannot hide a record() cleanup failure),
    # and finally after list_cases.
    check_persisted_state("state_before_list_cases", arm_result.get("state_before_list_cases"))
    check_persisted_state("final_state", arm_result.get("final_state"))

    listed = arm_result.get("list_cases") or {"status": "error", "error": "missing list_cases result"}
    if listed.get("status") != "ok":
        failures.append(f"list_cases error: {listed.get('error')}")
    elif not isinstance(listed.get("output"), list):
        failures.append("list_cases output is not a list")
    else:
        output_items = listed["output"]
        expected_listed = expected["listed_cases"]
        malformed_indices = [
            index for index, item in enumerate(output_items) if not isinstance(item, dict)
        ]
        if malformed_indices:
            failures.append(
                "list_cases malformed non-dict elements at indices "
                f"{malformed_indices}: {[type(output_items[i]).__name__ for i in malformed_indices]}"
            )
        if len(output_items) != len(expected_listed):
            failures.append(
                f"list_cases returned count {len(output_items)} != expected {len(expected_listed)}"
            )
        listed_by_id: dict[str, dict[str, Any]] = {}
        duplicate_ids: list[str] = []
        invalid_id_indices: list[int] = []
        for index, item in enumerate(output_items):
            if not isinstance(item, dict):
                continue
            cluster_id = item.get("cluster_id")
            if not isinstance(cluster_id, str) or not cluster_id:
                invalid_id_indices.append(index)
                continue
            if cluster_id in listed_by_id:
                duplicate_ids.append(cluster_id)
                continue
            listed_by_id[cluster_id] = item
        if invalid_id_indices:
            failures.append(
                f"list_cases elements with missing/invalid cluster_id at indices {invalid_id_indices}"
            )
        if duplicate_ids:
            failures.append(
                f"list_cases duplicate cluster_id values: {sorted(set(duplicate_ids))}"
            )
        if not malformed_indices and sorted(listed_by_id) != sorted(
            str(item["cluster_id"]) for item in expected_listed
        ):
            failures.append(
                f"listed case ids {sorted(listed_by_id)} "
                f"!= expected {sorted(str(item['cluster_id']) for item in expected_listed)}"
            )
        for exp_listed in expected_listed:
            act_listed = listed_by_id.get(exp_listed["cluster_id"])
            if act_listed is None:
                continue
            for key, exp_value in exp_listed.items():
                if key == "cluster_id":
                    continue
                if act_listed.get(key) != exp_value:
                    failures.append(
                        f"listed[{exp_listed['cluster_id']}].{key}: "
                        f"{act_listed.get(key)!r} != {exp_value!r}"
                    )
    return {"pass": not failures, "failures": failures}


def behavior_signature(arm_result: dict[str, Any]) -> dict[str, Any]:
    final_state = arm_result.get("final_state") or {}
    return {
        "steps": [
            {
                "status": step["status"],
                "output": None if step["output"] is None else {
                    "event_id": step["output"]["event_id"],
                    "cluster_id": step["output"]["cluster_id"],
                    "requested_cluster_id": step["output"]["requested_cluster_id"],
                    "match_decision": step["output"]["match_decision"],
                    "reason_code": step["output"]["reason_code"],
                    "duplicate": step["output"]["duplicate"],
                },
                "error": step["error"],
                "error_stage": step.get("error_stage"),
            }
            for step in (arm_result.get("steps") or [])
        ],
        "stage_errors": arm_result.get("stage_errors") or [],
        "list_cases": {
            "status": (arm_result.get("list_cases") or {}).get("status"),
            "error": (arm_result.get("list_cases") or {}).get("error"),
        },
        "final_observations": [
            {
                "event_id": obs["event_id"],
                "cluster_id": obs["cluster_id"],
                "requested_cluster_id": obs["requested_cluster_id"],
                "match_decision": obs["match_decision"],
                "reason_code": obs["reason_code"],
            }
            for obs in (final_state.get("observations") or [])
        ],
        "final_cases": [
            {"cluster_id": c["cluster_id"], "category": c["category"], "status": c["status"]}
            for c in (final_state.get("cases") or [])
        ],
    }


def _diff_paths(left: Any, right: Any, prefix: str = "") -> list[str]:
    if type(left) is not type(right):
        return [prefix or "$"]
    if isinstance(left, dict):
        paths = []
        for key in sorted(set(left) | set(right)):
            path = f"{prefix}.{key}" if prefix else key
            if key not in left or key not in right:
                paths.append(path)
            else:
                paths.extend(_diff_paths(left[key], right[key], path))
        return paths
    if isinstance(left, list):
        if len(left) != len(right):
            return [prefix or "$"]
        paths = []
        for idx, (a, b) in enumerate(zip(left, right)):
            paths.extend(_diff_paths(a, b, f"{prefix}[{idx}]"))
        return paths
    return [] if left == right else [prefix or "$"]


def _collect_unexpected_step_errors(case_id: str, arm_name: str,
                                    arm_result: dict[str, Any],
                                    expected: dict[str, Any]) -> list[dict[str, Any]]:
    expected_error_types = {
        step["step"]: step.get("error_type")
        for step in expected["steps"] if step["status"] == "error"
    }
    unexpected: list[dict[str, Any]] = []
    for step in arm_result.get("steps") or []:
        if step.get("status") != "error":
            continue
        error = step.get("error") or {}
        expected_type = expected_error_types.get(step["step"])
        stage = step.get("error_stage")
        if expected_type != error.get("type") or stage != "record":
            unexpected.append({
                "evaluation": "unexpected_step_error",
                "case_id": case_id,
                "arm": arm_name,
                "step": step["step"],
                "stage": stage,
                "error": error,
                "expected_error_type": expected_type,
            })
    return unexpected


def _collect_stage_errors(case_id: str, arm_name: str,
                          arm_result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "evaluation": "unexpected_stage_error",
            "case_id": case_id,
            "arm": arm_name,
            "step": item.get("step"),
            "stage": item.get("stage"),
            "error": item.get("error"),
        }
        for item in (arm_result.get("stage_errors") or [])
    ]


async def _run_benchmark_async(repo_root: Path, run_command: str, seed: int) -> dict[str, Any]:
    conflicts = _claimed_source_conflicts(repo_root)
    if conflicts:
        raise RuntimeError("导入模块并非来自当前 worktree backend，拒绝运行: " + "; ".join(conflicts))
    preflight = await _sqlite_preflight()
    if not preflight["ok"]:
        raise RuntimeError("SQLite 不可用或初始化失败，未伪造执行: " + "; ".join(preflight["blockers"]))
    data_hashes, titles, aliases = _load_processed_sources(repo_root)
    cases, fixture_hash = build_record_cases(titles, aliases, repo_root=repo_root, seed=seed)
    repository_module = sys.modules["app.repositories.guide_loop"]
    original_repository_match_pair = repository_module.match_pair
    if original_repository_match_pair is not matching_module.match_pair:
        raise RuntimeError("GuideLoopRepository 模块未使用当前匹配实现，拒绝套用对照补丁")
    results: list[dict[str, Any]] = []
    baseline_design_failures: list[dict[str, Any]] = []
    for case in cases:
        # Strictly serial arms: treatment first, then process-global control patch.
        treatment = await _execute_arm(case, "treatment")
        baseline = await _execute_arm(case, "baseline_guard_removed")
        restored = repository_module.match_pair is original_repository_match_pair
        restored_failure = None
        if not restored:
            repository_module.match_pair = original_repository_match_pair
            still_broken = repository_module.match_pair is not original_repository_match_pair
            restored_failure = {
                "case_id": case["case_id"],
                "kind": "baseline_patch_not_restored",
                "forced_restore_succeeded": not still_broken,
            }
            baseline_design_failures.append(restored_failure)
        treatment_eval = evaluate_expected(treatment, case["expected"])
        baseline_eval = evaluate_expected(baseline, case["baseline_expected"])
        treatment["expected_evaluation"] = treatment_eval
        baseline["expected_evaluation"] = baseline_eval
        treatment_sig = behavior_signature(treatment)
        baseline_sig = behavior_signature(baseline)
        raw_diff_paths = _diff_paths(treatment_sig, baseline_sig)
        treatment_step_unexpected = _collect_unexpected_step_errors(
            case["case_id"], "treatment", treatment, case["expected"]
        )
        baseline_step_unexpected = _collect_unexpected_step_errors(
            case["case_id"], "baseline_guard_removed", baseline, case["baseline_expected"]
        )
        treatment_stage = _collect_stage_errors(case["case_id"], "treatment", treatment)
        baseline_stage = _collect_stage_errors(case["case_id"], "baseline_guard_removed", baseline)
        treatment_unexpected = treatment_step_unexpected + treatment_stage
        baseline_unexpected = baseline_step_unexpected + baseline_stage
        if not baseline_eval["pass"]:
            baseline_design_failures.append({
                "case_id": case["case_id"],
                "kind": "baseline_expected_behavior_mismatch",
                "failures": baseline_eval["failures"],
            })
        arms_clean = (
            not treatment_unexpected and not baseline_unexpected and restored_failure is None
        )
        comparison_reasons: list[str] = []
        if not treatment_eval["pass"]:
            comparison_reasons.append("treatment_expected_failed")
        if not baseline_eval["pass"]:
            comparison_reasons.append("baseline_expected_failed")
        if treatment_unexpected:
            comparison_reasons.append("treatment_unexpected_errors")
        if baseline_unexpected:
            comparison_reasons.append("baseline_unexpected_errors")
        if restored_failure is not None:
            comparison_reasons.append("baseline_patch_not_restored")
        # Only clean, expectation-passing pairs are comparable. Failed,
        # crashed, malformed or control-design-failed pairs are "incomparable"
        # and are neither valid differences nor valid matches.
        if comparison_reasons:
            comparison_status = "incomparable"
        elif raw_diff_paths:
            comparison_status = "valid_difference"
        else:
            comparison_status = "valid_identical"
        behavior_differs = comparison_status == "valid_difference"
        behavior_identical = comparison_status == "valid_identical"
        input_record = {
            "case_id": case["case_id"],
            "seed": seed,
            "steps": case["steps"],
            "isolation": "fresh in-memory SQLite database per case and per arm",
            "arm_inputs_identical": True,
            "input_note": (
                "两组顺序读取同一 steps fixture 字典构造请求；input_sha256 仅哈希报告内 steps，"
                "未独立抓取/哈希运行时实际参数对象。"
            ),
        }
        results.append({
            "case_id": case["case_id"],
            "scenario_tag": "synthetic",
            "focus": case["focus"],
            "description": case["description"],
            "input": input_record,
            "input_sha256": _sha256_json(case["steps"]),
            "expected": case["expected"],
            "baseline_expected": case["baseline_expected"],
            "baseline_expected_definition": case["baseline_expected_definition"],
            "treatment": treatment,
            "baseline_guard_removed": baseline,
            "treatment_expected_pass": treatment_eval["pass"],
            "baseline_expected_pass": baseline_eval["pass"],
            "treatment_unexpected_errors": treatment_unexpected,
            "baseline_unexpected_errors": baseline_unexpected,
            "baseline_design_failure": bool(
                not baseline_eval["pass"] or restored_failure is not None
            ),
            "behavior_comparison_status": comparison_status,
            "behavior_incomparability_reasons": comparison_reasons,
            "behavior_differs_from_baseline": behavior_differs,
            "behavior_identical_to_baseline": behavior_identical,
            "behavior_diff_paths": raw_diff_paths if behavior_differs else [],
            "behavior_diff_raw_paths": raw_diff_paths,
            "same_input_for_both_arms": True,
        })

    treatment_failed = [r["case_id"] for r in results if not r["treatment_expected_pass"]]
    baseline_failed = [r["case_id"] for r in results if not r["baseline_expected_pass"]]
    treatment_unexpected_errors: list[dict[str, Any]] = []
    baseline_unexpected_errors: list[dict[str, Any]] = []
    treatment_stage_errors: list[dict[str, Any]] = []
    baseline_stage_errors: list[dict[str, Any]] = []
    for r in results:
        for item in r["treatment_unexpected_errors"]:
            treatment_unexpected_errors.append(item)
            if item.get("evaluation") == "unexpected_stage_error":
                treatment_stage_errors.append(item)
        for item in r["baseline_unexpected_errors"]:
            baseline_unexpected_errors.append(item)
            if item.get("evaluation") == "unexpected_stage_error":
                baseline_stage_errors.append(item)
    different_ids = [
        r["case_id"] for r in results
        if r["behavior_comparison_status"] == "valid_difference"
    ]
    identical_ids = [
        r["case_id"] for r in results
        if r["behavior_comparison_status"] == "valid_identical"
    ]
    incomparable_ids = [
        r["case_id"] for r in results
        if r["behavior_comparison_status"] == "incomparable"
    ]
    incomparable_details = [
        {"case_id": r["case_id"], "reasons": r["behavior_incomparability_reasons"]}
        for r in results if r["behavior_comparison_status"] == "incomparable"
    ]
    design_failed_ids = sorted({item["case_id"] for item in baseline_design_failures})
    script_path = Path(__file__).resolve()
    gate_failures = []
    if treatment_failed:
        gate_failures.append(f"treatment expected failures={treatment_failed}")
    if baseline_failed:
        gate_failures.append(f"baseline design/expected behavior failures={baseline_failed}")
    if treatment_unexpected_errors:
        gate_failures.append(
            f"treatment unexpected errors={len(treatment_unexpected_errors)}"
        )
    if baseline_unexpected_errors:
        gate_failures.append(
            f"baseline unexpected errors={len(baseline_unexpected_errors)}"
        )
    if baseline_design_failures:
        gate_failures.append(
            f"baseline design failures={len(baseline_design_failures)} cases={design_failed_ids}"
        )
    meta = {
        "experiment_id": "guide_loop_record_sqlite_synthetic_v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "run_command": run_command,
        "repo_root": str(repo_root),
        "script_path": "eval/competition_innovation/record_benchmark.py",
        "script_sha256": _sha256_file(script_path),
        "fixture_sha256": fixture_hash,
        "seed": seed,
        "git": _git_info(repo_root),
        "dependencies": _dependency_versions(),
        "source_file_sha256": _source_file_info(repo_root),
        "data_source_sha256": data_hashes,
        "sqlite_preflight": preflight,
        "isolation": (
            "每个用例、每个分支各自新建独立的 sqlite+aiosqlite:///:memory: 内存数据库并 "
            "Base.metadata.create_all；不落盘、不连接生产库、不执行迁移链也不验证 PostgreSQL 方言。"
            "处理组与对照严格串行执行，每请求步骤新建 AsyncSession（参照 backend get_db_session 的每请求新会话边界）。"
        ),
        "session_model": (
            "参照 backend/app/core/deps.py::get_db_session 的每请求新 AsyncSession 边界；"
            "实测若复用同一 AsyncSession 并在 rollback/重新加载后调用 list_cases→purge_expired，"
            "SQLite 返回的 naive datetime 与 timezone-aware cutoff 会在 SQLAlchemy ORM 同步评估中触发 "
            "TypeError('can\\'t compare offset-naive and offset-aware datetimes')，因此本基准不复用该会话；"
            "该限制仅记录此 SQLite 内存路径，不代表已验证其它数据库或连接池行为。"
        ),
        "control_patch_model": (
            "对照通过进程内对 app.repositories.guide_loop.match_pair 的全局符号替换实现（串行全局替换）："
            "两分支在同一进程同一事件循环中串行运行，处理组完成后再执行对照，不能与并发请求/线程/并发基准同时运行；"
            "每个对照分支在 finally 中恢复原函数并由运行器校验符号身份，恢复失败会记入对照设计失败严格门禁。"
        ),
        "input_model": (
            "处理组与对照按同一用例的同一 steps fixture 字典顺序构造 ObservationCreate；"
            "input_sha256 仅对报告内用例 steps 计算哈希，未独立抓取或比对两组运行时实际参数对象，"
            "也未覆盖真实语义输入/并发请求/HTTP 层。"
        ),
        "reproducibility_model": (
            "相同脚本、源码、data/processed 数据、依赖版本与 seed 下 fixture/预期内容确定性生成；"
            "整份结果仍包含 generated_at_utc、单次耗时、git dirty 状态与本机绝对路径，"
            "跨机器、依赖升级或数据/源码变更时不保证逐字节复现，也未提供容器锁或独立复跑校验。"
        ),
        "behavior_signature_scope": {
            "fields_compared": [
                "steps[].status",
                "steps[].output (selected fields: event_id/cluster_id/requested_cluster_id/match_decision/reason_code/duplicate raw value)",
                "steps[].error and steps[].error_stage",
                "stage_errors",
                "list_cases.status and list_cases.error",
                "final_state.observations[] selected base fields (event_id/cluster_id/requested_cluster_id/match_decision/reason_code)",
                "final_state.cases[] (cluster_id/category/status)",
            ],
            "note": (
                "有效一致（valid_identical）仅表示上述所比较的 behavior_signature 相同，"
                "不代表全部输出字段、完整返回对象、未评分字段或全部持久化状态等价；"
                "未评分字段不在签名比较范围内。"
            ),
        },
        "baseline_implementation": (
            "同一 GuideLoopRepository.record 与 SQLite 流程；仅在 baseline 执行期间于进程内临时全局替换 "
            "app.repositories.guide_loop.match_pair 为只保留分数阈值、移除 poi/target/日期/缺失范围/缺失目标护栏的版本，"
            "finally 中恢复原函数；每个用例预定义了独立的对照预期行为（与处理组预期分开评分），"
            "对照异常、意外步骤/阶段错误与对照设计失败不计作预期差异并进入严格门禁；未修改生产文件。"
        ),
        "treatment_definition": "直接调用工作区 backend 的 GuideLoopRepository.record；API 式成功后 commit、ValueError 后 rollback；每步及 list_cases 前后状态均按预定义预期评分。",
        "synthetic_data_only": True,
        "network_calls": False,
        "model_calls": False,
        "scoring_scope": SCORING_SCOPE,
        "gate_failures": gate_failures,
        "limitations": [
            DATA_DISCLAIMER,
            "本实验只验证 GuideLoopRepository.record 在隔离内存 SQLite 上的写入、重复投递、冲突回滚、clarify 兄弟 cluster、日期兄弟 cluster、逐步状态与清理分支；不代表真实语义聚类质量或游客收益。",
            "对照仅移除了 match_pair 护栏并复用同一真实 repository/SQLite 流程，属于离线护栏移除对照，不是完整产品基线或线上 A/B 对照；对照替换是进程级全局符号修改且要求严格串行执行，不支持并发隔离。",
            "SQLite 限制：仅使用内存 sqlite+aiosqlite 与 create_all，不验证 PostgreSQL 特性、类型/时间语义差异、并发写入/锁竞争、真实身份鉴权、HTTP API 层、触发器/迁移链；生产代码未修改。",
            "SQLite 会话兼容性限制：按 API 每请求新 session 路径 record/list_cases 可运行；复用同一 AsyncSession 并在 rollback/重新加载后触发 purge_expired 时会因 naive/aware datetime 比较抛出 TypeError，本基准未采用该复用方式并如实记录。",
            "输入与可复现限制：问题文本/景点名取自 data/processed 仅贴近措辞；全部事件、会话、聚类编号、日期与预期均为 seed 固定的合成 fixture，非独立标注非保留集；两组顺序读取同一 fixture，input_sha256 只哈希报告输入而非独立抓取运行时参数；相同脚本/数据/依赖/种子下 fixture 确定性生成，但整次输出含时间戳、单次耗时、本机路径与 git 状态，不保证跨环境逐字节复现。",
            "逐例耗时为本机单次调用计时，不用于性能结论或显著性推断。",
            "评分范围仅限选定字段：observation 的 replay_id、session_key、text、unit_id、result_code、created_at，以及 list_cases 的 replay_ids、sample_questions、draft、draft_id、verification、active_revision_id 等未评分字段不参与预期匹配或门禁；duplicate 保留原值且严格要求 type(duplicate) is bool，非 bool 视为格式错误并逐例失败、进入严格门禁；本基准不是完整输出 schema/全字段校验。",
            "比较分类：只有两组都通过各自预定义预期且无意外异常/阶段错误/对照设计失败的配对才可比较，再分为有效差异或有效一致；失败、崩溃、畸形返回等配对归为不可比较，不计入一致或差异。有效一致仅指所比较 behavior_signature 相同，不代表全部字段或完整返回对象等价（签名范围见 meta.behavior_signature_scope）。",
            "当前评测文件为本地未跟踪新增资料，不包含在现有提交 c9af839 中；命令中的 /Users/yumir/... 为本机专用路径。",
        ],
    }
    summary = {
        "case_count": len(results),
        "synthetic_case_count": len(results),
        "paired_same_input_case_count": len(results),
        "treatment_expected_pass": _ratio(sum(r["treatment_expected_pass"] for r in results), len(results)),
        "baseline_expected_pass": _ratio(
            sum(r["baseline_expected_pass"] for r in results), len(results)
        ),
        "treatment_failed_case_ids": treatment_failed,
        "baseline_expected_failed_case_ids": baseline_failed,
        "baseline_design_failed_case_ids": design_failed_ids,
        "baseline_design_failure_count": len(baseline_design_failures),
        "treatment_unexpected_error_count": len(treatment_unexpected_errors),
        "treatment_unexpected_step_error_count": sum(
            1 for item in treatment_unexpected_errors
            if item.get("evaluation") == "unexpected_step_error"
        ),
        "treatment_stage_error_count": len(treatment_stage_errors),
        "baseline_unexpected_error_count": len(baseline_unexpected_errors),
        "baseline_unexpected_step_error_count": sum(
            1 for item in baseline_unexpected_errors
            if item.get("evaluation") == "unexpected_step_error"
        ),
        "baseline_stage_error_count": len(baseline_stage_errors),
        "behavior_different_case_ids": different_ids,
        "behavior_identical_case_ids": identical_ids,
        "behavior_incomparable_case_ids": incomparable_ids,
        "behavior_incomparable_details": incomparable_details,
        "behavior_comparison_counts": {
            "valid_difference": len(different_ids),
            "valid_identical": len(identical_ids),
            "incomparable": len(incomparable_ids),
        },
        "behavior_difference_note": (
            "只有处理组与对照都通过各自预定义预期且无意外步骤/阶段异常、无对照设计失败时才可比较："
            "所比较的 behavior_signature 不同记为有效差异，相同记为有效一致；失败、崩溃、畸形返回或对照设计失败的配对记为不可比较，"
            "既不计入有效一致也不计入有效差异，并由严格门禁报告。"
            "有效一致只表示所比较签名一致，不代表全部输出字段或未评分字段等价；"
            "有效差异仅说明移除护栏后同一输入上的行为变化，不解读为真实语义聚类优劣或游客收益。"
        ),
    }
    return {
        "meta": meta,
        "summary": summary,
        "cases": results,
        "failures": {
            "treatment_expected_failed_case_ids": treatment_failed,
            "baseline_expected_failed_case_ids": baseline_failed,
            "treatment_unexpected_errors": treatment_unexpected_errors,
            "baseline_unexpected_errors": baseline_unexpected_errors,
            "treatment_stage_errors": treatment_stage_errors,
            "baseline_stage_errors": baseline_stage_errors,
            "baseline_design_failures": baseline_design_failures,
        },
    }


def run_benchmark(repo_root: Path = DEFAULT_REPO_ROOT, run_command: str = "", *, seed: int = SEED) -> dict[str, Any]:
    return asyncio.run(_run_benchmark_async(repo_root.resolve(), run_command or " ".join(sys.argv), seed))


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------

def _arm_state_list(arm: dict[str, Any], key: str) -> list[Any]:
    state = arm.get("final_state") or {}
    return state.get(key) or []


def write_outputs(result: dict[str, Any], output_dir: Path) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "record_benchmark.json"
    md_path = output_dir / "record_benchmark.md"
    cases_csv_path = output_dir / "record_cases.csv"
    steps_csv_path = output_dir / "record_steps.csv"

    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    case_rows = []
    step_rows = []
    for case in result["cases"]:
        treatment = case["treatment"]
        baseline = case["baseline_guard_removed"]
        case_rows.append({
            "case_id": case["case_id"],
            "scenario_tag": case["scenario_tag"],
            "focus": case["focus"],
            "description": case["description"],
            "input_sha256": case["input_sha256"],
            "input": json.dumps(case["input"]["steps"], ensure_ascii=False, sort_keys=True, allow_nan=False),
            "expected": json.dumps(case["expected"], ensure_ascii=False, sort_keys=True, allow_nan=False),
            "baseline_expected": json.dumps(case.get("baseline_expected"), ensure_ascii=False, sort_keys=True, allow_nan=False),
            "baseline_expected_definition": case.get("baseline_expected_definition"),
            "treatment_expected_pass": case["treatment_expected_pass"],
            "treatment_failures": json.dumps(treatment.get("expected_evaluation", {}).get("failures", []), ensure_ascii=False),
            "treatment_steps": json.dumps([
                {"step": s["step"], "status": s["status"], "output": s["output"], "error": s["error"],
                 "error_stage": s.get("error_stage"), "elapsed_ms": s["elapsed_ms"],
                 "state_after": s.get("state_after")} for s in treatment.get("steps", [])
            ], ensure_ascii=False, sort_keys=True),
            "treatment_stage_errors": json.dumps(treatment.get("stage_errors") or [], ensure_ascii=False, sort_keys=True),
            "treatment_final_observations": json.dumps(_arm_state_list(treatment, "observations"), ensure_ascii=False, sort_keys=True),
            "treatment_final_cases": json.dumps(_arm_state_list(treatment, "cases"), ensure_ascii=False, sort_keys=True),
            "baseline_expected_pass": case["baseline_expected_pass"],
            "baseline_failures": json.dumps(baseline.get("expected_evaluation", {}).get("failures", []), ensure_ascii=False),
            "baseline_steps": json.dumps([
                {"step": s["step"], "status": s["status"], "output": s["output"], "error": s["error"],
                 "error_stage": s.get("error_stage"), "elapsed_ms": s["elapsed_ms"],
                 "state_after": s.get("state_after")} for s in baseline.get("steps", [])
            ], ensure_ascii=False, sort_keys=True),
            "baseline_stage_errors": json.dumps(baseline.get("stage_errors") or [], ensure_ascii=False, sort_keys=True),
            "baseline_final_observations": json.dumps(_arm_state_list(baseline, "observations"), ensure_ascii=False, sort_keys=True),
            "baseline_final_cases": json.dumps(_arm_state_list(baseline, "cases"), ensure_ascii=False, sort_keys=True),
            "baseline_design_failure": case.get("baseline_design_failure", False),
            "behavior_comparison_status": case.get("behavior_comparison_status"),
            "behavior_incomparability_reasons": json.dumps(
                case.get("behavior_incomparability_reasons", []), ensure_ascii=False
            ),
            "behavior_differs_from_baseline": case["behavior_differs_from_baseline"],
            "behavior_identical_to_baseline": case.get("behavior_identical_to_baseline", False),
            "behavior_diff_paths": json.dumps(case["behavior_diff_paths"], ensure_ascii=False),
            "behavior_diff_raw_paths": json.dumps(case.get("behavior_diff_raw_paths", []), ensure_ascii=False),
        })
        for arm_name, arm in (("treatment", treatment), ("baseline_guard_removed", baseline)):
            for step in arm.get("steps", []):
                step_rows.append({
                    "case_id": case["case_id"],
                    "arm": arm_name,
                    "scenario_tag": case["scenario_tag"],
                    "step": step["step"],
                    "at": step["at"],
                    "status": step["status"],
                    "output": "" if step["output"] is None else json.dumps(step["output"], ensure_ascii=False, sort_keys=True),
                    "error": "" if step["error"] is None else json.dumps(step["error"], ensure_ascii=False, sort_keys=True),
                    "error_stage": step.get("error_stage") or "",
                    "elapsed_ms": step["elapsed_ms"],
                    "state_after": json.dumps(step.get("state_after"), ensure_ascii=False, sort_keys=True),
                })
    with cases_csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(case_rows[0].keys()))
        writer.writeheader()
        writer.writerows(case_rows)
    with steps_csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(step_rows[0].keys()))
        writer.writeheader()
        writer.writerows(step_rows)
    md_path.write_text(render_markdown(result), encoding="utf-8")
    return {"json": json_path, "markdown": md_path, "cases_csv": cases_csv_path, "steps_csv": steps_csv_path}


def _rate_text(entry: dict[str, Any]) -> str:
    if entry.get("rate") is None:
        return f"N/A（{entry.get('note', '无有效样本')}）"
    return f"{entry['numerator']}/{entry['denominator']} = {entry['rate']:.2%}"


def render_markdown(result: dict[str, Any]) -> str:
    meta = result["meta"]
    summary = result["summary"]
    lines = [
        "# GuideLoopRepository.record 隔离 SQLite 合成对照结果",
        "",
        f"> **声明**：{meta['synthetic_data_only'] and '全部场景为固定种子合成 fixture，非独立标注、非保留集；'}"
        "本实验真实调用工作区 `GuideLoopRepository.record`，不调用网络/模型，不宣称真实语义聚类或游客收益。",
        "",
        "## 环境、脚本与 fixture 哈希",
        "",
        f"- 生成时间（UTC）：`{meta['generated_at_utc']}`",
        f"- 代码提交：`{meta['git']['commit']}`（工作区未提交改动：`{meta['git']['dirty_worktree']}`；评测文件为本地未跟踪新增资料，不包含在现有提交中）",
        f"- 脚本：`{meta['script_path']}`；SHA-256：`{meta['script_sha256']}`",
        f"- Fixture：`seed={meta['seed']}`；SHA-256：`{meta['fixture_sha256']}`",
        f"- 运行命令：`{meta['run_command']}`",
        f"- Python：`{meta['dependencies'].get('python')}`（`{meta['dependencies'].get('python_executable')}`）",
        f"- SQLite：`{meta['dependencies'].get('sqlite3')}`；引擎：`{meta['sqlite_preflight']['engine']}`；预检：`{meta['sqlite_preflight']['ok']}`",
        "- 依赖版本：`" + ", ".join(
            f"{k}={v}" for k, v in meta["dependencies"].items()
            if k not in {"python", "python_executable", "sqlite3"}
        ) + "`",
        f"- 隔离方式：{meta['isolation']}",
        f"- 会话边界：{meta.get('session_model', '')}",
        f"- 对照全局替换方式：{meta.get('control_patch_model', '')}",
        f"- 输入边界：{meta.get('input_model', '')}",
        f"- 可复现边界：{meta.get('reproducibility_model', '')}",
        f"- 评分范围（仅选定字段）：{meta.get('scoring_scope', {}).get('note', '')}",
        f"- 签名比较范围：{meta.get('behavior_signature_scope', {}).get('note', '')}",
        "- 未评分字段（不参与门禁）：`" + ", ".join(
            [
                *meta.get("scoring_scope", {}).get("unscored_fields_not_in_gate", {}).get("observation_full_state", []),
                *meta.get("scoring_scope", {}).get("unscored_fields_not_in_gate", {}).get("list_cases", []),
                *meta.get("scoring_scope", {}).get("unscored_fields_not_in_gate", {}).get("other", []),
            ]
        ) + "`",
        f"- 处理组：{meta['treatment_definition']}",
        f"- 对照实现：{meta['baseline_implementation']}",
        "- 数据来源 SHA-256：",
    ]
    for path, digest in meta["data_source_sha256"].items():
        lines.append(f"  - `{path}`：`{digest}`")
    lines.append("- 被测源码 SHA-256：")
    for path, digest in meta["source_file_sha256"].items():
        lines.append(f"  - `{path}`：`{digest}`")
    lines += [
        f"- 严格门禁：{'通过' if not meta['gate_failures'] else '失败：' + ' | '.join(meta['gate_failures'])}",
        "",
        "## 汇总",
        "",
        f"- 合成用例数：{summary['case_count']}（处理组与对照使用相同候选/观察输入，输入哈希一致的用例数：{summary['paired_same_input_case_count']}）",
        f"- 处理组匹配预定义预期：{_rate_text(summary['treatment_expected_pass'])}；失败用例：{', '.join(summary['treatment_failed_case_ids']) or '无'}",
        f"- 对照（仅移除护栏）匹配其独立预定义对照预期：{_rate_text(summary['baseline_expected_pass'])}；失败用例：{', '.join(summary['baseline_expected_failed_case_ids']) or '无'}",
        f"- 处理组意外异常数：{summary['treatment_unexpected_error_count']}（步骤异常：{summary.get('treatment_unexpected_step_error_count', 0)}，阶段异常：{summary.get('treatment_stage_error_count', 0)}）",
        f"- 对照意外异常数：{summary.get('baseline_unexpected_error_count', 0)}（步骤异常：{summary.get('baseline_unexpected_step_error_count', 0)}，阶段异常：{summary.get('baseline_stage_error_count', 0)}）；对照设计失败数：{summary.get('baseline_design_failure_count', 0)}",
        f"- 有效差异用例（{len(summary['behavior_different_case_ids'])} 个）：{', '.join(summary['behavior_different_case_ids']) or '无'}",
        f"- 有效一致用例（{len(summary['behavior_identical_case_ids'])} 个，仅指所比较签名一致）：{', '.join(summary['behavior_identical_case_ids']) or '无'}",
        f"- 不可比较用例（{len(summary.get('behavior_incomparable_case_ids', []))} 个，不计入一致或差异）：{', '.join(summary.get('behavior_incomparable_case_ids', [])) or '无'}",
        f"- 比较分类计数：{json.dumps(summary.get('behavior_comparison_counts', {}), ensure_ascii=False, sort_keys=True)}",
        f"- 说明：{summary['behavior_difference_note']}",
        "",
        "## 逐例真实状态与预期",
        "",
        "| 用例 | 焦点 | 处理组预期 | 处理组异常/结果 | 对照预定义预期 | 比较分类 | 处理组最终 observations / cases |",
        "|---|---|---|---|---|---|---|",
    ]
    for case in result["cases"]:
        treatment = case["treatment"]
        summary_bits = [
            f"{s['status']}:{('dup=' + str(s['output']['duplicate']) + ',cluster=' + str(s['output']['cluster_id']) + ',decision=' + str(s['output']['match_decision']) + ',reason=' + str(s['output']['reason_code'])) if s['status'] == 'ok' else ((s.get('error_stage') or '?') + ':' + s['error']['type'] + ':' + s['error']['message'])}"
            for s in treatment.get("steps", [])
        ]
        if treatment.get("stage_errors"):
            summary_bits.extend(
                f"stage[{item.get('stage')}]:{item['error']['type']}:{item['error']['message']}"
                for item in treatment["stage_errors"]
            )
        final_state = treatment.get("final_state") or {}
        comparison_label = {
            "valid_difference": "有效差异",
            "valid_identical": "有效一致",
            "incomparable": "不可比较",
        }.get(case.get("behavior_comparison_status"), "不可比较")
        lines.append(
            f"| `{case['case_id']}` | {case['focus']} | {'通过' if case['treatment_expected_pass'] else '失败'} | "
            f"{'; '.join(summary_bits).replace('|', '/')} | "
            f"{'通过' if case['baseline_expected_pass'] else '失败/设计失败'} | "
            f"{comparison_label} | "
            f"{final_state.get('observation_count', 'N/A')} / {final_state.get('case_count', 'N/A')} |"
        )
    lines += ["", "## 失败案例与限制", ""]
    failures = result["failures"]
    lines.append(f"- 处理组预期失败：{', '.join(failures['treatment_expected_failed_case_ids']) or '无'}")
    if failures["treatment_unexpected_errors"]:
        lines.append("- 处理组意外异常：")
        for item in failures["treatment_unexpected_errors"]:
            step_label = f"step {item['step']}" if item.get("step") is not None else "非步骤"
            lines.append(
                f"  - `{item['case_id']}` {step_label} stage={item.get('stage')}："
                f"{item['error']['type']}: {item['error']['message']}"
            )
    else:
        lines.append("- 处理组意外异常：无")
    lines.append(f"- 对照预定义预期未通过用例：{', '.join(failures['baseline_expected_failed_case_ids']) or '无'}")
    if failures.get("baseline_unexpected_errors"):
        lines.append("- 对照意外异常：")
        for item in failures["baseline_unexpected_errors"]:
            step_label = f"step {item['step']}" if item.get("step") is not None else "非步骤"
            lines.append(
                f"  - `{item['case_id']}` {step_label} stage={item.get('stage')}："
                f"{item['error']['type']}: {item['error']['message']}"
            )
    else:
        lines.append("- 对照意外异常：无")
    if failures.get("baseline_design_failures"):
        lines.append("- 对照设计失败：")
        for item in failures["baseline_design_failures"]:
            if item.get("kind") == "baseline_expected_behavior_mismatch":
                lines.append(
                    f"  - `{item['case_id']}` 预定义对照行为不匹配：{'; '.join(item.get('failures', [])) or '未知'}"
                )
            else:
                lines.append(f"  - `{item['case_id']}` {item.get('kind')}")
    else:
        lines.append("- 对照设计失败：无")
    lines += [f"- {item}" for item in meta["limitations"]]
    lines += [
        "- 逐例输入、真实状态、异常与计时详见 `record_benchmark.json`、`record_cases.csv`、`record_steps.csv`。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Isolated SQLite GuideLoopRepository.record synthetic benchmark")
    parser.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument(
        "--strict", action="store_true",
        help="写完结果后若处理组/对照预定义预期失败、任一组出现意外步骤/阶段异常或对照设计失败返回非零",
    )
    args = parser.parse_args(argv)
    run_command = (
        " ".join([Path(sys.executable).as_posix(), Path(__file__).as_posix(), *sys.argv[1:]])
        if argv is None else " ".join(argv)
    )
    try:
        result = run_benchmark(args.repo_root, run_command=run_command, seed=args.seed)
        paths = write_outputs(result, args.output_dir)
    except Exception as exc:
        print(f"RECORD_BENCHMARK_BLOCKED_OR_FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    meta = result["meta"]
    print(f"RECORD_BENCHMARK_COMMIT={meta['git']['commit']}")
    print(f"SCRIPT_SHA256={meta['script_sha256']}")
    print(f"FIXTURE_SHA256={meta['fixture_sha256']}")
    print(f"SEED={meta['seed']} SQLITE={meta['dependencies'].get('sqlite3')} PREFLIGHT={meta['sqlite_preflight']['ok']}")
    summary = result["summary"]
    print(
        f"  cases={summary['case_count']} treatment_pass={summary['treatment_expected_pass']['numerator']}/"
        f"{summary['treatment_expected_pass']['denominator']} baseline_pass={summary['baseline_expected_pass']['numerator']}/"
        f"{summary['baseline_expected_pass']['denominator']} behavior_diff={summary['behavior_different_case_ids']}"
    )
    for key, path in paths.items():
        print(f"  {key}={path}")
    gate_failures = meta.get("gate_failures", [])
    if gate_failures:
        if args.strict:
            print("STRICT_GATE_FAILED: " + " | ".join(gate_failures), file=sys.stderr)
            return 2
        print("WARNING_GATE_FAILED_NONSTRICT: " + " | ".join(gate_failures), file=sys.stderr)
        return 0
    print("RECORD_BENCHMARK_OK" + (" STRICT_GATE_PASSED" if args.strict else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
