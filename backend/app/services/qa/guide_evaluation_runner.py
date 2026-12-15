"""Opt-in fixed-request runner; caller owns evidence approval and model setup."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from time import perf_counter

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.chat import ChatRequest
from app.services.qa.guide_evaluation_snapshot import EvidenceSnapshot


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(min_length=1, max_length=100)
    turns: list[ChatRequest] = Field(min_length=1, max_length=10)


def classify_terminal(events: list[dict], failure_type: str | None) -> str:
    """Separate execution paths; labels do not authenticate a provider."""
    if failure_type is not None or any(event.get("type") == "error" for event in events):
        return "error"
    terminals = [event.get("data") for event in events if event.get("type") == "done"]
    if len(terminals) != 1 or not isinstance(terminals[0], dict):
        return "invalid_terminal"
    done = terminals[0]
    if done.get("degraded") is True:
        return "degraded"
    if done.get("degraded") is not False or done.get("completion") != "complete":
        return "incomplete_or_unknown"
    provider = done.get("provider")
    if not isinstance(provider, str) or not provider.strip():
        return "incomplete_or_unknown"
    if provider.strip().lower() in {"local", "stub"}:
        return "local_or_stub"
    return "reported_model_complete"


def evidence_manifest(snapshots: list[EvidenceSnapshot]) -> dict:
    """Fingerprint caller-supplied snapshots, without claiming they were used."""
    if not snapshots:
        raise ValueError("at least one evidence snapshot is required")
    keys = set()
    for item in snapshots:
        key = (item.reference.entry_id, item.reference.revision_id, item.reference.chunk_id)
        if key in keys or hashlib.sha256(item.content.encode("utf-8")).hexdigest() != item.content_sha256:
            raise ValueError("duplicate reference or mismatched content digest")
        if item.captured_at.tzinfo is None or item.captured_at.utcoffset() is None:
            raise ValueError("snapshot capture time must be timezone-aware")
        keys.add(key)
    items = [item.model_dump(mode="json") for item in snapshots]
    encoded = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {"sha256": hashlib.sha256(encoded).hexdigest(), "snapshots": items,
            "usage_verified": False}


def compare_reported_sources(events: list[dict], snapshots: list[EvidenceSnapshot]) -> dict:
    """Compare emitted source metadata, not the actual provider prompt."""
    indexed = {(s.reference.entry_id, s.reference.revision_id, s.reference.chunk_id): s for s in snapshots}
    comparisons = []
    for event in events:
        if event.get("type") != "sources" or not isinstance(event.get("data"), dict):
            continue
        docs = event["data"].get("docs")
        if not isinstance(docs, list):
            comparisons.append({"status": "malformed_sources"})
            continue
        for doc in docs:
            if not isinstance(doc, dict):
                comparisons.append({"status": "malformed_source"})
                continue
            entry, revision, chunk = doc.get("entry_id"), doc.get("revision_id"), doc.get("chunk_id")
            if type(entry) is not int or not isinstance(revision, str) or not revision or not isinstance(chunk, str) or not chunk:
                comparisons.append({"evidence_id": doc.get("evidence_id"), "status": "missing_reference"})
                continue
            snapshot = indexed.get((entry, revision, chunk))
            snippet = doc.get("snippet")
            if snapshot is None:
                status = "reference_not_in_snapshot"
            elif doc.get("source") != snapshot.source:
                status = "source_mismatch"
            elif not isinstance(snippet, str) or not snippet.strip():
                status = "snippet_unavailable"
            elif snippet not in snapshot.content:
                status = "snippet_mismatch"
            else:
                status = "reported_snippet_matches"
            comparisons.append({"evidence_id": doc.get("evidence_id"), "entry_id": entry,
                                "revision_id": revision, "chunk_id": chunk, "status": status})
    return {"comparisons": comparisons, "provider_input_verified": False}


async def run_fixed_cases(pipeline, cases: list[EvaluationCase], *, run_id: str, model_label: str,
                          snapshots: list[EvidenceSnapshot] | None = None, prompt_observer=None) -> dict:
    """Run actual injected pipeline sequentially and preserve raw events.

    This function does not approve evidence, configure models, or call external
    services by itself. Requests are supplied verbatim, including context; a
    repeated session ID alone does not reconstruct conversation context.
    Output can contain questions and evidence text and must be stored securely.
    """
    if not run_id.strip() or not model_label.strip() or not cases:
        raise ValueError("run id, model label and cases are required")
    if len({case.case_id for case in cases}) != len(cases):
        raise ValueError("case ids must be unique")
    if prompt_observer is not None and snapshots is None:
        raise ValueError("prompt observation requires snapshots")
    manifest = evidence_manifest(snapshots) if snapshots is not None else None
    if prompt_observer is not None:
        expected = {(s.reference.entry_id, s.reference.revision_id, s.reference.chunk_id): s for s in snapshots}
        if prompt_observer.snapshots != expected:
            raise ValueError("prompt observer snapshots do not match manifest")
    case_data = [case.model_dump(mode="json") for case in cases]
    digest = hashlib.sha256(json.dumps(case_data, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8")).hexdigest()
    results = []
    started_at = datetime.now(UTC).isoformat()
    for case in cases:
        for index, request in enumerate(case.turns, start=1):
            started = perf_counter()
            events = []
            failure = None
            observation_start = len(prompt_observer.observations) if prompt_observer is not None else 0
            try:
                async for event in pipeline.stream_chat(request):
                    events.append({"type": event.type, "data": event.data})
            except Exception as exc:
                # Do not serialize exception text: provider errors may contain secrets.
                failure = type(exc).__name__
            results.append({"case_id": case.case_id, "turn": index, "request": request.model_dump(mode="json"),
                            "elapsed_ms": round((perf_counter() - started) * 1000, 3),
                            "events": events, "failure_type": failure,
                            "terminal_class": classify_terminal(events, failure),
                            "prompt_observations": list(prompt_observer.observations[observation_start:]) if prompt_observer is not None else None,
                            "source_comparison": compare_reported_sources(events, snapshots) if snapshots is not None else None})
    return {"run_id": run_id, "model_label": model_label, "started_at": started_at,
            "case_sha256": digest, "evidence_manifest": manifest, "results": results}
