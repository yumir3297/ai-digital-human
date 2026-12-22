from __future__ import annotations

import asyncio
import copy
import csv
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT_DIR = Path(__file__).resolve().parents[1]
for path in (str(REPO_ROOT / "backend"), str(EXPERIMENT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import run_benchmark as rb  # noqa: E402


def test_data_sources_and_synthetic_cases_are_explicit():
    hashes, titles, aliases = rb._load_processed_sources(REPO_ROOT)
    assert set(hashes) == {
        "data/processed/knowledge_entries.json",
        "data/processed/faq_entries.json",
    }
    assert all(len(digest) == 64 for digest in hashes.values())
    assert "九龙灌浴" in titles
    assert "九龙灌浴介绍" in aliases

    matching_cases = rb.build_matching_cases(titles, aliases)
    assert len(matching_cases) >= 15
    assert all(case["scenario_tag"] == "synthetic" for case in matching_cases)
    categories = {case["expected"].get("reason_code") for case in matching_cases}
    assert {
        "poi_conflict", "target_conflict", "date_conflict", "missing_date",
        "unknown_scope", "missing_target", "same_scope_high_similarity",
        "below_similarity_threshold",
    }.issubset(categories)
    assert any(case["expected"].get("expect_error") == "ValueError" for case in matching_cases)


def test_matching_planned_denominators_and_expected_exceptions_are_separate():
    _, titles, aliases = rb._load_processed_sources(REPO_ROOT)
    result = rb.run_matching(titles, aliases)
    summary = result["summary"]
    assert summary["case_count"] == 17
    assert summary["planned_scorable_cases"] == 15
    assert len(summary["planned_scorable_case_ids"]) == 15
    assert summary["planned_expected_exception_cases"] == 2
    assert summary["treatment"]["decision_accuracy"] == {
        "numerator": 15, "denominator": 15, "rate": 1.0, "note": None,
    }
    assert summary["treatment"]["runtime_exception_count"] == 2
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["expected_exception_handling"]["rate"] == 1.0
    assert summary["treatment"]["failed_case_ids"] == []
    assert summary["baseline"]["planned_scorable_cases"] == 15
    assert summary["baseline"]["decision_accuracy"]["denominator"] == 15
    assert "不是语义模型评测" in result["interpretation"]
    assert "实际对话分簇" in result["interpretation"]

    for case in result["cases"]:
        assert case["scenario_tag"] == "synthetic"
        assert case["input_sha256"] == rb._sha256_json(case["input"])
        assert case["treatment"]["elapsed_ms"] >= 0
        assert case["baseline"]["elapsed_ms"] >= 0
        if case["expected"].get("expect_error"):
            assert case["planned_scorable"] is False
            assert case["treatment"]["status"] == "error"
            assert case["treatment"]["expected_exception"] is True
            assert case["treatment"]["unexpected_exception"] is False
            assert case["treatment"]["output"] is None
        else:
            assert case["planned_scorable"] is True
            assert case["treatment"]["status"] == "ok"
            assert case["baseline"]["status"] == "ok"

    nan_case = next(c for c in result["cases"] if c["case_id"] == "invalid_score_nan_raises")
    assert nan_case["input"]["score"] == "NaN"
    assert nan_case["treatment"]["error"]["type"] == "ValueError"


def test_matching_unexpected_exception_stays_in_planned_denominator():
    _, titles, aliases = rb._load_processed_sources(REPO_ROOT)
    calls = {"n": 0}

    def faulty_matcher(left, right, score, threshold):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("injected matching unexpected fault")
        return rb.match_pair(left, right, score, threshold)

    result = rb.run_matching(titles, aliases, matcher_fn=faulty_matcher)
    summary = result["summary"]
    assert summary["planned_scorable_cases"] == 15
    assert summary["treatment"]["decision_accuracy"]["numerator"] == 14
    assert summary["treatment"]["decision_accuracy"]["denominator"] == 15
    assert summary["treatment"]["runtime_exception_count"] == 3
    assert summary["treatment"]["unexpected_exception_count"] == 1
    assert summary["treatment"]["expected_exception_handling"]["numerator"] == 2
    assert summary["treatment"]["expected_exception_handling"]["denominator"] == 2
    assert "same_spot_same_question_reuse" in summary["treatment"]["failed_case_ids"]
    failed = next(c for c in result["cases"] if c["case_id"] == "same_spot_same_question_reuse")
    assert failed["treatment"]["status"] == "error"
    assert failed["treatment"]["error"]["type"] == "RuntimeError"
    assert failed["treatment"]["unexpected_exception"] is True
    assert failed["treatment_pass"] is False


def test_matching_reason_code_only_mismatch_is_independent_failure_and_gate():
    _, titles, aliases = rb._load_processed_sources(REPO_ROOT)
    calls = {"n": 0}

    def wrong_reason(left, right, score, threshold):
        original = rb.match_pair(left, right, score, threshold)
        calls["n"] += 1
        if calls["n"] == 1:
            return original.model_copy(update={"reason_code": "unexpected_reason_code"})
        return original

    result = rb.run_matching(titles, aliases, matcher_fn=wrong_reason)
    summary = result["summary"]
    assert summary["treatment"]["failed_case_ids"] == []
    assert summary["treatment"]["reason_code_failed_case_ids"] == ["same_spot_same_question_reuse"]
    assert summary["treatment"]["decision_accuracy"]["numerator"] == 15
    assert summary["treatment"]["decision_accuracy"]["denominator"] == 15
    assert summary["treatment"]["reason_code_accuracy"]["numerator"] == 14
    assert summary["treatment"]["reason_code_accuracy"]["denominator"] == 15
    assert summary["treatment"]["runtime_exception_count"] == 2
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["scoring_error_count"] == 0

    case = next(c for c in result["cases"] if c["case_id"] == "same_spot_same_question_reuse")
    assert case["treatment_pass"] is True
    assert case["treatment_reason_pass"] is False
    assert case["treatment"]["decision_correct"] is True
    assert case["treatment"]["reason_correct"] is False
    gate = rb.treatment_gate_failures(result)
    assert any("reason_code failed case ids" in item and "same_spot_same_question_reuse" in item for item in gate)
    assert not any("treatment failed case ids" in item for item in gate)


def test_policy_evidence_status_only_mismatch_is_independent_failure_and_gate():
    original = rb.make_decision
    calls = {"n": 0}

    def wrong_evidence(payload, weather, now):
        out = copy.deepcopy(original(payload, weather, now))
        calls["n"] += 1
        if calls["n"] == 1:
            out["evidence_status"]["weather"] = "available"
        return out

    result = rb.run_policy(decision_fn=wrong_evidence)
    summary = result["summary"]
    assert summary["treatment"]["failed_case_ids"] == []
    assert summary["treatment"]["selected_evidence_field_failed_case_ids"] == ["default_full_narration"]
    assert summary["treatment"]["primary_accuracy"]["numerator"] == 22
    assert summary["treatment"]["primary_accuracy"]["denominator"] == 22
    assert summary["treatment"]["selected_evidence_field_accuracy"]["numerator"] == 17
    assert summary["treatment"]["selected_evidence_field_accuracy"]["denominator"] == 18
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["scoring_error_count"] == 0

    case = next(c for c in result["cases"] if c["case_id"] == "default_full_narration")
    assert case["treatment_pass"] is True
    assert case["treatment_evidence_pass"] is False
    assert case["treatment"]["evidence_pass"] is False
    gate = rb.treatment_gate_failures(result)
    assert any(
        "selected evidence_status failed case ids" in item and "default_full_narration" in item
        for item in gate
    )
    assert not any("treatment failed case ids" in item for item in gate)


def test_matching_malformed_output_is_recorded_per_case_without_aborting():
    _, titles, aliases = rb._load_processed_sources(REPO_ROOT)

    class MalformedMatch:
        def model_dump(self, mode="json"):
            return {"decision": "reuse"}

    calls = {"n": 0}

    def malformed_matcher(left, right, score, threshold):
        calls["n"] += 1
        if calls["n"] == 1:
            return MalformedMatch()
        return rb.match_pair(left, right, score, threshold)

    result = rb.run_matching(titles, aliases, matcher_fn=malformed_matcher)
    summary = result["summary"]
    assert summary["case_count"] == 17
    assert len(result["cases"]) == 17
    assert summary["treatment"]["failed_case_ids"] == ["same_spot_same_question_reuse"]
    assert summary["treatment"]["reason_code_failed_case_ids"] == ["same_spot_same_question_reuse"]
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["scoring_error_count"] == 1
    assert summary["treatment"]["decision_accuracy"]["numerator"] == 14
    assert summary["treatment"]["reason_code_accuracy"]["numerator"] == 14

    malformed = next(c for c in result["cases"] if c["case_id"] == "same_spot_same_question_reuse")
    assert malformed["treatment"]["status"] == "ok"
    assert malformed["treatment"]["scoring_error"]["type"] == "ValueError"
    assert malformed["treatment_pass"] is False
    assert rb.treatment_gate_failures(result)


def test_policy_non_list_safety_events_is_rejected_as_scoring_error():
    original = rb.make_decision
    calls = {"n": 0}

    def malformed_safety_events(payload, weather, now):
        out = copy.deepcopy(original(payload, weather, now))
        calls["n"] += 1
        if calls["n"] == 1:  # default_full_narration: [] replaced by {} must not pass via len({}) == 0
            assert out["safety_events"] == []
            out["safety_events"] = {}
        return out

    result = rb.run_policy(decision_fn=malformed_safety_events)
    summary = result["summary"]
    assert summary["case_count"] == 22
    assert summary["treatment"]["failed_case_ids"] == ["default_full_narration"]
    assert summary["treatment"]["selected_evidence_field_failed_case_ids"] == ["default_full_narration"]
    assert summary["treatment"]["scoring_error_count"] == 1
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["primary_accuracy"]["numerator"] == 21
    assert summary["treatment"]["primary_accuracy"]["denominator"] == 22
    assert summary["treatment"]["selected_evidence_field_accuracy"]["numerator"] == 17

    failed = next(c for c in result["cases"] if c["case_id"] == "default_full_narration")
    assert failed["treatment"]["status"] == "ok"
    assert failed["treatment"]["output"]["safety_event_count"] is None
    assert failed["treatment"]["policy_type_errors"] == ["safety_events must be list, got dict"]
    assert failed["treatment"]["scoring_error"]["type"] == "TypeError"
    assert "safety_events must be list, got dict" in failed["treatment"]["scoring_error"]["message"]
    assert failed["treatment_pass"] is False
    assert failed["treatment_primary_pass"] is False
    assert failed["treatment_evidence_pass"] is False
    gate = rb.treatment_gate_failures(result)
    assert any("treatment failed case ids" in item and "default_full_narration" in item for item in gate)
    assert any("selected evidence_status failed case ids" in item for item in gate)
    assert any("scoring_error_count=1" in item for item in gate)


def test_policy_malformed_output_records_scoring_error_per_case_without_aborting():
    original = rb.make_decision
    calls = {"n": 0}

    def malformed_decision(payload, weather, now):
        out = copy.deepcopy(original(payload, weather, now))
        calls["n"] += 1
        if calls["n"] == 1:
            out["rule_ids"] = [{"unexpected": "rule"}]
        return out

    result = rb.run_policy(decision_fn=malformed_decision)
    summary = result["summary"]
    assert summary["case_count"] == 22
    assert len(result["cases"]) == 22
    assert summary["treatment"]["failed_case_ids"] == ["default_full_narration"]
    assert summary["treatment"]["selected_evidence_field_failed_case_ids"] == ["default_full_narration"]
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["scoring_error_count"] == 1
    assert summary["treatment"]["primary_accuracy"]["numerator"] == 21
    assert summary["treatment"]["selected_evidence_field_accuracy"]["numerator"] == 17

    malformed = next(c for c in result["cases"] if c["case_id"] == "default_full_narration")
    assert malformed["treatment"]["status"] == "ok"
    assert malformed["treatment"]["scoring_error"]["type"] == "TypeError"
    assert malformed["treatment_pass"] is False
    assert malformed["treatment_evidence_pass"] is False
    assert rb.treatment_gate_failures(result)


def test_gate_covers_scoring_errors_but_not_diagnostic_fields():
    scoring_failure = {
        "modules": {
            "m": {
                "summary": {
                    "treatment": {
                        "failed_case_ids": [],
                        "unexpected_exception_count": 0,
                        "scoring_error_count": 1,
                    }
                }
            }
        }
    }
    assert any("scoring_error_count=1" in item for item in rb.treatment_gate_failures(scoring_failure))

    diagnostics_only = {
        "modules": {
            "vision_evidence": {
                "summary": {
                    "treatment": {
                        "failed_case_ids": [],
                        "unexpected_exception_count": 0,
                        "scoring_error_count": 0,
                    },
                    "logged_exception_case_ids": [],
                }
            },
            "knowledge_visibility": {
                "summary": {
                    "treatment": {
                        "failed_case_ids": [],
                        "unexpected_exception_count": 0,
                        "scoring_error_count": 0,
                    },
                    "read_epoch": 999,
                }
            },
        }
    }
    assert rb.treatment_gate_failures(diagnostics_only) == []


def test_policy_guardrails_and_predefined_evidence_denominator():
    result = rb.run_policy()
    summary = result["summary"]
    assert summary["case_count"] == 22
    assert summary["planned_scorable_cases"] == 22
    assert summary["planned_selected_evidence_field_case_count"] == 18
    assert len(summary["planned_selected_evidence_field_case_ids"]) == 18
    assert summary["treatment"]["primary_accuracy"]["denominator"] == 22
    assert summary["treatment"]["primary_accuracy"]["rate"] == 1.0
    assert summary["treatment"]["selected_evidence_field_accuracy"] == {
        "numerator": 18, "denominator": 18, "rate": 1.0, "note": None,
    }
    assert "evidence_freshness_accuracy" not in summary["treatment"]
    assert "evidence_freshness_accuracy" not in summary
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert "不能称为完整证据新鲜度" in summary["note"]
    assert "选定" in result["interpretation"]

    by_id = {case["case_id"]: case for case in result["cases"]}
    assert by_id["remaining_exactly_30_short"]["treatment"]["output"]["action"] == "short_narration"
    assert by_id["remaining_31_full"]["treatment"]["output"]["action"] == "full_narration"
    assert by_id["playback_busy_defer"]["treatment"]["output"]["action"] == "defer_narration"
    assert by_id["proactive_disabled_with_busy"]["treatment"]["output"]["action"] == "none"
    assert by_id["proactive_disabled_with_busy"]["treatment"]["output"]["reason_codes"] == ["proactive_disabled"]

    severe = by_id["valid_severe_alert_safety_priority"]["treatment"]["output"]
    assert severe["action"] == "none"
    assert severe["reason_codes"] == ["safety_priority"]
    assert severe["safety_event_count"] == 1
    assert severe["evidence_status"]["alerts"] == "verified"

    expired = by_id["expired_fetched_weather_normal"]["treatment"]["output"]
    assert expired["action"] == "full_narration"
    assert expired["safety_event_count"] == 0
    assert expired["has_weather_adaptation"] is False
    assert expired["evidence_status"]["weather"] == "unknown"

    rain = by_id["valid_precipitation_adaptation"]["treatment"]["output"]
    assert rain["has_weather_adaptation"] is True
    assert "WEATHER_PRECIPITATION_NARRATION_ADAPTATION" in rain["rule_ids"]
    assert by_id["expired_precipitation_no_adaptation"]["treatment"]["output"]["has_weather_adaptation"] is False

    for case in result["cases"]:
        assert case["input_sha256"] == rb._sha256_json(case["input"])
        assert case["treatment_pass"] is True
        assert set(case["treatment"]["output"].keys()) == set(case["baseline"]["output"].keys())


def test_policy_unexpected_exception_does_not_shrink_denominators():
    original = rb.make_decision
    calls = {"n": 0}

    def faulty_decision(payload, weather, now):
        calls["n"] += 1
        if calls["n"] == 11:  # valid_severe_alert_safety_priority (an evidence-field case)
            raise RuntimeError("injected policy fault")
        return original(payload, weather, now)

    result = rb.run_policy(decision_fn=faulty_decision)
    summary = result["summary"]
    treatment = summary["treatment"]
    assert summary["case_count"] == 22
    assert treatment["primary_accuracy"]["numerator"] == 21
    assert treatment["primary_accuracy"]["denominator"] == 22
    assert treatment["primary_accuracy"]["rate"] == pytest.approx(21 / 22, abs=1e-4)
    assert treatment["selected_evidence_field_accuracy"]["numerator"] == 17
    assert treatment["selected_evidence_field_accuracy"]["denominator"] == 18
    assert treatment["selected_evidence_field_case_count"] == 18
    assert treatment["runtime_exception_count"] == 1
    assert treatment["unexpected_exception_count"] == 1
    assert treatment["failed_case_ids"] == ["valid_severe_alert_safety_priority"]

    failed = next(c for c in result["cases"] if c["case_id"] == "valid_severe_alert_safety_priority")
    assert failed["treatment"]["status"] == "error"
    assert failed["treatment"]["unexpected_exception"] is True
    assert failed["treatment"]["evidence_pass"] is False
    assert failed["treatment_pass"] is False
    assert rb.treatment_gate_failures(result) != []


def test_vision_evidence_constraints_schema_parity_and_scope_boundary():
    result = asyncio.run(rb.run_vision())
    summary = result["summary"]
    assert summary["catalog_is_synthetic"] is True
    assert summary["case_count"] == 12
    assert summary["planned_scorable_cases"] == 12
    assert summary["treatment"]["accuracy"]["denominator"] == 12
    assert summary["treatment"]["accuracy"]["rate"] == 1.0
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["failed_case_ids"] == []
    assert "不验证视觉识别精度" in result["interpretation"]
    assert "实际影响" in result["interpretation"]

    by_id = {case["case_id"]: case for case in result["cases"]}
    valid = by_id["confirmed_published_current_binds"]["treatment"]["output"]
    assert valid["scope"]["source_entry_id"] == 101
    assert valid["active_subject"] == "灵山大佛"
    assert valid["resolution_source"] == "selection"
    assert valid["error_code"] is None

    unconfirmed = by_id["unconfirmed_image_candidate_rejected"]["treatment"]["output"]
    assert unconfirmed["scope"] is None
    assert unconfirmed["active_subject"] is None
    assert "vision_scope_unconfirmed" in unconfirmed["warnings"]
    assert unconfirmed["error_code"] is None

    for cid in (
        "wrong_site_confirmation_stale",
        "stale_revision_confirmation_stale",
        "unknown_spot_confirmation_stale",
        "absent_spot_confirmation_stale",
        "non_numeric_entry_id_confirmation_stale",
        "zero_entry_id_confirmation_stale",
        "catalog_exception_confirmation_stale",
    ):
        out = by_id[cid]["treatment"]["output"]
        assert out["error_code"] == "vision_confirmation_stale"
        assert out["scope"] is None
        assert out["active_subject"] is None
    assert by_id["catalog_exception_confirmation_stale"]["treatment"]["logged_exception"] is True

    for case in result["cases"]:
        assert case["scenario_tag"] == "synthetic"
        assert case["input_sha256"] == rb._sha256_json(case["input"])
        assert set(case["treatment"]["output"].keys()) == set(case["baseline"]["output"].keys())


def test_vision_unexpected_exception_stays_in_planned_denominator():
    calls = {"n": 0}
    original = rb.resolve_vision_evidence

    async def faulty_resolver(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 3:  # confirmed_published_current_binds
            raise RuntimeError("injected vision fault")
        return await original(*args, **kwargs)

    result = asyncio.run(rb.run_vision(resolver=faulty_resolver))
    summary = result["summary"]
    assert summary["planned_scorable_cases"] == 12
    assert summary["treatment"]["accuracy"]["numerator"] == 11
    assert summary["treatment"]["accuracy"]["denominator"] == 12
    assert summary["treatment"]["runtime_exception_count"] == 1
    assert summary["treatment"]["unexpected_exception_count"] == 1
    assert summary["treatment"]["failed_case_ids"] == ["confirmed_published_current_binds"]
    assert rb.treatment_gate_failures(result) != []


def test_visibility_isolated_memory_database_filters_stale_and_withdrawn():
    result = asyncio.run(rb.run_visibility())
    summary = result["summary"]
    assert summary["fixture_is_synthetic"] is True
    assert summary["read_epoch"] == 7
    assert summary["case_count"] == 17
    assert summary["planned_scorable_cases"] == 17
    assert summary["treatment"]["accuracy"]["denominator"] == 17
    assert summary["treatment"]["accuracy"]["rate"] == 1.0
    assert summary["treatment"]["unexpected_exception_count"] == 0
    assert summary["treatment"]["failed_case_ids"] == []
    assert "不是缓存失效" in result["interpretation"]
    assert "静态" in result["interpretation"]

    by_id = {case["case_id"]: case for case in result["cases"]}
    assert by_id["chunk_current_published_accept"]["treatment"]["output"] == [["c1-v2", 1, "syn-rev-1-v2"]]
    assert by_id["chunk_old_revision_reject"]["treatment"]["output"] == []
    assert by_id["chunk_withdrawn_entry_reject"]["treatment"]["output"] == []
    assert by_id["chunk_mixed_current_and_stale"]["treatment"]["output"] == [
        ["c1-v2", 1, "syn-rev-1-v2"], ["c4-v2", 4, "syn-rev-4-v2"],
    ]
    assert by_id["pair_stale_revision_reject"]["treatment"]["output"] == []
    assert by_id["chunk_empty_edge"]["edge_empty_input"] is True


def test_visibility_unexpected_exception_stays_in_planned_denominator():
    class FaultyVisibilityService(rb.VisibilityService):
        async def filter_published_chunks(self, references):
            if references and references[0][0] == "c1-v1":
                raise RuntimeError("injected visibility fault")
            return await super().filter_published_chunks(references)

    result = asyncio.run(rb.run_visibility(service_factory=FaultyVisibilityService))
    summary = result["summary"]
    assert summary["planned_scorable_cases"] == 17
    assert summary["treatment"]["accuracy"]["numerator"] == 16
    assert summary["treatment"]["accuracy"]["denominator"] == 17
    assert summary["treatment"]["runtime_exception_count"] == 1
    assert summary["treatment"]["unexpected_exception_count"] == 1
    assert summary["treatment"]["failed_case_ids"] == ["chunk_old_revision_reject"]
    assert rb.treatment_gate_failures(result) != []


def test_ratio_and_no_sample_are_not_zero():
    empty = rb._ratio(0, 0)
    assert empty["denominator"] == 0
    assert empty["rate"] is None
    assert empty["note"]
    zero_of_five = rb._ratio(0, 5)
    assert zero_of_five["rate"] == 0.0


def test_full_run_writes_strict_json_csv_markdown_and_records_provenance(tmp_path):
    result = rb.run_all(REPO_ROOT, run_command="pytest synthetic-command")
    paths = rb.write_outputs(result, tmp_path)
    assert paths["json"].is_file() and paths["markdown"].is_file() and paths["csv"].is_file()

    loaded = json.loads(paths["json"].read_text(encoding="utf-8"))
    runner_path = EXPERIMENT_DIR / "run_benchmark.py"
    assert loaded["meta"]["runner_path"] == "eval/competition_innovation/run_benchmark.py"
    assert loaded["meta"]["runner_sha256"] == hashlib.sha256(runner_path.read_bytes()).hexdigest()
    assert loaded["meta"]["git"]["commit"]
    assert len(loaded["meta"]["git"]["commit"]) == 40
    assert loaded["meta"]["synthetic_data_only"] is True
    assert loaded["meta"]["network_calls"] is False
    assert loaded["meta"]["model_calls"] is False
    assert loaded["meta"]["gate_failures"] == []
    assert "禁止跨模块比较" in loaded["meta"]["module_comparability"]
    assert all(digest != "missing" and len(digest) == 64 for digest in loaded["meta"]["source_file_sha256"].values())
    assert set(loaded["modules"]) == {
        "guide_loop_matching", "guide_context_policy", "vision_evidence", "knowledge_visibility",
    }
    assert rb._claimed_source_conflicts(REPO_ROOT) == []

    expected_planned = {
        "guide_loop_matching": 15,
        "guide_context_policy": 22,
        "vision_evidence": 12,
        "knowledge_visibility": 17,
    }
    total_cases = 0
    for name, module in loaded["modules"].items():
        assert module["summary"]["treatment"]["failed_case_ids"] == []
        assert module["summary"]["treatment"]["unexpected_exception_count"] == 0
        assert module["summary"]["planned_scorable_cases"] == expected_planned[name]
        assert module["summary"]["treatment"]["planned_scorable_cases"] == expected_planned[name]
        assert module["summary"]["case_count"] == len(module["cases"])
        assert module.get("interpretation")
        for case in module["cases"]:
            total_cases += 1
            assert case["scenario_tag"] == "synthetic"
            assert case["input_sha256"] == rb._sha256_json(case["input"])
            assert case["treatment_primary_pass"] == case["treatment_pass"]
            assert case["baseline_primary_pass"] == case["baseline_pass"]
            for arm in ("treatment", "baseline"):
                assert case[arm]["status"] in {"ok", "error"}
                assert isinstance(case[arm]["elapsed_ms"], (int, float))
                assert case[arm]["elapsed_ms"] >= 0
                assert isinstance(case[arm].get("unexpected_exception", False), bool)
                if case[arm]["status"] == "error":
                    assert case[arm]["error"]["type"]
                else:
                    assert isinstance(case[arm]["output"], (dict, list))

    with paths["csv"].open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == total_cases
    for row in rows:
        assert row["scenario_tag"] == "synthetic"
        assert row["treatment_status"] in {"ok", "error"}
        assert row["baseline_status"] in {"ok", "error"}
        assert row["input_sha256"]
        assert "treatment_primary_pass" in row
        assert "baseline_primary_pass" in row
        assert "treatment_pass" not in row
        assert "baseline_pass" not in row
        assert "treatment_reason_pass" in row
        assert "treatment_evidence_pass" in row
        assert "baseline_reason_pass" in row
        assert "baseline_evidence_pass" in row
        assert "treatment_scoring_error" in row
        assert "baseline_scoring_error" in row
        json.loads(row["input"])
        json.loads(row["expected"])

    assert loaded["meta"]["gate_failures"] == []
    assert "不覆盖输出全部字段" in loaded["meta"]["strict_gate_scope"]
    assert "logged_exception" in loaded["meta"]["strict_gate_scope"]
    assert "read_epoch" in loaded["meta"]["strict_gate_scope"]
    assert loaded["meta"]["diagnostic_fields_not_gated"] == {
        "vision_evidence": ["treatment.logged_exception"],
        "knowledge_visibility": ["summary.read_epoch"],
    }
    assert loaded["failures"]["guide_loop_matching"]["treatment_reason_code_failed_case_ids"] == []
    assert loaded["failures"]["guide_context_policy"]["treatment_selected_evidence_field_failed_case_ids"] == []
    assert loaded["failures"]["guide_context_policy"]["scoring_errors"] == []
    assert loaded["modules"]["vision_evidence"]["summary"]["logged_exception_case_ids"] == [
        "catalog_exception_confirmation_stale",
    ]
    assert loaded["modules"]["knowledge_visibility"]["summary"]["diagnostic_only_fields"] == ["read_epoch"]

    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert "人工合成" in markdown
    assert "非保留集" in markdown
    assert "不宣称任何真实用户效果" in markdown
    assert "处理组失败用例：无" in markdown
    assert "处理组原因码独立失败用例：无" in markdown
    assert "处理组选定 evidence_status 字段独立失败用例：无" in markdown
    assert "隔离内存数据库读取 epoch：`7`" in markdown
    assert "禁止跨模块比较" in markdown
    assert "护栏回归" in markdown and "不是语义模型评测" in markdown
    assert "护栏移除/简化对照" in markdown
    assert "不能称为完整证据新鲜度正确率" in markdown
    assert "结构化 scope" in markdown and "不验证视觉识别精度" in markdown
    assert "静态发布快照" in markdown and "不是缓存失效" in markdown
    assert "Runner SHA-256" in markdown
    assert "未跟踪新增资料" in markdown and "本机专用" in markdown
    assert "天气证据新鲜度正确率" not in markdown
    assert "--strict" in markdown
    assert "严格门禁覆盖范围（不等于全字段校验）" in markdown
    assert "不参与门禁的诊断字段" in markdown
    assert "treatment.logged_exception" in markdown and "summary.read_epoch" in markdown
    assert "严格门禁不代表全字段校验" in markdown
    assert "未独立抓取或比对" in markdown
    assert "不校验已加载代码" in markdown
    assert "未单独构造可区分真实下架状态" in markdown
    assert "safety_events 必须为 list" in markdown


def test_strict_cli_returns_nonzero_after_writing_outputs_on_injected_fault(tmp_path, monkeypatch, capsys):
    original_run_all = rb.run_all
    original_decision = rb.make_decision
    calls = {"n": 0}

    def faulty_decision(payload, weather, now):
        calls["n"] += 1
        if calls["n"] == 11:
            raise RuntimeError("injected strict gate fault")
        return original_decision(payload, weather, now)

    def injected_run_all(repo_root=rb.DEFAULT_REPO_ROOT, run_command=""):
        return original_run_all(repo_root, run_command, policy_fn=faulty_decision)

    monkeypatch.setattr(rb, "run_all", injected_run_all)
    code = rb.main([
        "--repo-root", str(REPO_ROOT),
        "--output-dir", str(tmp_path),
        "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    assert (tmp_path / "benchmark.json").is_file()
    assert (tmp_path / "benchmark.md").is_file()
    assert (tmp_path / "cases.csv").is_file()
    saved = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    assert saved["meta"]["gate_failures"]
    policy_summary = saved["modules"]["guide_context_policy"]["summary"]
    assert policy_summary["treatment"]["primary_accuracy"]["numerator"] == 21
    assert policy_summary["treatment"]["primary_accuracy"]["denominator"] == 22
    assert policy_summary["treatment"]["failed_case_ids"] == ["valid_severe_alert_safety_priority"]
    assert saved["failures"]["guide_context_policy"]["unexpected_execution_errors"][0]["case_id"] == "valid_severe_alert_safety_priority"


def test_strict_cli_rejects_evidence_only_mutation_and_retains_outputs(tmp_path, monkeypatch, capsys):
    original_run_all = rb.run_all
    original_decision = rb.make_decision
    calls = {"n": 0}

    def mutated_decision(payload, weather, now):
        out = copy.deepcopy(original_decision(payload, weather, now))
        calls["n"] += 1
        if calls["n"] == 1:  # default_full_narration: primary still matches, evidence_status does not
            out["evidence_status"]["weather"] = "available"
        return out

    def injected_run_all(repo_root=rb.DEFAULT_REPO_ROOT, run_command="", **kwargs):
        return original_run_all(repo_root, run_command, policy_fn=mutated_decision)

    monkeypatch.setattr(rb, "run_all", injected_run_all)
    code = rb.main([
        "--repo-root", str(REPO_ROOT),
        "--output-dir", str(tmp_path),
        "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    assert "selected evidence_status failed case ids=['default_full_narration']" in captured.err
    for name in ("benchmark.json", "benchmark.md", "cases.csv"):
        assert (tmp_path / name).is_file()

    saved = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    policy = saved["modules"]["guide_context_policy"]["summary"]["treatment"]
    assert policy["failed_case_ids"] == []
    assert policy["selected_evidence_field_failed_case_ids"] == ["default_full_narration"]
    assert policy["primary_accuracy"]["numerator"] == 22
    assert policy["selected_evidence_field_accuracy"]["numerator"] == 17
    assert policy["selected_evidence_field_accuracy"]["denominator"] == 18
    assert policy["unexpected_exception_count"] == 0
    assert policy["scoring_error_count"] == 0
    assert any(
        "selected evidence_status failed case ids" in item and "default_full_narration" in item
        for item in saved["meta"]["gate_failures"]
    )
    assert saved["failures"]["guide_context_policy"]["treatment_selected_evidence_field_failed_case_ids"] == [
        "default_full_narration",
    ]
    assert saved["failures"]["guide_context_policy"]["scoring_errors"] == []

    with (tmp_path / "cases.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["case_id"]: row for row in csv.DictReader(handle)}
    row = rows["default_full_narration"]
    assert "treatment_pass" not in row
    assert row["treatment_primary_pass"] == "True"
    assert row["treatment_evidence_pass"] == "False"
    assert row["treatment_scoring_error"] == ""

    markdown = (tmp_path / "benchmark.md").read_text(encoding="utf-8")
    assert "处理组选定 evidence_status 字段独立失败用例：default_full_narration" in markdown
    assert "selected evidence_status failed case ids=['default_full_narration']" in markdown


def test_strict_cli_rejects_reason_code_only_mutation_and_retains_outputs(tmp_path, monkeypatch, capsys):
    original_run_all = rb.run_all
    calls = {"n": 0}

    def mutated_matcher(left, right, score, threshold):
        original = rb.match_pair(left, right, score, threshold)
        calls["n"] += 1
        if calls["n"] == 1:  # same_spot_same_question_reuse: decision matches, reason_code does not
            return original.model_copy(update={"reason_code": "unexpected_reason_code"})
        return original

    def injected_run_all(repo_root=rb.DEFAULT_REPO_ROOT, run_command="", **kwargs):
        return original_run_all(repo_root, run_command, matching_fn=mutated_matcher)

    monkeypatch.setattr(rb, "run_all", injected_run_all)
    code = rb.main([
        "--repo-root", str(REPO_ROOT),
        "--output-dir", str(tmp_path),
        "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    assert "reason_code failed case ids=['same_spot_same_question_reuse']" in captured.err
    for name in ("benchmark.json", "benchmark.md", "cases.csv"):
        assert (tmp_path / name).is_file()

    saved = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    matching = saved["modules"]["guide_loop_matching"]["summary"]["treatment"]
    assert matching["failed_case_ids"] == []
    assert matching["reason_code_failed_case_ids"] == ["same_spot_same_question_reuse"]
    assert matching["decision_accuracy"]["numerator"] == 15
    assert matching["reason_code_accuracy"]["numerator"] == 14
    assert matching["reason_code_accuracy"]["denominator"] == 15
    assert matching["unexpected_exception_count"] == 0
    assert matching["scoring_error_count"] == 0
    assert any(
        "reason_code failed case ids" in item and "same_spot_same_question_reuse" in item
        for item in saved["meta"]["gate_failures"]
    )
    assert saved["failures"]["guide_loop_matching"]["treatment_reason_code_failed_case_ids"] == [
        "same_spot_same_question_reuse",
    ]
    assert saved["failures"]["guide_loop_matching"]["scoring_errors"] == []

    with (tmp_path / "cases.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["case_id"]: row for row in csv.DictReader(handle)}
    row = rows["same_spot_same_question_reuse"]
    assert "treatment_pass" not in row
    assert row["treatment_primary_pass"] == "True"
    assert row["treatment_reason_pass"] == "False"
    assert row["treatment_scoring_error"] == ""

    markdown = (tmp_path / "benchmark.md").read_text(encoding="utf-8")
    assert "处理组原因码独立失败用例：same_spot_same_question_reuse" in markdown
    assert "reason_code failed case ids=['same_spot_same_question_reuse']" in markdown


def test_strict_cli_rejects_non_list_safety_events_dict_without_exception(tmp_path, monkeypatch, capsys):
    original_run_all = rb.run_all
    original_decision = rb.make_decision
    calls = {"n": 0}

    def malformed_safety_events(payload, weather, now):
        out = copy.deepcopy(original_decision(payload, weather, now))
        calls["n"] += 1
        if calls["n"] == 1:  # no exception thrown: normal dict returned with safety_events={}
            out["safety_events"] = {}
        return out

    def injected_run_all(repo_root=rb.DEFAULT_REPO_ROOT, run_command="", **kwargs):
        return original_run_all(repo_root, run_command, policy_fn=malformed_safety_events)

    monkeypatch.setattr(rb, "run_all", injected_run_all)
    code = rb.main([
        "--repo-root", str(REPO_ROOT),
        "--output-dir", str(tmp_path),
        "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert code != 1
    assert "STRICT_GATE_FAILED" in captured.err
    assert "treatment failed case ids=['default_full_narration']" in captured.err
    for name in ("benchmark.json", "benchmark.md", "cases.csv"):
        assert (tmp_path / name).is_file()

    saved = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    policy = saved["modules"]["guide_context_policy"]["summary"]["treatment"]
    assert policy["failed_case_ids"] == ["default_full_narration"]
    assert policy["selected_evidence_field_failed_case_ids"] == ["default_full_narration"]
    assert policy["scoring_error_count"] == 1
    assert policy["unexpected_exception_count"] == 0
    assert policy["primary_accuracy"]["numerator"] == 21
    assert policy["selected_evidence_field_accuracy"]["numerator"] == 17
    assert saved["meta"]["gate_failures"]
    failure = saved["failures"]["guide_context_policy"]
    assert failure["treatment_failed_case_ids"] == ["default_full_narration"]
    assert failure["scoring_errors"][0]["case_id"] == "default_full_narration"
    assert failure["scoring_errors"][0]["arm"] == "treatment"
    assert failure["scoring_errors"][0]["error"]["type"] == "TypeError"
    assert "safety_events must be list, got dict" in failure["scoring_errors"][0]["error"]["message"]

    saved_case = next(
        c for c in saved["modules"]["guide_context_policy"]["cases"]
        if c["case_id"] == "default_full_narration"
    )
    assert saved_case["treatment"]["status"] == "ok"
    assert saved_case["treatment"]["output"]["safety_event_count"] is None
    assert saved_case["treatment"]["policy_type_errors"] == ["safety_events must be list, got dict"]
    assert saved_case["treatment_primary_pass"] is False
    assert saved_case["treatment_pass"] is False

    with (tmp_path / "cases.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["case_id"]: row for row in csv.DictReader(handle)}
    row = rows["default_full_narration"]
    assert "treatment_pass" not in row
    assert row["treatment_primary_pass"] == "False"
    assert row["treatment_evidence_pass"] == "False"
    assert "safety_events must be list, got dict" in row["treatment_scoring_error"]

    markdown = (tmp_path / "benchmark.md").read_text(encoding="utf-8")
    assert "处理组失败用例：default_full_narration" in markdown
    assert "评分阶段错误" in markdown
    assert "safety_events must be list, got dict" in markdown


def test_strict_cli_returns_zero_on_clean_run(tmp_path, capsys):
    code = rb.main([
        "--repo-root", str(REPO_ROOT),
        "--output-dir", str(tmp_path),
        "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 0
    assert "STRICT_GATE_PASSED" in captured.out
    assert (tmp_path / "benchmark.json").is_file()
    saved = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    assert saved["meta"]["gate_failures"] == []


def test_baseline_policy_is_fixed_and_ignores_context():
    now = datetime(2026, 5, 1, 2, 0, tzinfo=timezone.utc)
    payload = {"preferences": {"remaining_minutes": 5, "proactive_enabled": False}, "playback_busy": True}
    output = rb.baseline_make_decision(payload, None, now)
    assert output["decision"] == {"action": "full_narration", "reason_codes": ["standard_context"]}
    assert output["rule_ids"] == ["DEFAULT_NARRATION"]
    assert output["safety_events"] == []
