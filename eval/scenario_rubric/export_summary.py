"""Create publishable aggregate-only results from restricted local JSON evidence.

Never emit questions, generated answers, paths, model output, or personal data.
Run after scoring; review the printed summary before sharing it externally.
"""

from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]


def sha(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def read(path: Path) -> dict:
    return json.loads(path.read_text())


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "qa", "qa50", "guide", "v1", "v2"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    before, after, qa, qa50, guide, v1, v2 = (read(getattr(args, name)) for name in
                                                ("before", "after", "qa", "qa50", "guide", "v1", "v2"))
    fixture_sha = sha(ROOT / "eval/competition_rc/retrieval-fixture.json")
    if any(x.get("fixture_sha256") != fixture_sha for x in (before, after, qa, qa50)):
        raise ValueError("retrieval fixture identity mismatch")
    for item, file in ((v1, "cases-v1.json"), (v2, "cases-v2.json")):
        if item["metadata"]["case_set_sha256"] != sha(ROOT / "eval/scenario_rubric" / file):
            raise ValueError(f"frozen case set identity mismatch: {file}")
        if item["summary"]["denominator"] != 21 or len(item["cases"]) != 21:
            raise ValueError(f"incomplete scoring result: {file}")
    if guide["summary"]["double_label_agreement"] != 23 or len(guide["cases"]) != 24:
        raise ValueError("guide annotation denominator changed")
    if qa["summary"]["historical"]["count"] != 27 or qa["summary"]["independent"]["count"] != 9:
        raise ValueError("four-stage QA denominator changed")
    if [qa50["summary"][name]["count"] for name in ("historical", "independent", "probes")] != [27, 9, 14]:
        raise ValueError("50-case four-stage QA denominator changed")
    if len(before["cases"]) != 27 or len(after["cases"]) != 27:
        raise ValueError("27-case retrieval evidence incomplete")
    retrieval = []
    for arm, label in (("production_default", "default_vector"),
                       ("pure_bm25", "full_corpus_bm25"),
                       ("production_append_subject", "scoped_combination")):
        a, b = before["summary"][arm], after["summary"][arm]
        retrieval.append({
            "arm": label, "answerable_n": 21, "unanswerable_n": 6,
            "before_p_at_5": round(a["precision@5"], 3), "after_p_at_5": round(b["precision@5"], 3),
            "before_r_at_5": round(a["recall@5"], 3), "after_r_at_5": round(b["recall@5"], 3),
            "before_mrr_at_5": round(a["mrr@5"], 3), "after_mrr_at_5": round(b["mrr@5"], 3),
            "before_no_answer_evidence_cases": round(a["no_answer_any_evidence_rate"] * 6),
            "after_no_answer_evidence_cases": round(b["no_answer_any_evidence_rate"] * 6),
        })
    qa_rows = []
    for source, groups, batch in ((qa, ("historical", "independent"), "frozen_36"),
                                  (qa50, ("historical", "independent", "probes"), "followup_50")):
        for group in groups:
            s = source["summary"][group]
            qa_rows.append({"batch": batch, "group": group, "count": s["count"], "answerable_n": s["answerable"],
                            "unanswerable_n": s["no_answer"], "ambiguous_n": s["ambiguous"],
                            "retrieval_full_gold": s["stage_1_retrieval_full_gold"],
                            "sources_full_gold": s["stage_2_sources_full_gold"],
                            "no_answer_sources_suppressed": s["stage_2_no_answer_sources_suppressed"],
                            "no_answer_final_citations_suppressed": s["stage_3_no_answer_final_citations_suppressed"],
                            "supported_case_citations_gold_only": s["stage_3_supported_case_citations_gold_only"],
                            "ambiguous_clarification": s["stage_4_ambiguous_clarification"],
                            "completed": s["all_cases_done"]})
    guide_summary = {key: guide["summary"][key] for key in (
        "questions", "double_label_agreement", "excluded_disagreement", "raw_correct", "system_correct",
        "should_not_reuse", "raw_false_reuse", "system_false_reuse", "intercepted_false_reuse",
        "correct_reuse", "reusable_but_not_reused", "actual_retrieval_fallbacks_observed",
    )}
    guide_comparison = [
        {"stage": "archived_prediction", "scored_pairs": 23, "correct": guide_summary["raw_correct"],
         "should_not_reuse": 12, "false_reuse": guide_summary["raw_false_reuse"],
         "correct_reuse": None, "correct_retrieval_fallback": None,
         "meaning": "historical local-model/guard archive, not a new forward"},
        {"stage": "current_guard_replay", "scored_pairs": 23, "correct": guide_summary["system_correct"],
         "should_not_reuse": 12, "false_reuse": guide_summary["system_false_reuse"],
         "correct_reuse": guide_summary["correct_reuse"], "correct_retrieval_fallback": None,
         "meaning": "current deterministic guards on archived predictions; downstream retrieval unobserved"},
    ]
    scenes = []
    for revision, result, key in (("v1_mechanisms", v1, "per_scenario"),
                                  ("v2_tasks", v2, "per_category")):
        for category, scores in result["summary"][key].items():
            scenes.append({"rubric": revision, "category": category, "checks_passed": scores["passed"],
                           "cases": scores["denominator"], "failed_ids": ",".join(
                               row["id"] for row in result["cases"]
                               if (row.get("scenario") or row.get("category")) == category and not row["passed"]),
                           "metric": "frozen action assertions, not answer accuracy"})
    result = {"schema_version": 1, "synthetic_inputs": True, "real_model_end_to_end": False,
              "note": "Retrieval P/R/MRR are not answer accuracy. v1/v2 scene passes are different action contracts, not 42 independent successes or a RAG win. Guide decisions replay archived predictions, not model rerun. QA used built-in stub generator.",
              "evidence_sha256": {name: sha(getattr(args, name)) for name in
                                  ("before", "after", "qa", "qa50", "guide", "v1", "v2")},
              "retrieval": retrieval, "qa_four_stages": qa_rows,
              "guide_system_decision_replay": guide_summary,
              "guide_system_decision_comparison": guide_comparison,
              "scenario_contracts": scenes}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    write_csv(args.out / "retrieval-comparison.csv", retrieval)
    write_csv(args.out / "qa-four-stages.csv", qa_rows)
    write_csv(args.out / "guide-system-decision-comparison.csv", guide_comparison)
    write_csv(args.out / "scenario-contracts.csv", scenes)
    print(json.dumps({"qa": qa_rows, "guide": guide_summary, "scene_failures":
                      {row["rubric"] + "/" + row["category"]: row["failed_ids"] for row in scenes if row["failed_ids"]}},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
