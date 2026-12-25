"""Replay nine frozen v2 interaction cases with matched, offline input controls."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import subprocess
import traceback

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision
from app.schemas.chat import ChatRequest, VisionConfirmation
from app.schemas.selection import SelectionContext
from app.services.itinerary.catalog import K01PublishedAttractionSource, PublishedAttractionCatalog
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.request_profile import extract_interests, resolve_narration_audience
from app.services.qa.vision_evidence import resolve_vision_evidence
from app.services.rag.base import RetrievalScope
from app.tests.async_db import open_test_session
from eval.competition_rc import context, workflow
from eval.scenario_rubric.score_existing import digest, evaluate_assertion, source_check


ROOT = Path(__file__).resolve().parents[2]
RUBRIC = ROOT / "eval/scenario_rubric"
CASE_HASH = "77d3a789383a8ee1ba883a21c696658f1ea70fff5c7a925e9014387adccdf95b"
SCHEMA_HASH = "47c70ccba2dab8988681c1a31d20301f2bbfbfe9c4c9f423461cf091f854d6b3"
WORKFLOW_HASH = "73edaef5327d7d11c8ea5b71de7f6d7cd5ccba12f14290783d893c683831587e"
SAFETY_CONTROLS = {
    "S01": ("normal-31", "remaining_minutes", "full_narration"),
    "S02": ("normal-31", "playback_busy", "full_narration"),
    "S03": ("cancelled-alert-only", "alert.status", "defer_narration"),
}
CASE_IDS = (*SAFETY_CONTROLS, "A01", "A02", "A03", "V01", "V02", "V03")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def safety(case, rows):
    control_id, factor, action = SAFETY_CONTROLS[case["id"]]
    selector = case["fixture"]["selector"]
    require(context.NOW.isoformat() == selector["fixed_time"], "wrong fixture clock")
    full, control = rows[selector["case_id"]], rows[control_id]
    adjusted = deepcopy(full["input"])
    if factor == "remaining_minutes":
        fields, field, before, after = adjusted["request"]["preferences"], factor, 30, 31
    elif factor == "playback_busy":
        fields, field, before, after = adjusted["request"], factor, True, False
    else:
        fields = adjusted["weather"]["alert"]["items"][0]
        field, before, after = "status", "active", "cancelled"
    require(fields[field] == before, f"unexpected {factor} for {case['id']}")
    fields[field] = after
    require(adjusted == control["input"], f"pair differs beyond {factor}")
    control_expected = {"action": action, "mode": "partial", "weather": "unknown",
                        "alerts": "none_verified", "adaptation": False, "safety": 0, "refs": []}
    return {
        "full": full["observed"], "raw": {"full": full, "control": control},
        "controls": {factor: {"observed": control["observed"], "expected": control_expected}},
        "additional_checks": {"full_no_observed_weather": full["observed"]["weather"] == "unknown",
                              "full_upstream_check": full["passed"]},
    }


def personalization(case):
    data = case["fixture"]["supplemental_input"]["chat_request"]
    case_id = case["id"]
    variants = {}
    if case_id == "A01":
        control = deepcopy(data)
        del control["selection"]["audience_type"]
        variants["without_family_type"] = (control, "adult")
    elif case_id == "A02":
        control = deepcopy(data)
        del control["audience"]
        variants["without_turn_audience"] = (control, "child")
    else:
        control = deepcopy(data)
        del control["selection"]["interests"]
        variants["without_stale_tag"] = (control, ["灵山梵宫"])
        require(data["query"].count("不想去") == 1, "unexpected negation fixture")
        variants["without_negation"] = ({**data, "query": data["query"].replace("不想去", "想去", 1)},
                                       ["灵山大佛", "灵山梵宫"])
    field, resolver = (("interests", extract_interests) if case_id == "A03"
                       else ("audience", resolve_narration_audience))
    require(case["fixture"]["selector"]["function"] == resolver.__name__, "wrong profile resolver")
    request = ChatRequest.model_validate(data)
    full = {field: resolver(request)}
    controls = {}
    raw = {"full": request.model_dump(mode="json")}
    for name, (control_input, expected) in variants.items():
        request = ChatRequest.model_validate(control_input)
        value = resolver(request)
        controls[name] = {"observed": sorted(value) if field == "interests" else value,
                          "expected": sorted(expected) if field == "interests" else expected,
                          "same_as_full": value == full[field]}
        raw[name] = request.model_dump(mode="json")
    return {"full": full, "controls": controls, "raw": raw}


def validate_workflow(path, frozen):
    require(digest(path) == WORKFLOW_HASH, "historical workflow archive hash differs")
    data = json.loads(path.read_text())
    source_check(data, "head", frozen["source_commit"])
    require(digest(Path(workflow.__file__)) == data["runner_sha256"], "workflow runner hash differs")
    require(data["status"] == "passed" and not data["failures"] and not data["tracked_status"]
            and data["checks"] and all(row["passed"] for row in data["checks"]),
            "historical workflow was incomplete")
    http = data["http"]
    before, after = (http[key] for key in ("vision_fixed_catalog", "vision_catalog_after"))
    require(before["status"] == after["status"] == 200 and before["response"] == after["response"],
            "visual arms did not share a fixed published catalog")
    catalog = before["response"]
    entries = {item["spot_code"]: item for item in catalog["items"]}
    require(len(entries) == len(catalog["items"]) == 2 and set(entries) == {workflow.SPOT, workflow.OTHER_SPOT},
            "visual fixture must contain the two synthetic subjects")
    published = data["entry_snapshots"]
    for spot, phase in ((workflow.SPOT, "publish_v2"), (workflow.OTHER_SPOT, "publish_control")):
        entry, state = entries[spot], published[phase]
        require(entry["site_id"] == catalog["site_id"] and int(entry["entry_id"]) == state["id"]
                and entry["published_revision_id"] == state["published_revision_id"], "wrong published pointer")
    image = http["vision_analyze"]
    require(image["status"] == 200 and image["input"]["sha256"] == data["inputs"]["image"]["sha256"]
            == digest(ROOT / data["inputs"]["image"]["path"]), "visual fixture identity differs")
    return data, catalog, entries[workflow.SPOT]


def archived_vision_arm(data, name, expected_confirmation):
    http, chat = data["http"][name], data["chat"][name]
    expected_vision = dict(data["http"]["vision_analyze"]["response"])
    if expected_confirmation is not None:
        expected_vision["confirmation"] = expected_confirmation
    require(http["input"] == {"query": workflow.VISION_QUERY, "session_id": f"rc-{name}",
                              "text_only": True, "vision_context": expected_vision},
            "visual arms differ beyond confirmation and independent session IDs")
    require(http["status"] == 200 and http["media_type"] == "text/event-stream", "missing visitor SSE")
    events = http["response"]
    sources = [item for event in events if event["type"] == "sources" for item in event["data"]["docs"]]
    text = "".join(event["data"]["text"] for event in events if event["type"] == "text")
    context_event = next((event["data"] for event in events if event["type"] == "context"), None)
    terminal = events[-1]
    require((sources, text, context_event) == (chat["sources"], chat["text"], chat["context"])
            and terminal["type"] in {"done", "error"} and terminal["data"] == chat[terminal["type"]],
            "SSE and workflow receipt disagree")
    require(sum(event["type"] in {"done", "error"} for event in events) == 1, "invalid terminal SSE count")
    runtime = chat["retrieval_runtime"]
    # An empty receipt on the completed clarification path is the runner's
    # recorded 'no retrieval' convention. Do not infer it for terminal errors.
    return {
        "warning_codes": context_event["warnings"] if context_event else [],
        "source_ids": [item["entry_id"] for item in sources],
        "source_revisions": [item["revision_id"] for item in sources],
        "retrieval_executed": runtime.get("retrieval_executed", False) if runtime is not None else None,
        "error_code": terminal["data"].get("code") if terminal["type"] == "error" else None,
        "answer_text": text, "terminal": terminal["type"], "retrieval_runtime": runtime,
        "selection_id": context_event["selection"]["attraction_id"] if context_event else None,
    }


def archived_vision(case, data, pavilion):
    name = case["fixture"]["selector"]["chat"]
    confirmation = {key: pavilion[key] for key in ("site_id", "spot_code", "published_revision_id")}
    revision = data["entry_snapshots"]["publish_v1"]["published_revision_id"]
    require(revision and revision != confirmation["published_revision_id"], "stale and current revisions coincide")
    full = archived_vision_arm(data, name, None if name == "vision_absent" else {
        **confirmation, "published_revision_id": revision,
    })
    current = archived_vision_arm(data, "vision_current", confirmation)
    keys = ("terminal", "error_code", "retrieval_executed", "source_ids", "source_revisions", "selection_id")
    entry_id = int(pavilion["entry_id"])
    return {
        "full": full,
        "controls": {"current_confirmation": {
            "observed": {key: current[key] for key in keys},
            "expected": {"terminal": "done", "error_code": None, "retrieval_executed": True,
                         "source_ids": [entry_id], "source_revisions": [confirmation["published_revision_id"]],
                         "selection_id": entry_id},
        }},
        "additional_checks": {"terminal_and_receipt": (
            full["terminal"] == "done" and full["retrieval_runtime"] == {} and full["selection_id"] is None
            if name == "vision_absent" else full["terminal"] == "error" and full["retrieval_runtime"] is None
        )},
        "raw": {key: {"http": data["http"][key], "receipt": data["chat"][key]}
                for key in (name, "vision_current")},
    }


async def visual_conflict(case, snapshot, pavilion, hints):
    fixture = case["fixture"]["supplemental_input"]
    entries = {item["title"]: item for item in snapshot["items"]}
    gallery = entries[fixture["text_subject"]]
    require(pavilion == entries[fixture["confirmed_visual_subject"]]
            and gallery["entry_id"] != pavilion["entry_id"], "invalid conflicting subjects")
    site = snapshot["site_id"]
    engine, session = await open_test_session()
    try:
        # Replay the historical published snapshot; publication itself is not
        # part of this resolver probe. K01 reads real SQLite pointers in each arm.
        for item in snapshot["items"]:
            entry_id = int(item["entry_id"])
            fields = {"title": item["title"], "category": "景点信息", "content": item["title"],
                      "source": item["source_label"], "aliases": "|".join(item["aliases"]),
                      "metadata_json": json.dumps({"attraction_id": item["spot_code"]})}
            entry = KnowledgeEntry(id=entry_id, **fields)
            session.add(entry)
            await session.flush()
            revision = item["published_revision_id"]
            session.add(KnowledgeRevision(id=revision, knowledge_entry_id=entry_id, **fields))
            await session.flush()
            entry.published_revision_id = revision
        await session.commit()

        catalog = PublishedAttractionCatalog(K01PublishedAttractionSource(session, site_id=site))
        before = await catalog.list_for_site(site)
        require(before.digest == snapshot["digest"], "SQLite replay differs from historical catalog")
        gallery_id, pavilion_id = int(gallery["entry_id"]), int(pavilion["entry_id"])
        confirmation = VisionConfirmation(**{key: pavilion[key] for key in
                                             ("site_id", "spot_code", "published_revision_id")})
        request_data = {"query": fixture["query"], "session_id": "v2-vision-conflict", "text_only": True}
        request = ChatRequest.model_validate({**request_data, "vision_context": {**hints, "confirmation": confirmation}})
        require(fixture["resolution_source"] == "query", "wrong upstream resolution source")
        initial = ResolvedInteraction(
            selection=SelectionContext(mode="attraction", attraction_id=gallery_id),
            scope=RetrievalScope(source_entry_id=gallery_id), resolution_source=fixture["resolution_source"],
            active_subject=gallery["title"],
        )
        variants = {
            "full": (request, initial),
            "without_vision": (ChatRequest.model_validate(request_data), initial),
            "selection_source": (request, replace(initial, resolution_source="selection")),
        }
        raw = {}
        results = {}
        for name, (arm_request, upstream) in variants.items():
            result = await resolve_vision_evidence(arm_request.vision_context, upstream,
                                                  vision_catalog=catalog, vision_site_id=site)
            resolved = result.resolved
            results[name] = {"resolved_subject": resolved.active_subject,
                             "selection": resolved.selection.model_dump(mode="json"),
                             "scope": asdict(resolved.scope) if resolved.scope else None,
                             "resolution_source": resolved.resolution_source,
                             "confirmed_title": result.confirmed_title, "error_code": result.error_code}
            raw[name] = {"request": arm_request.model_dump(mode="json"),
                         "upstream": asdict(upstream), "result": asdict(result)}
        full = results["full"]
        expected_gallery = {"resolved_subject": gallery["title"], "selection": initial.selection.model_dump(mode="json"),
                            "scope": asdict(initial.scope), "resolution_source": "query",
                            "confirmed_title": None, "error_code": None}
        expected_pavilion = {**expected_gallery, "resolved_subject": pavilion["title"],
                             "selection": SelectionContext(mode="attraction", attraction_id=pavilion_id).model_dump(mode="json"),
                             "scope": asdict(RetrievalScope(source_entry_id=pavilion_id)),
                             "resolution_source": "selection", "confirmed_title": pavilion["title"]}
        return {
            "full": {**full, "image_overrode_explicit_text": full["resolved_subject"] != initial.active_subject},
            "controls": {"without_vision": {"observed": results["without_vision"], "expected": expected_gallery,
                                            "same_as_full": results["without_vision"] == full},
                         "selection_source": {"observed": results["selection_source"], "expected": expected_pavilion}},
            "additional_checks": {"explicit_query_selection_and_scope_unchanged": full == expected_gallery,
                                  "published_catalog_unchanged": await catalog.list_for_site(site) == before},
            "raw": raw,
        }
    finally:
        await session.close()
        await engine.dispose()


async def run(args):
    require((args.output.parent.stat().st_mode & 0o777) == 0o700, "output directory must be 0700")
    case_file, schema_file = RUBRIC / "cases-v2.json", RUBRIC / "v2-scoring-schema.json"
    require(digest(case_file) == CASE_HASH and digest(schema_file) == SCHEMA_HASH, "frozen v2 hashes differ")
    frozen = json.loads(case_file.read_text())
    cases = {case["id"]: case for case in frozen["cases"] if case["id"] in CASE_IDS}
    require(tuple(cases) == CASE_IDS and len(frozen["cases"]) == 21, "frozen case roster differs")
    require(not subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no", "--",
                                         "backend"], cwd=ROOT), "production tree has tracked changes")
    report = {"metadata": {
        "production_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "production_tree": subprocess.check_output(["git", "rev-parse", "HEAD:backend"], cwd=ROOT, text=True).strip(),
        "frozen_source_commit": frozen["source_commit"], "cases_sha256": CASE_HASH, "schema_sha256": SCHEMA_HASH,
        "runner_sha256": digest(Path(__file__)), "protocol_sha256": digest(args.protocol),
        "context_runner_sha256": digest(Path(context.__file__)),
        "python": platform.python_version(), "platform": platform.platform(),
        "dependencies": {name: version(name) for name in ("fastapi", "pydantic", "sqlalchemy", "aiosqlite")},
        "provenance": {"S": "local production route, fixed synthetic clock and weather",
                       "A": "local production request schema and profile rules; synthetic ChatRequest",
                       "V01-V02": "archived RC ASGI + private PostgreSQL workflow; synthetic vision and stub LLM",
                       "V03": "local production visual resolver + real K01 catalog, isolated synthetic SQLite snapshot"},
    }, "cases": []}
    try:
        rows = {row["case_id"]: row for row in await asyncio.wait_for(context.run(), timeout=30)}
    except Exception:
        rows = None
        report["context_error"] = traceback.format_exc()
    try:
        report["metadata"]["workflow_archive_sha256"] = digest(args.workflow)
        data, snapshot, pavilion = validate_workflow(args.workflow, frozen)
        report["metadata"]["historical_workflow_commit"] = data["head"]
        report["metadata"]["historical_workflow_runner_sha256"] = data["runner_sha256"]
        report["metadata"]["historical_catalog_digest"] = snapshot["digest"]
    except Exception:
        data = None
        report["workflow_error"] = traceback.format_exc()
    for case_id, case in cases.items():
        row = {"id": case_id, "category": case["category"], "frozen_passed": False, "controls_passed": False}
        report["cases"].append(row)
        try:
            if case_id.startswith("S"):
                require(rows is not None, "context run unavailable")
                result = safety(case, rows)
            elif case_id.startswith("A"):
                result = personalization(case)
            else:
                require(data is not None, "historical workflow unavailable")
                if case_id == "V03":
                    hints = data["http"]["vision_analyze"]["response"]
                    result = await asyncio.wait_for(visual_conflict(case, snapshot, pavilion, hints), timeout=30)
                else:
                    result = archived_vision(case, data, pavilion)
            row.update(result)
            row["checks"] = [{"assertion": assertion, "passed": passed, "observed": observed}
                             for assertion in case["checks"]
                             for passed, observed in [evaluate_assertion({"full": row["full"]}, assertion)]]
            row["frozen_passed"] = all(check["passed"] for check in row["checks"])
            row["controls_passed"] = (all(arm["observed"] == arm["expected"] for arm in row["controls"].values())
                                      and all(row.get("additional_checks", {}).values()))
        except Exception:
            row["error"] = traceback.format_exc()
    counts = Counter(row["category"] for row in report["cases"] if row["frozen_passed"])
    report["summary"] = {
        "frozen_full": {category: {"passed": counts[category], "denominator": 3}
                        for category in dict.fromkeys(case["category"] for case in cases.values())},
        "frozen_failed_ids": [row["id"] for row in report["cases"] if not row["frozen_passed"]],
        "control_failed_ids": [row["id"] for row in report["cases"] if not row["controls_passed"]],
        "blocked_ids": [row["id"] for row in report["cases"] if "error" in row],
        "observed_ties": [f"{row['id']}:{name}" for row in report["cases"]
                          for name, arm in row.get("controls", {}).items() if arm.get("same_as_full")],
    }
    with os.fdopen(os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump(report, file, ensure_ascii=False, indent=2, default=lambda model: model.model_dump(mode="json"))
        file.write("\n")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return 2 if report["summary"]["frozen_failed_ids"] or report["summary"]["control_failed_ids"] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workflow", required=True, type=Path)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    raise SystemExit(asyncio.run(run(parser.parse_args())))
