"""Re-score archived GuideMatch predictions with the current system guards.

Inputs and per-question outputs remain in a caller-owned restricted directory.
This is NOT a new model forward or a visitor-end-to-end experiment.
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
sys.path.insert(0, str(ROOT / "backend"))
from app.services.qa.guidematch_gate import (  # noqa: E402
    answer_scope_conflict, structured_hard_rule, text_date_conflict,
)


def read(path):
    return json.loads(path.read_text())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path, help="Local pilot-v2 archive containing result/questions/annotation_v2_a/b.json")
    parser.add_argument("--output", required=True, type=Path, help="Private per-case JSON output")
    args = parser.parse_args()
    archive = args.archive
    paths = {name: archive / f"{name}.json" for name in ("result", "questions_v2", "annotation_v2_a", "annotation_v2_b")}
    prediction = {row["id"]: row for row in read(paths["result"])["cases"]}
    labels = [{row["id"]: row["label"] for row in read(paths[name])["cases"]}
              for name in ("annotation_v2_a", "annotation_v2_b")]
    rows = []
    for question in read(paths["questions_v2"]):
        case_id = question["id"]
        if case_id not in prediction or any(case_id not in label for label in labels):
            raise ValueError("pilot archive has missing prediction or annotation")
        if labels[0][case_id] != labels[1][case_id]:
            rows.append({"case_id": case_id, "gold": None, "raw": prediction[case_id]["decision"],
                         "system": None, "reason": "label_disagreement"})
            continue
        raw = prediction[case_id]["decision"]
        hard = structured_hard_rule(question.get("left_meta"), question.get("right_meta"))
        if hard:
            final, reason = hard, "metadata_guard"
        elif text_date_conflict(question["query"], question["candidate"]):
            final, reason = "clarify", "date_guard"
        elif answer_scope_conflict(question["query"], question["candidate"]):
            final, reason = "distinct", "answer_scope_guard"
        else:
            final, reason = raw, "archived_model_or_existing_rule"
        rows.append({"case_id": case_id, "gold": labels[0][case_id], "raw": raw,
                     "system": final, "reason": reason,
                     "raw_correct": raw == labels[0][case_id], "system_correct": final == labels[0][case_id]})
    scored = [row for row in rows if row["gold"] is not None]
    negative = [row for row in scored if row["gold"] != "reuse"]
    positive = [row for row in scored if row["gold"] == "reuse"]
    summary = {
        "questions": len(rows), "double_label_agreement": len(scored), "excluded_disagreement": len(rows) - len(scored),
        "raw_correct": sum(row["raw_correct"] for row in scored),
        "system_correct": sum(row["system_correct"] for row in scored),
        "should_not_reuse": len(negative),
        "raw_false_reuse": sum(row["raw"] == "reuse" for row in negative),
        "system_false_reuse": sum(row["system"] == "reuse" for row in negative),
        "intercepted_false_reuse": sum(row["raw"] == "reuse" and row["system"] != "reuse" for row in negative),
        "correct_reuse": sum(row["system"] == "reuse" for row in positive),
        "reusable_but_not_reused": sum(row["system"] != "reuse" for row in positive),
        # A decision label is not evidence that the downstream retriever ran.
        "nonreuse_decisions_on_negative_pairs": sum(row["system"] != "reuse" for row in negative),
        "actual_retrieval_fallbacks_observed": None,
        "reason_counts": dict(Counter(row["reason"] for row in scored)),
    }
    output = {"metadata": {"source_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                           "runner_sha256": sha(Path(__file__)), "python": platform.python_version(),
                           "archive_sha256": {name: sha(path) for name, path in paths.items()},
                           "method": "archived predictions; actual current guard calls; no model forward or generated answer"},
              "summary": summary, "cases": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
