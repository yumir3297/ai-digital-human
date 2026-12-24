"""Score frozen scenarios against real, separately executed RC runner outputs.

This adapter never manufactures a baseline answer or runs a provider. Raw runner
outputs stay in the caller-selected restricted directory, not in Git.
"""

from __future__ import annotations

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).with_name("cases-v1.json")
SCHEMA = Path(__file__).with_name("scoring-schema.json")
RETRIEVAL_FIXTURE = ROOT / "eval/competition_rc/retrieval-fixture.json"


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def pointer(value, path):
    for token in path.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        if not isinstance(value, dict) or token not in value:
            raise KeyError(path)
        value = value[token]
    return value


def pointer_absent(value, path):
    """Only a missing leaf property counts; missing ancestors are invalid."""
    tokens = path.split("/")[1:]
    if not tokens or not path.startswith("/"):
        return False
    for token in tokens[:-1]:
        token = token.replace("~1", "/").replace("~0", "~")
        if not isinstance(value, dict) or token not in value:
            return False
        value = value[token]
    leaf = tokens[-1].replace("~1", "/").replace("~0", "~")
    return isinstance(value, dict) and leaf not in value


def check(actual, item):
    op = item["op"]
    expected = item.get("value")
    if op == "eq":
        return type(actual) is type(expected) and actual == expected
    if op == "array":
        return isinstance(actual, list) and len(actual) == len(set(map(str, actual))) and all(isinstance(x, str) for x in actual)
    if op in {"empty", "nonempty"}:
        return isinstance(actual, (str, list)) and bool(actual) == (op == "nonempty")
    if op == "contains":
        return (isinstance(actual, str) and isinstance(expected, str) and expected in actual) or (isinstance(actual, list) and expected in actual)
    if op == "not_contains":
        return isinstance(actual, str) and isinstance(expected, str) and expected not in actual
    if op == "set_eq":
        return isinstance(actual, list) and len(actual) == len(set(actual)) and set(actual) == set(expected)
    if op == "absent":
        return False  # present pointer; absent is handled before pointer resolution
    raise ValueError(f"Unsupported frozen operation: {op}")


def evaluate_assertion(arms, assertion):
    if assertion["op"] == "absent":
        if assertion["arm"] not in arms:
            return False, {"error": "missing arm"}
        absent = pointer_absent(arms[assertion["arm"]], assertion["path"])
        return absent, {"property": "absent" if absent else "present or invalid parent"}
    try:
        value = pointer(arms[assertion["arm"]], assertion["path"])
    except KeyError as exc:
        return False, {"error": str(exc)}
    except (TypeError, ValueError) as exc:
        return False, {"error": str(exc)}
    try:
        return check(value, assertion), value
    except (KeyError, TypeError, ValueError) as exc:
        return False, {"error": str(exc)}


def rag_metrics(ids, relevant):
    if not relevant:
        return {"no_answer_any_evidence": bool(ids), "irrelevant_evidence_count": len(ids)}
    first_five = ids[:5]
    hits = set(first_five) & set(relevant)
    rank = next((i for i, name in enumerate(first_five, 1) if name in relevant), None)
    return {"precision_at_5": len(hits) / 5, "recall_at_5": len(hits) / len(relevant),
            "mrr_at_5": 1 / rank if rank else 0}


def source_check(data, key, sha):
    actual = data.get(key)
    if actual != sha:
        # RC is a documentation/packaging descendant of the tested production
        # commit. This exception is accepted only when both application trees
        # are byte-identical; never silently mix different application code.
        tested = "db06e2b8978c73d990ed2dc1057e1b043cd4051e"
        if actual == tested and all(
            subprocess.check_output(["git", "rev-parse", f"{ref}:{tree}"], cwd=ROOT).strip()
            == subprocess.check_output(["git", "rev-parse", f"{sha}:{tree}"], cwd=ROOT).strip()
            for ref in (tested,) for tree in ("backend", "frontend")
        ):
            return
        raise ValueError(f"{key}: expected application trees of {sha}, got {actual}")


