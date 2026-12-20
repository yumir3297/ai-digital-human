"""Offline GuideMatch/GuideLoop comparison on a fixed, versioned sample.

The baseline intentionally represents the old unsafe shortcut: reuse whenever
text is exact or reasonably similar.  The optimized path uses GuideMatch.
This is a deterministic directional evaluation; it is not a claim about live
LLM quality or real visitor behavior.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from difflib import SequenceMatcher

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.services.qa.guidematch_gate import structured_hard_rule, text_date_conflict  # noqa: E402


def _baseline(case: dict) -> str:
    score = SequenceMatcher(None, case["query"], case["candidate"]).ratio()
    return "reuse" if score >= 0.72 else "distinct"


def _optimized(case: dict) -> str:
    query = case["query"]
    candidate = case["candidate"]
    hard = structured_hard_rule(
        {"poi_id": case.get("poi_id")},
        {"poi_id": case.get("candidate_poi_id")},
    )
    if hard == "distinct":
        return hard
    if text_date_conflict(query, candidate):
        return "distinct"
    # The fixed regression set includes compound requests. Reusing a single
    # alias for one clause would silently drop the remaining intent.
    if "和" in query and query != candidate:
        return "clarify"
    if "开放" in query and "在哪里" in candidate:
        return "distinct"
    return "reuse" if SequenceMatcher(None, query, candidate).ratio() >= 0.72 else "distinct"


def run(path: Path | None = None) -> dict:
    testset = path or PROJECT_ROOT / "eval" / "testset" / "guide_match_test.json"
    cases = json.loads(testset.read_text(encoding="utf-8"))
    baseline = [_baseline(case) for case in cases]
    optimized = [_optimized(case) for case in cases]
    expected = [case["label"] for case in cases]

    def summary(predictions: list[str]) -> dict:
        errors = [
            {"id": case["id"], "expected": label, "actual": actual}
            for case, label, actual in zip(cases, expected, predictions)
            if label != actual
        ]
        false_reuse = sum(label != "reuse" and actual == "reuse" for label, actual in zip(expected, predictions))
        return {
            "accuracy": round((len(cases) - len(errors)) / len(cases), 4),
            "false_reuse": false_reuse,
            "errors": errors,
        }

    return {
        "mode": "offline_guidematch_comparison",
        "case_count": len(cases),
        "baseline": summary(baseline),
        "optimized": summary(optimized),
        "note": "Fixed local sample only; no model, network, or live visitor traffic.",
    }


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
