"""Check explicit object-to-fact chains with independently annotated inputs."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from eval.competition_rc import semantic_support_acceptance as observation
from eval.competition_rc.semantic_support_acceptance import FixedCandidates, observe


FIXTURE = Path(__file__).with_name("object_chain_fixture.json")


@dataclass(frozen=True, slots=True)
class EvidenceGroup:
    outcome: str
    indexes: tuple[int, ...] = ()


def match_evidence(need, documents):
    requested_object = need["object"]
    conditions = need["conditions"]
    links = [
        (index, link["to"])
        for index, doc in enumerate(documents)
        for link in doc["links"]
        if link["from"] == requested_object and (not link["conditions"] or link["conditions"] == conditions)
    ]
    targets = {target for _, target in links}
    if len(targets) > 1:
        return EvidenceGroup("conflicting_links")
    target = next(iter(targets), requested_object)
    facts = [
        (index, fact["value"])
        for index, doc in enumerate(documents)
        for fact in doc["facts"]
        if fact["object"] == target and fact["attribute"] == need["attribute"] and fact["conditions"] == conditions
    ]
    if not facts:
        return EvidenceGroup("missing_fact")
    if len({value for _, value in facts}) > 1:
        return EvidenceGroup("conflicting_facts")
    # Multiple identical assertions are redundant; keep the first in retrieval order.
    indexes = {facts[0][0]}
    if links:
        indexes.add(links[0][0])
    return EvidenceGroup("supported", tuple(sorted(indexes)))


async def run(fixture_digest):
    data = FIXTURE.read_bytes()
    if sha256(data).hexdigest() != fixture_digest:
        raise ValueError("independent fixture SHA-256 mismatch")
    rows = []
    stub = OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub"))
    for case in json.loads(data)["cases"]:
        question = case["question"]
        candidates = case["documents"]
        assert 0 < len(candidates) <= 5 and case["needs"]
        rag = FixedCandidates([document["text"] for document in candidates])
        expected = [sorted(group) for group in case["expected"]]
        assert len(expected) == len(case["needs"])
        groups = []
        candidate_indexes = []

        async def filter_documents(documents):
            # Bind trusted annotations to the actual retrieved candidate and
            # exact original payload before checking any link or fact.
            bound = []
            for document in documents:
                if document.entry_id is None or not 1 <= document.entry_id <= len(candidates):
                    continue
                index = document.entry_id - 1
                annotation = candidates[index]
                if document.revision_id == f"synthetic-{index}" and document.content == annotation["text"]:
                    bound.append((index, annotation, document))
            annotations = [annotation for _, annotation, _ in bound]
            candidate_indexes.extend(index for index, _, _ in bound)
            groups.extend(match_evidence(need, annotations) for need in case["needs"])
            if any(not group.indexes for group in groups):
                return []
            selected = {index for group in groups for index in group.indexes}
            return [doc for index, (_, _, doc) in enumerate(bound) if index in selected]

        control = await observe(question, rag, stub)
        screened = await observe(question, rag, stub, filter_documents)
        assert len(groups) == len(expected)
        actual = [sorted(candidate_indexes[index] for index in group.indexes) for group in groups]
        rows.append({**case, "answerable": all(expected), "control": control,
                     "matched_groups": actual, "sample_reasons": [group.outcome for group in groups],
                     "exact_groups": actual == expected, "screened": screened})
    positives = [row for row in rows if row["answerable"]]
    negatives = [row for row in rows if not row["answerable"]]
    multi_source = [row for row in positives if any(len(group) > 1 for group in row["expected"])]
    summary = {
        "answerable": len(positives), "unsupported": len(negatives),
        "exact_answerable": sum(row["exact_groups"] for row in positives),
        "exact_unsupported": sum(row["exact_groups"] for row in negatives),
        "exact_necessary_multi_source": sum(row["exact_groups"] for row in multi_source),
        "necessary_multi_source": len(multi_source),
        "answerable_with_all_and_only_required_sources": sum(
            row["screened"]["sse_indexes"] == sorted({idx for group in row["expected"] for idx in group})
            for row in positives),
        "unsupported_control_with_sources": sum(bool(row["control"]["sse_indexes"]) for row in negatives),
        "unsupported_screened_with_sources": sum(bool(row["screened"]["sse_indexes"]) for row in negatives),
        "unsupported_screened_with_stub_calls": sum(row["screened"]["generation_calls"] for row in negatives),
        "unsupported_screened_with_stub_citations": sum(bool(row["screened"]["final_citation_indexes"]) for row in negatives),
        "alignment_failures": sum(not row[arm]["aligned"] for row in rows for arm in ("control", "screened")),
    }
    passed = (summary["exact_answerable"] == summary["answerable"]
              and summary["exact_unsupported"] == summary["unsupported"]
              and summary["answerable_with_all_and_only_required_sources"] == summary["answerable"]
              and not any(summary[key] for key in ("unsupported_screened_with_sources", "unsupported_screened_with_stub_calls",
                                                   "unsupported_screened_with_stub_citations", "alignment_failures")))
    return {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(), "fixture_sha256": fixture_digest,
            "observation_sha256": sha256(Path(observation.__file__).read_bytes()).hexdigest(),
            "platform": platform.platform(), "python": platform.python_version(),
            "summary": summary, "mechanism_passed": passed, "cases": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.resolve().parent.stat().st_mode & 0o077:
        parser.error("use a private output directory")
    with args.output.open("x", encoding="utf-8") as output:
        args.output.chmod(0o600)
        results = asyncio.run(run(args.fixture_sha256))
        json.dump(results, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps({key: results[key] for key in ("summary", "mechanism_passed")}, indent=2))
    return 0 if results["mechanism_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