def load_runners(args, source_sha):
    names = ("retrieval", "workflow", "context", "guidematch", "evolution")
    data = {name: json.loads(getattr(args, name).read_text()) for name in names}
    if data["workflow"].get("status") != "passed" or data["workflow"].get("failures"):
        raise ValueError("workflow did not finish successfully")
    if not data["workflow"].get("checks") or not all(x.get("passed") for x in data["workflow"]["checks"]):
        raise ValueError("workflow checks incomplete")
    for name in ("retrieval", "context", "guidematch"):
        source_check(data[name], "source_sha", source_sha)
    source_check(data["evolution"]["metadata"], "source_sha", source_sha)
    source_check(data["workflow"], "head", source_sha)
    if not data["evolution"].get("mechanism_check_passed"):
        raise ValueError("evolution runner failed")
    for name, path, actual in (
        ("retrieval", ROOT / "eval/competition_rc/retrieval.py", data["retrieval"]["runner_sha256"]),
        ("workflow", ROOT / "eval/competition_rc/workflow.py", data["workflow"]["runner_sha256"]),
        ("context", ROOT / "eval/competition_rc/context.py", data["context"]["runner_sha256"]),
        ("guidematch", ROOT / "eval/competition_rc/guidematch_route.py", data["guidematch"]["runner_sha256"]),
        ("evolution", ROOT / "eval/competition_rc/evolution.py", data["evolution"]["metadata"]["runner_sha256"]),
    ):
        if digest(path) != actual:
            raise ValueError(f"runner changed since {name} result")
    if data["retrieval"].get("fixture_sha256") != digest(RETRIEVAL_FIXTURE):
        raise ValueError("retrieval fixture changed since run")
    return data


