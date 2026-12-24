"""Offline diagnostic only: test whether lexical overlap certifies answer support.

Read the already frozen fixtures and a private 50-case production retrieval run.
Never import this module into the application, tune a production threshold from
its output, or interpret overlap as entailment. Only aggregate counts leave the
private evidence directory; individual examples are printed by case ID.
"""

from __future__ import annotations

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FIXTURE = ROOT / "eval/competition_rc/retrieval-fixture.json"


def grams(text: str) -> set[str]:
    result: set[str] = set()
    for token in re.findall(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+", text.lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", token):
            result.update(token[i:i + 2] for i in range(len(token) - 1))
            result.update(token[i:i + 3] for i in range(len(token) - 2))
        else:
            result.add(token)
    return result


def best_coverage(query: str, document: dict) -> float:
    query_grams = grams(query)
    if not query_grams:
        return 0.0
    # Also test sentence-level overlap: a site name in one sentence and a
    # requested predicate in another must not silently become a supporting fact.
    sentences = re.split(r"[。；;！？!?\n]", document["content"])
    return max(
        (len(query_grams & grams(document["title"] + sentence)) / len(query_grams)
         for sentence in sentences),
        default=0.0,
    )


def summarize(run: dict, fixture: dict, holdout: list[dict], probes: list[dict]) -> dict:
    documents = {doc["id"]: doc for doc in fixture["documents"]}
    cases = {case["id"]: case for case in fixture["cases"] + holdout + probes}
    rows = []
    for result in run["cases"]:
        case = cases[result["id"]]
        retrieved = result["retrieval"]
        scores = {doc_id: best_coverage(case["query"], documents[doc_id]) for doc_id in retrieved}
        rows.append({"id": result["id"], "kind": result["kind"],
                     "max_coverage": max(scores.values(), default=0.0),
                     "gold_scores": [scores[doc_id] for doc_id in result["gold"] if doc_id in scores]})
    answerable = [row for row in rows if row["kind"] == "answerable"]
    unsupported = [row for row in rows if row["kind"] == "no-answer"]
    min_answerable = min(row["max_coverage"] for row in answerable)
    max_unsupported = max(row["max_coverage"] for row in unsupported)
    return {
        "protocol": "Exploratory lexical diagnostic, not a support gate or new acceptance rubric",
        "count": len(rows), "answerable": len(answerable), "no_answer": len(unsupported),
        "coverage_separation": {
            "lowest_answerable": min_answerable,
            "highest_no_answer": max_unsupported,
            "no_answer_accepted_if_all_answerable_accepted": sum(
                row["max_coverage"] >= min_answerable for row in unsupported),
            "answerable_rejected_if_all_no_answer_rejected": sum(
                row["max_coverage"] <= max_unsupported for row in answerable),
        },
        "cutoffs": [
            {"coverage": cutoff,
             "answerable_accepted": sum(row["max_coverage"] >= cutoff for row in answerable),
             "no_answer_wrongly_accepted": sum(row["max_coverage"] >= cutoff for row in unsupported),
             "answerable_gold_document_retained": sum(
                 bool(row["gold_scores"]) and all(score >= cutoff for score in row["gold_scores"])
                 for row in answerable)}
            for cutoff in (0.25, 0.50, 0.75)
        ],
        "no_answer_overlap": [{"id": row["id"], "coverage": round(row["max_coverage"], 3)}
                              for row in unsupported],
        "answerable_overlap": [{"id": row["id"], "coverage": round(row["max_coverage"], 3)}
                               for row in answerable],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Private 50-case QA output; never commit it")
    args = parser.parse_args()
    run = json.loads(args.run.read_text())
    fixture = json.loads(FIXTURE.read_text())
    holdout = json.loads((HERE / "subject_scope_holdout.json").read_text())
    probes = json.loads((HERE / "subject_scope_probes.json").read_text())
    if len(run["cases"]) != 50:
        parser.error("Expected the frozen 50-case retrieval run")
    for label, path in (("fixture", FIXTURE), ("holdout", HERE / "subject_scope_holdout.json"),
                        ("probes", HERE / "subject_scope_probes.json")):
        if sha256(path.read_bytes()).hexdigest() != run[f"{label}_sha256"]:
            parser.error(f"{label} does not match the frozen production retrieval run")
    print(json.dumps(summarize(run, fixture, holdout, probes), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
