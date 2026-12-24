"""Execute v2 supplemental production functions and score frozen task cases.

The existing RC retrieval/workflow outputs are supplied by the caller. New
synthetic inputs execute locally; no supplier, external model, or network call.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import platform
import subprocess
import sys
from types import SimpleNamespace
from importlib.metadata import version


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from score_existing import check, digest, load_runners, normalize as normalize_v1, pointer  # noqa: E402


CASES = Path(__file__).with_name("cases-v2.json")
SCHEMA = Path(__file__).with_name("v2-scoring-schema.json")


class RecordingFactory:
    def __init__(self):
        self.kwargs = None

    def events(self, **kwargs):
        from app.services.qa.stream_events import StreamEvent
        self.kwargs = kwargs

        async def events():
            yield StreamEvent(type="text", data={"text": kwargs["answer"]})
            yield StreamEvent(type="done", data={"completion": "complete"})

        return events()


async def supplemental(case):
    from app.schemas.chat import ChatRequest, VisionContext, VisionConfirmation
    from app.schemas.selection import SelectionContext
    from app.services.qa.request_profile import resolve_narration_audience, extract_interests
    from app.services.qa.guided_selector import ResolvedInteraction
    from app.services.qa.vision_evidence import resolve_vision_evidence
    from app.services.qa.guidematch_gate import structured_hard_rule, text_date_conflict
    from app.services.qa.no_evidence_answer_handler import NoEvidenceAnswerHandler
    from app.services.rag.base import RetrievalScope

    selector = case["fixture"]["selector"]
    fixture_input = case["fixture"].get("supplemental_input", {})
    if case["category"] == "personalization":
        request = ChatRequest.model_validate(fixture_input["chat_request"])
        if selector["function"] == "resolve_narration_audience":
            return {"full": {"audience": resolve_narration_audience(request)}}
        return {"full": {"interests": extract_interests(request)}}
    if case["id"] == "V03":
        source = ResolvedInteraction(
            selection=SelectionContext(mode="attraction", attraction_id=1),
            scope=RetrievalScope(source_entry_id=1), resolution_source="query", active_subject="铜羽试验廊",
        )

        class Catalog:
            async def list_for_site(self, site_id):
                if site_id != "rc-synthetic-site":
                    raise ValueError("unexpected site")
                return SimpleNamespace(entries=[SimpleNamespace(
                    site_id=site_id, spot_code="rc-celadon-pavilion", entry_id="2",
                    published_revision_id="revision-v2", title="青釉试验亭",
                )])

        vision = VisionContext(confirmation=VisionConfirmation(
            site_id="rc-synthetic-site", spot_code="rc-celadon-pavilion", published_revision_id="revision-v2",
        ))
        result = await resolve_vision_evidence(vision, source, vision_catalog=Catalog(), vision_site_id="rc-synthetic-site")
        if result.resolved.selection != source.selection or result.resolved.scope != source.scope:
            raise ValueError("explicit query selection or scope changed")
        return {"full": {"resolved_subject": result.resolved.active_subject,
                         "image_overrode_explicit_text": result.resolved.active_subject != source.active_subject}}
    if case["id"] in ("W02", "W03"):
        fixture = json.loads((ROOT / case["fixture"]["file"]).read_text())
        row = next(item for item in fixture if item["id"] == selector["case_id"])
        if case["id"] == "W02":
            left = {"poi_id": row["poi_id"]}
            right = {"poi_id": row["candidate_poi_id"]}
            return {"full": {"decision": structured_hard_rule(left, right)},
                    "baseline": {"decision": structured_hard_rule({}, {})}}
        return {"full": {"date_conflict": text_date_conflict(row["query"], row["candidate"])},
                "baseline": {"date_conflict": False}}
    if case["category"] == "missing_knowledge":
        fixture = json.loads((ROOT / case["fixture"]["file"]).read_text())
        row = next(item for item in fixture["cases"] if item["id"] == selector["case_id"])
        if row["relevant"] or fixture_input["retrieved_documents"] != []:
            raise ValueError("not an explicitly empty no-answer fixture")
        request = ChatRequest(query=row["query"], session_id="v2-no-answer", text_only=True)
        factory = RecordingFactory()
        handler = NoEvidenceAnswerHandler(fast_path_answer_factory=factory)
        events = [event async for event in handler.events(
            request=request, normalized_query=row["query"], start=0.0,
            resolved=ResolvedInteraction(selection=SelectionContext(), scope=None,
                                         resolution_source="default", active_subject=None),
            response_policy=object(), expected_epoch=None,
        )]
        if [event.type for event in events] != ["text", "done"] or factory.kwargs is None:
            raise ValueError("fallback SSE did not complete")
        if events[0].data["text"] != factory.kwargs["answer"]:
            raise ValueError("visitor SSE answer differs from handler output")
        return {"full": {"hit_level": factory.kwargs["hit_level"],
                         "source_ids": [x["evidence_id"] for x in factory.kwargs["sources"]],
                         "answer_text": factory.kwargs["answer"]}}
    raise ValueError(f"missing supplemental implementation for {case['id']}")


async def evaluate(case, data):
    if case["id"] in {"K01", "K02", "K03", "V01", "V02", "W01", "F01", "F02", "F03"}:
        v1 = {"scenario": {"knowledge_dynamic": "publication", "multimodal_subject_conflict": "vision",
                            "wrong_reuse": "guidematch", "feedback_evolution": "dynevo"}[case["category"]],
              "input": {"fixture_selector": case["fixture"]["selector"]}}
        if case["id"] in {"K01", "K02", "K03"}:
            v1["input"]["fixture_selector"]["subject"] = "rc-celadon-pavilion"
        return normalize_v1(v1, data), "existing RC runner output; verified source/runner hashes"
    if case["category"] == "contextual_safety":
        row = next(x for x in data["context"]["cases"] if x["case_id"] == case["fixture"]["selector"]["case_id"])
        if not row["passed"]:
            raise ValueError("context upstream runner rejected case")
        return {"full": row["observed"]}, "current production route replay, synthetic weather/clock"
    return await supplemental(case), "current production function with new synthetic fixture"


async def run(args):
    frozen = json.loads(CASES.read_text())
    source = frozen["source_commit"]
    current_tree = subprocess.check_output(["git", "rev-parse", "HEAD:backend"], cwd=ROOT, text=True).strip()
    expected_tree = subprocess.check_output(["git", "rev-parse", f"{source}:backend"], cwd=ROOT, text=True).strip()
    data = load_runners(args, source)
    report = {"metadata": {"source_commit": source, "adapter_sha256": digest(Path(__file__)),
                           "case_set_sha256": digest(CASES), "scoring_schema_sha256": digest(SCHEMA),
                           "source_trees": {tree: subprocess.check_output(
                               ["git", "rev-parse", f"{source}:{tree}"], cwd=ROOT, text=True).strip()
                               for tree in ("backend", "frontend")},
                           "runner_outputs_sha256": {name: digest(getattr(args, name)) for name in
                                                     ("retrieval", "workflow", "context", "guidematch", "evolution")},
                           "python": platform.python_version(), "platform": platform.platform(),
                           "dependencies": {name: version(name) for name in ("pydantic", "SQLAlchemy", "fastapi")},
                           "historical_backend_tree": expected_tree, "supplemental_backend_tree": current_tree,
                           "supplemental_branch": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                           "supplemental_modules_modified": current_tree != expected_tree,
                           "execution": "RC workflow and retrieval historical outputs, CASS/FAQ/evolution current reruns, supplemental production functions current rerun",
                           "all_inputs": "synthetic", "no_paid_providers": True}, "cases": []}
    for case in frozen["cases"]:
        result = {"id": case["id"], "category": case["category"], "expected_label": case["expected_label"],
                  "comparison_mode": case["comparison_mode"], "input_provenance": case["input_provenance"],
                  "checks": [], "passed": False}
        try:
            arms, provenance = await evaluate(case, data)
            result["observed"] = arms
            result["execution_provenance"] = provenance
            for assertion in case["checks"]:
                try:
                    value = pointer(arms[assertion["arm"]], assertion["path"])
                    passed = check(value, assertion)
                except (KeyError, TypeError, ValueError) as exc:
                    passed = False
                    value = {"error": str(exc)}
                result["checks"].append({"assertion": assertion, "observed": value, "passed": passed})
            result["passed"] = all(x["passed"] for x in result["checks"])
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        report["cases"].append(result)
    counts = Counter(row["category"] for row in report["cases"] if row["passed"])
    report["summary"] = {"mechanism_checks_passed": sum(x["passed"] for x in report["cases"]),
                         "denominator": 21, "per_category": {name: {"passed": counts[name], "denominator": 3}
                                                            for name in sorted({x["category"] for x in frozen["cases"]})},
                         "failed_ids": [row["id"] for row in report["cases"] if not row["passed"]]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if not report["summary"]["failed_ids"] else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("retrieval", "workflow", "context", "guidematch", "evolution"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