def normalize(case, data):
    selector = case["input"]["fixture_selector"]
    mode = case["scenario"]
    if mode == "retrieval":
        row = next(x for x in data["retrieval"]["cases"] if x["id"] == selector["case_id"])
        if row["relevant"] != selector["relevant_ids"]:
            raise ValueError("frozen relevant IDs disagree with original fixture")
        arms = {}
        for arm, name in (("baseline", "pure_bm25"), ("full", "production_default")):
            trials = [x for x in row["trials"] if x["arm"] == name]
            ids = [[doc["id"] for doc in x["evidence"]] for x in trials]
            if len(ids) != 4 or any(seq != ids[0] for seq in ids):
                raise ValueError(f"missing or unstable {name} trials")
            arms[arm] = {"evidence_ids": ids[0], "backend": sorted(set(x["backend"] for x in trials))}
        return arms
    if mode == "guidematch":
        row = next(x for x in data["guidematch"]["cases"] if x["input"]["id"] == selector["case_id"])
        if not row["matches_expected"]:
            raise ValueError("upstream route runner rejected this case")
        return {"baseline": {"hit_level": row["arms"]["gate_absent"]["hit_level"]},
                "full": {"hit_level": row["arms"]["gate_unavailable"]["hit_level"]}}
    if mode == "cass":
        row = next(x for x in data["context"]["cases"] if x["case_id"] == selector["case_id"])
        if not row["passed"]:
            raise ValueError("upstream context runner rejected this case")
        return {"full": row["observed"]}
    if mode == "publication":
        workflow = data["workflow"]
        phase = selector["phase"]
        entry_id = workflow["entry_snapshots"]["draft_only"]["id"]
        state = workflow["entry_snapshots"][phase]
        catalog = workflow["http"][phase + "_catalog"]
        if catalog["status"] != 200:
            raise ValueError("catalog HTTP failure")
        chat = workflow["chat"][phase]
        if chat["done"] is None or chat["error"]:
            raise ValueError("visitor response incomplete")
        return {"full": {"subject_published_revision_id": state["published_revision_id"],
                         "subject_catalog_visible": any(x["spot_code"] == selector["subject"] for x in catalog["response"]["items"]),
                         "subject_source_visible": any(x["entry_id"] == entry_id for x in chat["sources"]),
                         "answer_text": chat["text"]}}
    if mode == "vision":
        chat = data["workflow"]["chat"][selector["chat"]]
        if chat["done"] is None and selector["chat"] != "vision_stale":
            raise ValueError("visitor response incomplete")
        if selector["chat"] == "vision_stale" and (chat["done"] is not None or not chat["error"]):
            raise ValueError("stale confirmation must terminate in SSE error")
        return {"full": {"warning_codes": (chat["context"] or {}).get("warnings", []),
                         "source_ids": [x["entry_id"] for x in chat["sources"]],
                         "source_snippets": [x["snippet"] for x in chat["sources"]],
                         "retrieval_executed": (chat["retrieval_runtime"] or {}).get("retrieval_executed", False),
                         "error_code": (chat["error"] or {}).get("code"), "answer_text": chat["text"]}}
    if mode == "guideloop":
        chat = data["workflow"]["chat"][selector["chat"]]
        if chat["done"] is None or chat["error"]:
            raise ValueError("visitor response incomplete")
        return {"full": {"decision": chat["context"]["guide_loop"]["decision"],
                         "hit_level": chat["done"]["hit_level"],
                         "source_ids": [x["evidence_id"] for x in chat["sources"]], "answer_text": chat["text"]}}
    if mode == "dynevo":
        result = data["evolution"]
        if "candidate_kind" in selector:
            row = next(x for x in result["evaluations"] if x["kind"] == selector["candidate_kind"])
            return {"full": {"evaluation_passed": row["passed"],
                             "candidate_measurements": row["candidate_measurements"],
                             "approve_code": row["approve"].get("code"), "publish_code": row["publish"].get("code")}}
        if len(result["evaluations"]) != 2:
            raise ValueError("expected two evaluated proposals")
        return {"full": {"policy_unchanged": result["initial_policy"] == result["final_policy"],
                         "release_count": result["release_count"]}}
    raise ValueError(f"unknown scenario {mode}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("retrieval", "workflow", "context", "guidematch", "evolution"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = json.loads(FIXTURE.read_text())["cases"]
    source_sha = json.loads(FIXTURE.read_text())["source_commit"]
    report = {"metadata": {"source_commit": source_sha, "adapter_sha256": digest(Path(__file__)),
                           "case_set_sha256": digest(FIXTURE), "scoring_schema_sha256": digest(SCHEMA),
                           "retrieval_fixture_sha256": digest(RETRIEVAL_FIXTURE),
                           "runner_outputs_sha256": {name: digest(getattr(args, name)) for name in
                                                     ("retrieval", "workflow", "context", "guidematch", "evolution")},
                           "execution": "historical runner outputs for retrieval and workflow; current reruns for context, guidematch and evolution",
                           "inputs": "all synthetic", "generation": "workflow stub, retrieval none", "python": platform.python_version(),
                           "platform": platform.platform()}, "cases": []}
    data = load_runners(args, source_sha)
    for case in cases:
        result = {"id": case["id"], "scenario": case["scenario"], "comparison_mode": case["comparison_mode"],
                  "expected_label": case["expected_label"], "checks": [], "passed": False}
        try:
            arms = normalize(case, data)
            result["observed"] = arms
            for assertion in case["checks"]:
                passed, value = evaluate_assertion(arms, assertion)
                result["checks"].append({"assertion": assertion, "observed": value, "passed": passed})
            result["passed"] = all(x["passed"] for x in result["checks"])
            if case["scenario"] == "retrieval":
                result["rag_metrics"] = {arm: rag_metrics(value["evidence_ids"], case["input"]["fixture_selector"]["relevant_ids"])
                                         for arm, value in arms.items()}
        except (KeyError, TypeError, ValueError, StopIteration) as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        report["cases"].append(result)
    counts = Counter(row["scenario"] for row in report["cases"] if row["passed"])
    report["summary"] = {"mechanism_checks_passed": sum(x["passed"] for x in report["cases"]),
                         "denominator": 21, "per_scenario": {name: {"passed": counts[name], "denominator": 3}
                                                             for name in sorted({x["scenario"] for x in cases})},
                         "failed_ids": [row["id"] for row in report["cases"] if not row["passed"]]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if not report["summary"]["failed_ids"] else 2


if __name__ == "__main__":
    sys.exit(main())
