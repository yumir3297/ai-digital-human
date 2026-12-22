from __future__ import annotations

import copy
import csv
import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT_DIR = Path(__file__).resolve().parents[1]
for path in (str(REPO_ROOT / "backend"), str(EXPERIMENT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import record_benchmark as rb  # noqa: E402


def _independent_sibling_cluster_id(requested_cluster_id: str, discriminator: str) -> str:
    digest = hashlib.sha256(f"{requested_cluster_id}\0{discriminator}".encode()).hexdigest()[:16]
    return f"{requested_cluster_id[:76]}~{digest}"


@pytest.fixture(scope="module")
def record_result():
    return rb.run_benchmark(REPO_ROOT, run_command="pytest synthetic-record-command")


@pytest.fixture(scope="module")
def cases_by_id(record_result):
    return {case["case_id"]: case for case in record_result["cases"]}


def test_fixture_is_deterministic_labelled_synthetic_and_covers_required_branches():
    cases_a, hash_a = rb.build_record_cases(repo_root=REPO_ROOT, seed=rb.SEED)
    cases_b, hash_b = rb.build_record_cases(repo_root=REPO_ROOT, seed=rb.SEED)
    _, hash_other = rb.build_record_cases(repo_root=REPO_ROOT, seed=rb.SEED + 1)
    assert hash_a == hash_b
    assert hash_a != hash_other
    assert len(cases_a) == 16
    assert all(case["scenario_tag"] == "synthetic" for case in cases_a)
    assert all(case["steps"] and all(step["payload"]["origin"] == "synthetic" for step in case["steps"]) for case in cases_a)
    assert [c["case_id"] for c in cases_a] == [c["case_id"] for c in cases_b]
    required = {
        "single_observation_write",
        "duplicate_delivery_same_payload",
        "duplicate_event_id_different_payload",
        "cross_poi_conflict",
        "cross_target_conflict",
        "missing_scope_poi_clarify_sibling",
        "missing_target_clarify_sibling",
        "missing_date_time_sensitive_clarify_sibling",
        "date_conflict_sibling",
        "date_sibling_reuse_same_date",
        "non_time_sensitive_missing_date_reuse",
        "same_scope_reuse_retains_category",
        "unknown_category_upgraded_on_reuse",
        "purge_expired_then_write",
        "first_observation_missing_date_clarify",
        "poi_conflict_precedes_date_conflict",
    }
    assert {c["case_id"] for c in cases_a} == required
    assert all(case["baseline_expected"] for case in cases_a)
    assert all(
        step.get("state_after") is not None
        for case in cases_a
        for step in case["expected"]["steps"]
    )
    assert all(
        step.get("state_after") is not None
        for case in cases_a
        for step in case["baseline_expected"]["steps"]
    )
    baseline_differs = {
        case["case_id"] for case in cases_a
        if case["baseline_expected"] != case["expected"]
    }
    assert baseline_differs == {
        "cross_poi_conflict",
        "cross_target_conflict",
        "missing_scope_poi_clarify_sibling",
        "missing_target_clarify_sibling",
        "missing_date_time_sensitive_clarify_sibling",
        "date_conflict_sibling",
        "date_sibling_reuse_same_date",
        "first_observation_missing_date_clarify",
        "poi_conflict_precedes_date_conflict",
    }
    purge_case = next(c for c in cases_a if c["case_id"] == "purge_expired_then_write")
    purge_old_event = purge_case["steps"][0]["payload"]["event_id"]
    purge_new_event = purge_case["steps"][1]["payload"]["event_id"]
    purge_step2_state = purge_case["expected"]["steps"][1]["state_after"]
    assert [o["event_id"] for o in purge_step2_state["observations"]] == [purge_new_event]
    assert purge_old_event not in [o["event_id"] for o in purge_step2_state["observations"]]
    assert purge_step2_state["observation_count"] == 1
    assert purge_step2_state["case_count"] == 1


def test_result_meta_hashes_environment_versions_and_sqlite_preflight(record_result):
    meta = record_result["meta"]
    script_path = EXPERIMENT_DIR / "record_benchmark.py"
    assert meta["script_path"] == "eval/competition_innovation/record_benchmark.py"
    assert meta["script_sha256"] == hashlib.sha256(script_path.read_bytes()).hexdigest()
    _, recomputed_fixture_hash = rb.build_record_cases(repo_root=REPO_ROOT, seed=meta["seed"])
    assert meta["fixture_sha256"] == recomputed_fixture_hash
    assert meta["seed"] == rb.SEED
    assert meta["git"]["commit"] and len(meta["git"]["commit"]) == 40
    deps = meta["dependencies"]
    for key in ("python", "python_executable", "sqlite3", "pydantic", "sqlalchemy", "aiosqlite"):
        assert deps.get(key), key
    assert meta["sqlite_preflight"]["ok"] is True
    assert meta["sqlite_preflight"]["engine"] == "sqlite+aiosqlite:///:memory:"
    assert meta["sqlite_preflight"]["blockers"] == []
    assert meta["synthetic_data_only"] is True
    assert meta["network_calls"] is False
    assert meta["model_calls"] is False
    assert all(len(v) == 64 and v != "missing" for v in meta["source_file_sha256"].values())
    assert all(len(v) == 64 for v in meta["data_source_sha256"].values())
    assert "get_db_session" in meta["session_model"]
    assert "TypeError" in meta["session_model"]
    assert "purge_expired" in meta["session_model"]
    assert "串行" in meta["control_patch_model"]
    assert "全局" in meta["control_patch_model"]
    assert "不保证逐字节复现" in meta["reproducibility_model"]
    assert "input_sha256" in meta["input_model"]
    assert any("不代表真实语义聚类质量或游客收益" in item for item in meta["limitations"])
    assert any("PostgreSQL" in item and "SQLite" in item for item in meta["limitations"])
    assert any("串行" in item for item in meta["limitations"])
    assert any("不保证跨环境逐字节复现" in item for item in meta["limitations"])
    scoring_scope = meta["scoring_scope"]
    assert "replay_id" in scoring_scope["unscored_fields_not_in_gate"]["observation_full_state"]
    assert "replay_ids" in scoring_scope["unscored_fields_not_in_gate"]["list_cases"]
    assert "未评分" in scoring_scope["note"]
    assert any("type(duplicate) is bool" in item for item in scoring_scope["step_fields_scored"])
    signature_scope = meta["behavior_signature_scope"]
    assert "不代表全部输出字段" in signature_scope["note"]
    assert any("duplicate raw value" in item for item in signature_scope["fields_compared"])
    assert any("未评分" in item and "replay_id" in item for item in meta["limitations"])
    assert any("type(duplicate) is bool" in item for item in meta["limitations"])
    assert any("不可比较" in item for item in meta["limitations"])
    assert any("所比较 behavior_signature 相同" in item for item in meta["limitations"])
    assert rb.DEFAULT_OUTPUT_DIR.name == "results_record"
    assert rb.DEFAULT_OUTPUT_DIR != EXPERIMENT_DIR / "results"


def test_production_repository_module_restored_after_baseline_patch(record_result):
    repository_module = sys.modules["app.repositories.guide_loop"]
    assert repository_module.match_pair is rb.matching_module.match_pair
    assert rb._claimed_source_conflicts(REPO_ROOT) == []


def test_all_treatment_cases_match_predefined_expectations_and_same_inputs(record_result, cases_by_id):
    summary = record_result["summary"]
    assert summary["case_count"] == 16
    assert summary["synthetic_case_count"] == 16
    assert summary["paired_same_input_case_count"] == 16
    assert summary["treatment_expected_pass"] == {
        "numerator": 16, "denominator": 16, "rate": 1.0, "note": None,
    }
    assert summary["treatment_failed_case_ids"] == []
    assert summary["treatment_unexpected_error_count"] == 0
    assert summary["treatment_unexpected_step_error_count"] == 0
    assert summary["treatment_stage_error_count"] == 0
    assert summary["baseline_expected_pass"] == {
        "numerator": 16, "denominator": 16, "rate": 1.0, "note": None,
    }
    assert summary["baseline_expected_failed_case_ids"] == []
    assert summary["baseline_unexpected_error_count"] == 0
    assert summary["baseline_unexpected_step_error_count"] == 0
    assert summary["baseline_stage_error_count"] == 0
    assert summary["baseline_design_failure_count"] == 0
    assert summary["baseline_design_failed_case_ids"] == []
    assert len(summary["behavior_different_case_ids"]) == 9
    assert len(summary["behavior_identical_case_ids"]) == 7
    assert summary["behavior_incomparable_case_ids"] == []
    assert summary["behavior_incomparable_details"] == []
    assert summary["behavior_comparison_counts"] == {
        "valid_difference": 9,
        "valid_identical": 7,
        "incomparable": 0,
    }
    assert record_result["meta"]["gate_failures"] == []

    for case in record_result["cases"]:
        assert case["scenario_tag"] == "synthetic"
        assert case["treatment_expected_pass"] is True
        assert case["baseline_expected_pass"] is True
        assert case["behavior_comparison_status"] in {"valid_difference", "valid_identical"}
        assert case["behavior_incomparability_reasons"] == []
        assert case["behavior_identical_to_baseline"] is (
            case["behavior_comparison_status"] == "valid_identical"
        )
        assert case["behavior_differs_from_baseline"] is (
            case["behavior_comparison_status"] == "valid_difference"
        )
        assert case["baseline_expected"]
        assert case["treatment"]["expected_evaluation"]["failures"] == []
        assert case["baseline_guard_removed"]["expected_evaluation"]["failures"] == []
        assert case["treatment_unexpected_errors"] == []
        assert case["baseline_unexpected_errors"] == []
        assert case["baseline_design_failure"] is False
        assert case["input"]["arm_inputs_identical"] is True
        assert case["same_input_for_both_arms"] is True
        assert case["input_sha256"] == rb._sha256_json(case["input"]["steps"])
        payload_events = [step["payload"]["event_id"] for step in case["input"]["steps"]]
        for arm in (case["treatment"], case["baseline_guard_removed"]):
            assert len(arm["steps"]) == len(payload_events)
            assert arm["stage_errors"] == []
            assert arm["state_before_list_cases"] is not None
            assert arm["list_cases"]["status"] == "ok"
            for step in arm["steps"]:
                assert step["elapsed_ms"] >= 0
                assert step["state_after"] is not None
                assert step["state_after"]["observation_count"] >= 1
                if step["status"] == "ok":
                    assert step["output"]["event_id"] in payload_events
                else:
                    assert step["error_stage"] == "record"
        assert case["baseline_guard_removed"]["arm"] == "baseline_guard_removed"
        assert case["treatment"]["arm"] == "treatment"


def test_single_write_duplicate_delivery_and_event_id_conflict_real_sqlite(cases_by_id):
    single = cases_by_id["single_observation_write"]
    t = single["treatment"]
    assert t["steps"][0]["status"] == "ok"
    assert t["steps"][0]["output"]["duplicate"] is False
    assert t["steps"][0]["output"]["match_decision"] == "reuse"
    assert t["steps"][0]["output"]["reason_code"] is None
    assert t["final_state"]["observation_count"] == 1
    assert t["final_state"]["case_count"] == 1
    persisted = t["final_state"]["observations"][0]
    assert persisted["origin"] == "synthetic"
    assert persisted["poi_id"] == "LS-006"
    assert persisted["target_id"] == "LS-006:overview"
    assert persisted["evidence_ids"] == ["ev-syn-001"]
    assert persisted["category"] == "missing_fact"
    assert persisted["queried_date"] is None
    assert t["list_cases"]["status"] == "ok"
    assert t["list_cases"]["output"][0]["observation_count"] == 1

    duplicate = cases_by_id["duplicate_delivery_same_payload"]
    td = duplicate["treatment"]
    assert td["steps"][0]["output"]["duplicate"] is False
    assert td["steps"][1]["output"]["duplicate"] is True
    assert td["steps"][1]["output"]["cluster_id"] == td["steps"][0]["output"]["cluster_id"]
    assert td["steps"][1]["state_after"]["observation_count"] == 1
    assert td["final_state"]["observation_count"] == 1
    assert td["final_state"]["case_count"] == 1

    dup_conflict = cases_by_id["duplicate_event_id_different_payload"]
    tc = dup_conflict["treatment"]
    assert tc["steps"][1]["status"] == "error"
    assert tc["steps"][1]["error"]["type"] == "ValueError"
    assert "event_id was already used for a different observation" in tc["steps"][1]["error"]["message"]
    assert tc["steps"][1]["state_after"]["observation_count"] == 1
    assert tc["final_state"]["observation_count"] == 1
    assert tc["list_cases"]["status"] == "ok"
    assert dup_conflict["behavior_differs_from_baseline"] is False


def test_cross_poi_and_target_conflicts_rollback_and_guard_removed_control_merges(cases_by_id):
    for case_id, needle in (
        ("cross_poi_conflict", "poi_conflict"),
        ("cross_target_conflict", "target_conflict"),
        ("poi_conflict_precedes_date_conflict", "poi_conflict"),
    ):
        case = cases_by_id[case_id]
        treatment = case["treatment"]
        baseline = case["baseline_guard_removed"]
        assert treatment["steps"][0]["status"] == "ok"
        assert treatment["steps"][1]["status"] == "error"
        assert treatment["steps"][1]["error"]["type"] == "ValueError"
        assert needle in treatment["steps"][1]["error"]["message"]
        assert "observation conflicts with cluster scope" in treatment["steps"][1]["error"]["message"]
        assert treatment["steps"][1]["state_after"]["observation_count"] == 1
        assert treatment["final_state"]["observation_count"] == 1
        assert treatment["final_state"]["case_count"] == 1

        assert baseline["arm"] == "baseline_guard_removed"
        assert baseline["steps"][0]["status"] == "ok"
        assert baseline["steps"][1]["status"] == "ok"
        assert baseline["steps"][1]["output"]["duplicate"] is False
        assert baseline["steps"][1]["output"]["cluster_id"] == baseline["steps"][0]["output"]["cluster_id"]
        assert baseline["final_state"]["observation_count"] == 2
        assert baseline["final_state"]["case_count"] == 1
        assert baseline["final_state"]["observations"][0]["event_id"] == treatment["final_state"]["observations"][0]["event_id"]
        assert case["behavior_differs_from_baseline"] is True


def test_missing_scope_target_and_date_clarify_siblings(cases_by_id):
    for case_id, prefix, discriminator_prefix, reason in (
        ("missing_scope_poi_clarify_sibling", "scope", "unknown_scope", "unknown_scope"),
        ("missing_target_clarify_sibling", "miss-target", "missing_target", "missing_target"),
        ("missing_date_time_sensitive_clarify_sibling", "miss-date", "missing_date", "missing_date"),
    ):
        case = cases_by_id[case_id]
        treatment = case["treatment"]
        baseline = case["baseline_guard_removed"]
        requested_cluster = treatment["steps"][0]["output"]["cluster_id"]
        second_event_id = treatment["steps"][1]["output"]["event_id"]
        expected_sibling = _independent_sibling_cluster_id(
            requested_cluster, f"{discriminator_prefix}:{second_event_id}"
        )
        assert treatment["steps"][1]["output"]["cluster_id"] == expected_sibling
        assert treatment["steps"][1]["output"]["requested_cluster_id"] == requested_cluster
        assert treatment["steps"][1]["output"]["match_decision"] == "clarify"
        assert treatment["steps"][1]["output"]["reason_code"] == reason
        assert treatment["final_state"]["observation_count"] == 2
        assert treatment["final_state"]["case_count"] == 2
        listed_sibling = next(
            item for item in treatment["list_cases"]["output"] if item["cluster_id"] == expected_sibling
        )
        assert listed_sibling["clarification_required"] is True
        assert listed_sibling["clarification_reasons"] == [reason]

        assert baseline["steps"][1]["status"] == "ok"
        assert baseline["steps"][1]["output"]["cluster_id"] == requested_cluster
        assert baseline["steps"][1]["output"]["match_decision"] == "reuse"
        assert baseline["final_state"]["case_count"] == 1
        assert case["behavior_differs_from_baseline"] is True

    first = cases_by_id["first_observation_missing_date_clarify"]
    tfirst = first["treatment"]
    requested = tfirst["steps"][0]["output"]["requested_cluster_id"]
    event_id = tfirst["steps"][0]["output"]["event_id"]
    expected_sibling = _independent_sibling_cluster_id(requested, f"missing_date:{event_id}")
    assert tfirst["steps"][0]["output"]["cluster_id"] == expected_sibling
    assert tfirst["steps"][0]["output"]["match_decision"] == "clarify"
    assert tfirst["final_state"]["case_count"] == 1
    assert tfirst["final_state"]["cases"][0]["cluster_id"] == expected_sibling
    assert first["baseline_guard_removed"]["steps"][0]["output"]["cluster_id"] == requested
    assert first["behavior_differs_from_baseline"] is True


def test_date_conflict_sibling_reuse_and_non_time_sensitive_merge(cases_by_id):
    date_case = cases_by_id["date_conflict_sibling"]
    t = date_case["treatment"]
    requested = t["steps"][0]["output"]["cluster_id"]
    expected_date_sibling = _independent_sibling_cluster_id(requested, "date:2026-05-02")
    assert t["steps"][1]["status"] == "ok"
    assert t["steps"][1]["output"]["cluster_id"] == expected_date_sibling
    assert t["steps"][1]["output"]["match_decision"] == "distinct"
    assert t["steps"][1]["output"]["reason_code"] == "date_conflict"
    assert t["final_state"]["observation_count"] == 2
    assert t["final_state"]["case_count"] == 2
    listed_date = next(
        item for item in t["list_cases"]["output"] if item["cluster_id"] == expected_date_sibling
    )
    assert listed_date["clarification_required"] is False
    assert "date_conflict" in listed_date["clarification_reasons"]
    assert date_case["baseline_guard_removed"]["final_state"]["case_count"] == 1
    assert date_case["behavior_differs_from_baseline"] is True

    reuse_case = cases_by_id["date_sibling_reuse_same_date"]
    tr = reuse_case["treatment"]
    expected_sibling = _independent_sibling_cluster_id(
        tr["steps"][0]["output"]["cluster_id"], "date:2026-05-02"
    )
    assert tr["steps"][2]["output"]["cluster_id"] == expected_sibling
    assert tr["steps"][2]["output"]["match_decision"] == "reuse"
    assert tr["steps"][2]["output"]["reason_code"] == "same_scope_high_similarity"
    assert tr["final_state"]["observation_count"] == 3
    assert tr["final_state"]["case_count"] == 2
    listed_reuse = next(
        item for item in tr["list_cases"]["output"] if item["cluster_id"] == expected_sibling
    )
    assert listed_reuse["observation_count"] == 2
    assert listed_reuse["distinct_session_count"] == 2
    assert listed_reuse["clarification_reasons"] == ["same_scope_high_similarity", "date_conflict"]
    assert reuse_case["baseline_guard_removed"]["final_state"]["case_count"] == 1
    assert reuse_case["behavior_differs_from_baseline"] is True

    non_time = cases_by_id["non_time_sensitive_missing_date_reuse"]
    nt = non_time["treatment"]
    assert nt["steps"][1]["output"]["cluster_id"] == nt["steps"][0]["output"]["cluster_id"]
    assert nt["steps"][1]["output"]["match_decision"] == "reuse"
    assert nt["steps"][1]["output"]["reason_code"] == "same_scope_high_similarity"
    assert nt["final_state"]["observation_count"] == 2
    assert nt["final_state"]["case_count"] == 1
    assert non_time["baseline_guard_removed"]["final_state"]["observation_count"] == 2
    assert non_time["behavior_differs_from_baseline"] is False


def test_reuse_category_update_purge_and_schema_origin(cases_by_id):
    reuse_case = cases_by_id["same_scope_reuse_retains_category"]
    assert reuse_case["treatment"]["final_state"]["case_count"] == 1
    assert reuse_case["treatment"]["final_state"]["cases"][0]["category"] == "missing_fact"
    listed = reuse_case["treatment"]["list_cases"]["output"][0]
    assert listed["observation_count"] == 2
    assert listed["distinct_session_count"] == 2
    assert listed["clarification_required"] is False
    assert reuse_case["behavior_differs_from_baseline"] is False

    category_case = cases_by_id["unknown_category_upgraded_on_reuse"]
    assert category_case["treatment"]["final_state"]["observation_count"] == 2
    assert category_case["treatment"]["final_state"]["cases"][0]["category"] == "missing_fact"
    assert category_case["behavior_differs_from_baseline"] is False

    purge_case = cases_by_id["purge_expired_then_write"]
    tp = purge_case["treatment"]
    old_event_id = purge_case["input"]["steps"][0]["payload"]["event_id"]
    new_event_id = purge_case["input"]["steps"][1]["payload"]["event_id"]
    assert tp["steps"][1]["state_after"]["observation_count"] == 1
    assert [obs["event_id"] for obs in tp["steps"][1]["state_after"]["observations"]] == [new_event_id]
    assert tp["state_before_list_cases"]["observation_count"] == 1
    assert [obs["event_id"] for obs in tp["state_before_list_cases"]["observations"]] == [new_event_id]
    assert old_event_id not in [obs["event_id"] for obs in tp["state_before_list_cases"]["observations"]]
    assert [obs["event_id"] for obs in tp["final_state"]["observations"]] == [new_event_id]
    assert old_event_id not in [obs["event_id"] for obs in tp["final_state"]["observations"]]
    assert tp["state_before_list_cases"]["case_count"] == 1
    assert tp["final_state"]["case_count"] == 1
    assert tp["list_cases"]["status"] == "ok"
    assert purge_case["behavior_differs_from_baseline"] is False

    with pytest.raises(Exception) as exc_info:
        rb.ObservationCreate(
            event_id="evt-invalid-origin", session_key="s", cluster_id="c", text="合成",
            result_code="unanswered", replay_id="r", origin="unmarked",
        )
    assert exc_info.type.__name__ == "ValidationError"


def test_writers_outputs_and_strict_cli_exit_codes(record_result, tmp_path, monkeypatch, capsys):
    paths = rb.write_outputs(record_result, tmp_path)
    assert paths["json"].is_file() and paths["markdown"].is_file()
    assert paths["cases_csv"].is_file() and paths["steps_csv"].is_file()
    loaded = json.loads(paths["json"].read_text(encoding="utf-8"))
    json.dumps(loaded, ensure_ascii=False, allow_nan=False)

    with paths["cases_csv"].open(encoding="utf-8", newline="") as fh:
        case_rows = list(csv.DictReader(fh))
    assert len(case_rows) == 16
    for row in case_rows:
        assert row["scenario_tag"] == "synthetic"
        assert json.loads(row["expected"])
        assert json.loads(row["treatment_final_observations"])
        assert json.loads(row["baseline_final_observations"])
    with paths["steps_csv"].open(encoding="utf-8", newline="") as fh:
        step_rows = list(csv.DictReader(fh))
    expected_step_rows = sum(len(case["input"]["steps"]) * 2 for case in record_result["cases"])
    assert len(step_rows) == expected_step_rows
    assert {row["arm"] for row in step_rows} == {"treatment", "baseline_guard_removed"}

    markdown = paths["markdown"].read_text(encoding="utf-8")
    assert "非独立标注" in markdown
    assert "不代表真实语义聚类质量或游客收益" in markdown
    assert "仅移除护栏" in markdown
    assert "独立预定义对照预期" in markdown
    assert "对照意外异常数" in markdown
    assert "有效差异" in markdown and "有效一致" in markdown and "不可比较" in markdown
    assert "仅指所比较签名一致" in markdown
    assert "签名比较范围" in markdown
    assert "未评分字段" in markdown and "replay_id" in markdown
    assert "仅选定字段" in markdown
    assert "串行" in markdown
    assert "SQLite" in markdown
    assert "TypeError" in markdown
    assert loaded["meta"]["script_sha256"] in markdown
    assert loaded["meta"]["fixture_sha256"] in markdown

    # Strict CLI clean result writes outputs and returns 0.
    monkeypatch.setattr(rb, "run_benchmark", lambda repo_root, run_command="", seed=rb.SEED: copy.deepcopy(record_result))
    code_ok = rb.main(["--repo-root", str(REPO_ROOT), "--output-dir", str(tmp_path / "clean"), "--strict"])
    captured = capsys.readouterr()
    assert code_ok == 0
    assert "STRICT_GATE_PASSED" in captured.out
    assert (tmp_path / "clean" / "record_benchmark.json").is_file()

    # Injected treatment failure: outputs still written, strict returns 2.
    failed_result = copy.deepcopy(record_result)
    failed_result["meta"]["gate_failures"] = ["synthetic injected gate failure"]
    monkeypatch.setattr(rb, "run_benchmark", lambda repo_root, run_command="", seed=rb.SEED: copy.deepcopy(failed_result))
    code_fail = rb.main(["--repo-root", str(REPO_ROOT), "--output-dir", str(tmp_path / "failed"), "--strict"])
    captured = capsys.readouterr()
    assert code_fail == 2
    assert "STRICT_GATE_FAILED" in captured.err
    assert (tmp_path / "failed" / "record_benchmark.json").is_file()
    saved_failed = json.loads((tmp_path / "failed" / "record_benchmark.json").read_text(encoding="utf-8"))
    assert saved_failed["meta"]["gate_failures"] == ["synthetic injected gate failure"]


def _patch_single_case_fixture(monkeypatch, case_id: str) -> None:
    original_build = rb.build_record_cases

    def build_subset(*args, **kwargs):
        cases, _ = original_build(*args, **kwargs)
        selected = [copy.deepcopy(case) for case in cases if case["case_id"] == case_id]
        assert len(selected) == 1
        return selected, rb._sha256_json(selected)

    monkeypatch.setattr(rb, "build_record_cases", build_subset)


def test_real_injected_baseline_crash_is_unexpected_error_not_behavior_difference(
    tmp_path, monkeypatch, capsys
):
    _patch_single_case_fixture(monkeypatch, "cross_poi_conflict")
    original_record = rb.GuideLoopRepository.record
    crashed_calls = 0

    async def crashing_record(self, payload):
        nonlocal crashed_calls
        repository_module = sys.modules["app.repositories.guide_loop"]
        if repository_module.match_pair is not rb.matching_module.match_pair:
            crashed_calls += 1
            raise RuntimeError("injected baseline control crash")
        return await original_record(self, payload)

    monkeypatch.setattr(rb.GuideLoopRepository, "record", crashing_record)
    output_dir = tmp_path / "baseline_crash"
    code = rb.main([
        "--repo-root", str(REPO_ROOT), "--output-dir", str(output_dir), "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    assert crashed_calls >= 1
    saved = json.loads((output_dir / "record_benchmark.json").read_text(encoding="utf-8"))
    case = saved["cases"][0]
    assert case["treatment_expected_pass"] is True
    assert case["baseline_expected_pass"] is False
    assert case["baseline_design_failure"] is True
    assert case["behavior_differs_from_baseline"] is False
    assert case["behavior_identical_to_baseline"] is False
    assert case["behavior_comparison_status"] == "incomparable"
    assert "baseline_expected_failed" in case["behavior_incomparability_reasons"]
    assert "baseline_unexpected_errors" in case["behavior_incomparability_reasons"]
    assert case["behavior_diff_paths"] == []
    assert any(
        item["evaluation"] == "unexpected_step_error"
        and item["stage"] == "record"
        and item["error"]["type"] == "RuntimeError"
        for item in case["baseline_unexpected_errors"]
    )
    assert saved["summary"]["baseline_unexpected_error_count"] >= 1
    assert saved["summary"]["baseline_design_failure_count"] >= 1
    assert saved["summary"]["behavior_different_case_ids"] == []
    assert saved["summary"]["behavior_identical_case_ids"] == []
    assert saved["summary"]["behavior_incomparable_case_ids"] == ["cross_poi_conflict"]
    assert saved["summary"]["behavior_comparison_counts"] == {
        "valid_difference": 0, "valid_identical": 0, "incomparable": 1,
    }
    assert saved["failures"]["baseline_design_failures"]
    assert any("baseline unexpected errors" in item for item in saved["meta"]["gate_failures"])
    assert any("baseline design failures" in item for item in saved["meta"]["gate_failures"])
    repository_module = sys.modules["app.repositories.guide_loop"]
    assert repository_module.match_pair is rb.matching_module.match_pair


def test_real_injected_list_cases_crash_is_stage_error_in_both_arms(tmp_path, monkeypatch, capsys):
    _patch_single_case_fixture(monkeypatch, "single_observation_write")

    async def crashing_list_cases(self):
        raise RuntimeError("injected list_cases crash")

    monkeypatch.setattr(rb.GuideLoopRepository, "list_cases", crashing_list_cases)
    output_dir = tmp_path / "list_cases_crash"
    code = rb.main([
        "--repo-root", str(REPO_ROOT), "--output-dir", str(output_dir), "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    saved = json.loads((output_dir / "record_benchmark.json").read_text(encoding="utf-8"))
    case = saved["cases"][0]
    assert case["treatment_expected_pass"] is False
    assert case["baseline_expected_pass"] is False
    assert case["baseline_design_failure"] is True
    for arm_name in ("treatment", "baseline_guard_removed"):
        arm = case[arm_name]
        assert arm["list_cases"]["status"] == "error"
        assert "injected list_cases crash" in arm["list_cases"]["error"]["message"]
        assert arm["state_before_list_cases"] is not None
        assert any(
            item["stage"] == "list_cases"
            and item["error"]["type"] == "RuntimeError"
            and "injected list_cases crash" in item["error"]["message"]
            for item in arm["stage_errors"]
        )
        assert arm["steps"][0]["status"] == "ok"
    assert case["behavior_comparison_status"] == "incomparable"
    assert case["behavior_identical_to_baseline"] is False
    assert saved["summary"]["treatment_stage_error_count"] == 1
    assert saved["summary"]["baseline_stage_error_count"] == 1
    assert saved["summary"]["treatment_unexpected_error_count"] == 1
    assert saved["summary"]["baseline_unexpected_error_count"] == 1
    assert saved["summary"]["behavior_identical_case_ids"] == []
    assert saved["summary"]["behavior_incomparable_case_ids"] == ["single_observation_write"]
    assert any("treatment unexpected errors" in item for item in saved["meta"]["gate_failures"])
    assert any("baseline unexpected errors" in item for item in saved["meta"]["gate_failures"])


def test_real_injected_write_without_cleanup_is_caught_before_list_cases(
    tmp_path, monkeypatch, capsys
):
    _patch_single_case_fixture(monkeypatch, "purge_expired_then_write")
    original_record = rb.GuideLoopRepository.record

    async def record_without_purge(self, payload):
        async def noop_purge():
            return 0

        saved_purge = self.purge_expired
        self.purge_expired = noop_purge
        try:
            return await original_record(self, payload)
        finally:
            self.purge_expired = saved_purge

    monkeypatch.setattr(rb.GuideLoopRepository, "record", record_without_purge)
    output_dir = tmp_path / "no_cleanup"
    code = rb.main([
        "--repo-root", str(REPO_ROOT), "--output-dir", str(output_dir), "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    saved = json.loads((output_dir / "record_benchmark.json").read_text(encoding="utf-8"))
    case = saved["cases"][0]
    treatment = case["treatment"]
    # record() left both old and new rows until list_cases purged later.
    assert treatment["steps"][1]["state_after"]["observation_count"] == 2
    assert treatment["steps"][1]["state_after"]["case_count"] == 2
    assert treatment["state_before_list_cases"]["observation_count"] == 2
    assert treatment["state_before_list_cases"]["case_count"] == 2
    assert treatment["list_cases"]["status"] == "ok"
    assert treatment["final_state"]["observation_count"] == 1
    assert treatment["final_state"]["case_count"] == 1
    failures = treatment["expected_evaluation"]["failures"]
    assert any("step 2.state_after" in item for item in failures)
    assert any("state_before_list_cases" in item for item in failures)
    assert not any(item.startswith("final_state:") for item in failures)
    assert case["treatment_expected_pass"] is False
    assert case["baseline_expected_pass"] is False
    assert case["baseline_design_failure"] is True
    assert case["behavior_comparison_status"] == "incomparable"
    assert case["behavior_identical_to_baseline"] is False
    assert saved["summary"]["behavior_identical_case_ids"] == []
    assert saved["summary"]["behavior_incomparable_case_ids"] == ["purge_expired_then_write"]
    assert any("treatment expected failures" in item for item in saved["meta"]["gate_failures"])
    assert any("baseline design failures" in item for item in saved["meta"]["gate_failures"])


def test_real_injected_control_design_failure_without_exception_fails_gate(
    tmp_path, monkeypatch, capsys
):
    from contextlib import contextmanager

    _patch_single_case_fixture(monkeypatch, "date_conflict_sibling")

    @contextmanager
    def noop_guard_removal():
        yield

    monkeypatch.setattr(rb, "guard_removed_match_pair", noop_guard_removal)
    output_dir = tmp_path / "design_failure"
    code = rb.main([
        "--repo-root", str(REPO_ROOT), "--output-dir", str(output_dir), "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    saved = json.loads((output_dir / "record_benchmark.json").read_text(encoding="utf-8"))
    case = saved["cases"][0]
    assert case["treatment_expected_pass"] is True
    assert case["baseline_expected_pass"] is False
    assert case["baseline_design_failure"] is True
    assert case["baseline_unexpected_errors"] == []
    assert case["behavior_differs_from_baseline"] is False
    assert case["behavior_identical_to_baseline"] is False
    assert case["behavior_comparison_status"] == "incomparable"
    assert "baseline_expected_failed" in case["behavior_incomparability_reasons"]
    assert saved["summary"]["baseline_design_failure_count"] == 1
    assert saved["summary"]["behavior_different_case_ids"] == []
    assert saved["summary"]["behavior_identical_case_ids"] == []
    assert saved["summary"]["behavior_incomparable_case_ids"] == ["date_conflict_sibling"]
    assert any("baseline design failures" in item for item in saved["meta"]["gate_failures"])


@pytest.mark.parametrize("malformation", ["non_dict_element", "duplicate_cluster_id"])
def test_real_injected_malformed_list_cases_fails_strict_gate(
    tmp_path, monkeypatch, capsys, malformation
):
    _patch_single_case_fixture(monkeypatch, "single_observation_write")
    original_list_cases = rb.GuideLoopRepository.list_cases

    async def malformed_list_cases(self):
        items = await original_list_cases(self)
        assert len(items) == 1 and isinstance(items[0], dict)
        if malformation == "non_dict_element":
            return [items[0], "not-a-dict"]
        return [items[0], dict(items[0])]

    monkeypatch.setattr(rb.GuideLoopRepository, "list_cases", malformed_list_cases)
    output_dir = tmp_path / f"malformed_{malformation}"
    code = rb.main([
        "--repo-root", str(REPO_ROOT), "--output-dir", str(output_dir), "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    saved = json.loads((output_dir / "record_benchmark.json").read_text(encoding="utf-8"))
    case = saved["cases"][0]
    assert case["treatment_expected_pass"] is False
    assert case["baseline_expected_pass"] is False
    assert case["baseline_design_failure"] is True
    assert case["behavior_comparison_status"] == "incomparable"
    assert case["behavior_identical_to_baseline"] is False
    assert saved["summary"]["behavior_identical_case_ids"] == []
    assert saved["summary"]["behavior_incomparable_case_ids"] == ["single_observation_write"]
    for arm_name in ("treatment", "baseline_guard_removed"):
        failures = case[arm_name]["expected_evaluation"]["failures"]
        if malformation == "non_dict_element":
            assert any("malformed non-dict elements" in item for item in failures)
        else:
            assert any("duplicate cluster_id" in item for item in failures)
        assert any("list_cases returned count 2 != expected 1" in item for item in failures)
    assert any("treatment expected failures" in item for item in saved["meta"]["gate_failures"])
    assert any("baseline design failures" in item for item in saved["meta"]["gate_failures"])


def test_real_injected_non_bool_duplicate_without_exception_fails_gate_and_preserves_raw_output(
    tmp_path, monkeypatch, capsys
):
    _patch_single_case_fixture(monkeypatch, "duplicate_delivery_same_payload")
    original_record = rb.GuideLoopRepository.record

    async def non_bool_duplicate_record(self, payload):
        observation, duplicate = await original_record(self, payload)
        # Real wrapper: no exception, returns the observation normally, but
        # replaces False with [] and True with a truthy non-empty string.
        if duplicate is True:
            return observation, "truthy-string"
        if duplicate is False:
            return observation, []
        return observation, duplicate

    monkeypatch.setattr(rb.GuideLoopRepository, "record", non_bool_duplicate_record)
    output_dir = tmp_path / "non_bool_duplicate"
    code = rb.main([
        "--repo-root", str(REPO_ROOT), "--output-dir", str(output_dir), "--strict",
    ])
    captured = capsys.readouterr()
    assert code == 2
    assert "STRICT_GATE_FAILED" in captured.err
    for filename in (
        "record_benchmark.json",
        "record_benchmark.md",
        "record_cases.csv",
        "record_steps.csv",
    ):
        assert (output_dir / filename).is_file()
    saved = json.loads((output_dir / "record_benchmark.json").read_text(encoding="utf-8"))
    case = saved["cases"][0]
    assert case["treatment_expected_pass"] is False
    assert case["baseline_expected_pass"] is False
    assert case["baseline_design_failure"] is True
    assert case["behavior_comparison_status"] == "incomparable"
    assert case["behavior_identical_to_baseline"] is False
    assert saved["summary"]["behavior_identical_case_ids"] == []
    assert saved["summary"]["behavior_incomparable_case_ids"] == ["duplicate_delivery_same_payload"]
    for arm_name in ("treatment", "baseline_guard_removed"):
        arm = case[arm_name]
        assert arm["steps"][0]["status"] == "ok"
        assert arm["steps"][1]["status"] == "ok"
        assert arm["steps"][0]["output"]["duplicate"] == []
        assert type(arm["steps"][0]["output"]["duplicate"]) is list
        assert arm["steps"][1]["output"]["duplicate"] == "truthy-string"
        assert type(arm["steps"][1]["output"]["duplicate"]) is str
        failures = arm["expected_evaluation"]["failures"]
        assert any(
            "step 1.duplicate type must be bool, got list: []" in item
            for item in failures
        )
        assert any(
            "step 2.duplicate type must be bool, got str: 'truthy-string'" in item
            for item in failures
        )
    with (output_dir / "record_steps.csv").open(encoding="utf-8", newline="") as fh:
        step_rows = list(csv.DictReader(fh))
    treatment_step_rows = [
        row for row in step_rows
        if row["arm"] == "treatment" and row["case_id"] == "duplicate_delivery_same_payload"
    ]
    assert json.loads(treatment_step_rows[0]["output"])["duplicate"] == []
    assert json.loads(treatment_step_rows[1]["output"])["duplicate"] == "truthy-string"
    assert any("treatment expected failures" in item for item in saved["meta"]["gate_failures"])
    assert any("baseline design failures" in item for item in saved["meta"]["gate_failures"])
