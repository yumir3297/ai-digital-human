#!/usr/bin/env python3
"""Read-only audit of FAQ candidates against the processed FAQ dataset.

The audit rebuilds FAQ candidates in memory from the current extractor's pure
functions and compares them with ``data/processed/faq_entries.json``. It never
calls the extractor's ``main``/``write_json`` helpers and never writes into the
repository. By default the JSON report is printed to stdout; an optional
``--output`` file is only accepted when it is a new path under the system
temporary directory.

Answer bodies are deliberately omitted from the report. Only lengths, hashes,
change classifications and incompleteness heuristics are emitted, alongside
the requested ID/source/category/alias metadata.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import ModuleType
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXISTING = PROJECT_ROOT / "data" / "processed" / "faq_entries.json"
DEFAULT_RAW_DIR = PROJECT_ROOT / "data" / "raw"
DEFAULT_EXTRACTOR = PROJECT_ROOT / "scripts" / "extract_competition_data.py"

INCOMPLETE_MARKER = "疑似不完整"
ELLIPSIS_SUFFIXES = ("…", "...")
DANGLING_SEPARATOR_RE = re.compile(r"[，,；;、]\s*$")
MISSING_UNIT_RE = re.compile(r"约\d+(?:\.\d+)?\s*$")
SHORT_ANSWER_LIMIT = 20
METADATA_FIELDS = ("category", "aliases", "sources")


def load_entries(path: Path, label: str) -> list[dict[str, Any]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_entries(payload, label)
    return payload


def validate_entries(payload: Any, label: str) -> None:
    if not isinstance(payload, list):
        raise ValueError(f"{label}: top-level JSON value must be a list")
    seen: set[str] = set()
    for index, entry in enumerate(payload):
        if not isinstance(entry, dict):
            raise ValueError(f"{label}: entry {index} must be an object")
        entry_id = entry.get("id")
        if not isinstance(entry_id, str) or not entry_id.strip():
            raise ValueError(f"{label}: entry {index} is missing a non-empty string id")
        if entry_id in seen:
            raise ValueError(f"{label}: duplicate id {entry_id!r}")
        seen.add(entry_id)


def load_extractor_module(path: Path) -> ModuleType:
    script_path = Path(path).resolve()
    if not script_path.is_file():
        raise FileNotFoundError(f"Extractor script not found: {script_path}")
    spec = importlib.util.spec_from_file_location("_faq_audit_extractor", script_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load extractor module from {script_path}")
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def find_raw_file(raw_dir: Path, keyword: str, pattern: str) -> Path:
    directory = Path(raw_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"Raw data directory not found: {directory}")
    matches = sorted(path for path in directory.glob(pattern) if keyword in path.name)
    if not matches:
        raise FileNotFoundError(f"Cannot find {pattern} file containing keyword: {keyword}")
    return matches[0]


def build_candidate_faq_entries(raw_dir: Path, extractor: ModuleType) -> list[dict[str, Any]]:
    """Rebuild candidates in memory using only pure extractor functions."""

    structured_docx = find_raw_file(raw_dir, "结构化数据集", "*.docx")
    guide_docx = find_raw_file(raw_dir, "游览指南", "*.docx")

    spot_records = extractor.extract_spot_records(structured_docx)
    guide_sections = extractor.extract_guide_sections(guide_docx)
    guide_paragraphs = extractor.load_clean_paragraphs(guide_docx)
    guide_mentions = extractor.build_guide_mentions(
        guide_paragraphs,
        [record["景点名称"] for record in spot_records],
    )
    candidates = extractor.deduplicate_faq_entries(
        extractor.build_overview_faq(guide_sections, guide_docx.name)
        + extractor.build_spot_faqs(spot_records, structured_docx.name, guide_mentions)
    )
    validate_entries(candidates, "candidate")
    return candidates


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def detect_incomplete_reasons(entry: dict[str, Any]) -> list[str]:
    """Return deterministic heuristic reasons an entry may be incomplete."""

    reasons: list[str] = []
    answer = entry.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        reasons.append("empty_answer")
    else:
        stripped = answer.rstrip()
        if len(stripped) < SHORT_ANSWER_LIMIT:
            reasons.append("short_answer")
        if stripped.endswith(ELLIPSIS_SUFFIXES):
            reasons.append("trailing_ellipsis")
        if INCOMPLETE_MARKER in answer:
            reasons.append("incomplete_marker")
        if DANGLING_SEPARATOR_RE.search(stripped):
            reasons.append("dangling_separator")
        if MISSING_UNIT_RE.search(stripped):
            reasons.append("missing_unit")

    if not entry.get("aliases"):
        reasons.append("missing_aliases")
    if not entry.get("sources"):
        reasons.append("missing_sources")
    if not str(entry.get("category", "")).strip():
        reasons.append("missing_category")
    return reasons


def answer_change_report(
    existing: dict[str, Any] | None,
    candidate: dict[str, Any] | None,
) -> dict[str, Any]:
    old_answer = existing.get("answer") if existing is not None else None
    new_answer = candidate.get("answer") if candidate is not None else None
    old_text = old_answer if isinstance(old_answer, str) else ""
    new_text = new_answer if isinstance(new_answer, str) else ""

    if existing is None:
        return {
            "changed": True,
            "classification": "entry_added",
            "existing_length": 0,
            "candidate_length": len(new_text),
            "length_delta": len(new_text),
            "existing_sha256": None,
            "candidate_sha256": sha256_text(new_text),
            "existing_ends_with_ellipsis": False,
            "existing_ellipsis_prefix_matches_candidate": False,
            "incomplete_marker_added": False,
            "incomplete_marker_removed": False,
        }
    if candidate is None:
        return {
            "changed": True,
            "classification": "entry_removed",
            "existing_length": len(old_text),
            "candidate_length": 0,
            "length_delta": -len(old_text),
            "existing_sha256": sha256_text(old_text),
            "candidate_sha256": None,
            "existing_ends_with_ellipsis": old_text.rstrip().endswith(ELLIPSIS_SUFFIXES),
            "existing_ellipsis_prefix_matches_candidate": False,
            "incomplete_marker_added": False,
            "incomplete_marker_removed": False,
        }

    old_stripped = old_text.rstrip()
    old_ends_with_ellipsis = old_stripped.endswith(ELLIPSIS_SUFFIXES)
    old_core = old_stripped
    if old_ends_with_ellipsis:
        for suffix in ELLIPSIS_SUFFIXES:
            if old_core.endswith(suffix):
                old_core = old_core[: -len(suffix)].rstrip()
                break
    ellipsis_prefix_matches = bool(old_ends_with_ellipsis and old_core and new_text.startswith(old_core))
    marker_added = INCOMPLETE_MARKER in new_text and INCOMPLETE_MARKER not in old_text
    marker_removed = INCOMPLETE_MARKER in old_text and INCOMPLETE_MARKER not in new_text

    changed = old_text != new_text
    if not changed:
        classification = "unchanged"
    elif marker_added:
        classification = "incomplete_marker_added"
    elif marker_removed:
        classification = "incomplete_marker_removed"
    elif old_ends_with_ellipsis and len(new_text) > len(old_text):
        classification = "truncated_answer_expanded"
    else:
        classification = "content_changed"

    return {
        "changed": changed,
        "classification": classification,
        "existing_length": len(old_text),
        "candidate_length": len(new_text),
        "length_delta": len(new_text) - len(old_text),
        "existing_sha256": sha256_text(old_text),
        "candidate_sha256": sha256_text(new_text),
        "existing_ends_with_ellipsis": old_ends_with_ellipsis,
        "existing_ellipsis_prefix_matches_candidate": ellipsis_prefix_matches,
        "incomplete_marker_added": marker_added,
        "incomplete_marker_removed": marker_removed,
    }


def metadata_changes(
    existing: dict[str, Any],
    candidate: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    for field in METADATA_FIELDS:
        if existing.get(field) != candidate.get(field):
            changes[field] = {
                "existing": existing.get(field),
                "candidate": candidate.get(field),
            }
    return changes


def build_audit_report(
    existing_entries: Iterable[dict[str, Any]],
    candidate_entries: Iterable[dict[str, Any]],
    *,
    existing_path: Path | str | None = None,
    raw_dir: Path | str | None = None,
    extractor_path: Path | str | None = None,
) -> dict[str, Any]:
    existing_list = list(existing_entries)
    candidate_list = list(candidate_entries)
    validate_entries(existing_list, "existing")
    validate_entries(candidate_list, "candidate")

    existing_by_id = {entry["id"]: entry for entry in existing_list}
    candidate_by_id = {entry["id"]: entry for entry in candidate_list}

    ordered_ids: list[str] = []
    seen: set[str] = set()
    for entry in candidate_list:
        entry_id = entry["id"]
        if entry_id not in seen:
            seen.add(entry_id)
            ordered_ids.append(entry_id)
    for entry in existing_list:
        entry_id = entry["id"]
        if entry_id not in seen:
            seen.add(entry_id)
            ordered_ids.append(entry_id)

    items: list[dict[str, Any]] = []
    changed_field_counter: Counter[str] = Counter()
    classification_counter: Counter[str] = Counter()
    changed_category_counter: Counter[str] = Counter()

    for entry_id in ordered_ids:
        old = existing_by_id.get(entry_id)
        new = candidate_by_id.get(entry_id)
        if old is None:
            status = "added"
        elif new is None:
            status = "removed"
        elif old == new:
            status = "unchanged"
        else:
            status = "changed"
        base = new if new is not None else old
        assert base is not None

        if old is not None and new is not None:
            changed_fields = [
                field
                for field in ("answer", "category", "aliases", "sources")
                if old.get(field) != new.get(field)
            ]
        else:
            changed_fields = []

        if status == "changed":
            changed_field_counter.update(changed_fields)
            changed_category_counter[str(base.get("category", ""))] += 1

        answer_change = answer_change_report(old, new)
        classification_counter[answer_change["classification"]] += 1

        item: dict[str, Any] = {
            "id": entry_id,
            "status": status,
            "category": base.get("category", ""),
            "aliases": base.get("aliases", []),
            "sources": base.get("sources", []),
            "changed_fields": changed_fields,
            "answer_change": answer_change,
            "existing_suspected_incomplete": detect_incomplete_reasons(old) if old is not None else [],
            "candidate_suspected_incomplete": detect_incomplete_reasons(new) if new is not None else [],
        }
        if old is not None and new is not None:
            changes = metadata_changes(old, new)
            if changes:
                item["metadata_changes"] = changes
        items.append(item)

    status_counter = Counter(item["status"] for item in items)
    existing_suspect_ids = [
        item["id"] for item in items if item["existing_suspected_incomplete"]
    ]
    candidate_suspect_ids = [
        item["id"] for item in items if item["candidate_suspected_incomplete"]
    ]

    summary = {
        "existing_count": len(existing_list),
        "candidate_count": len(candidate_list),
        "status_counts": {
            key: status_counter.get(key, 0)
            for key in ("unchanged", "changed", "added", "removed")
        },
        "changed_by_category": dict(sorted(changed_category_counter.items())),
        "changed_field_counts": dict(sorted(changed_field_counter.items())),
        "answer_change_classification_counts": dict(sorted(classification_counter.items())),
        "existing_suspected_incomplete_count": len(existing_suspect_ids),
        "existing_suspected_incomplete_ids": existing_suspect_ids,
        "candidate_suspected_incomplete_count": len(candidate_suspect_ids),
        "candidate_suspected_incomplete_ids": candidate_suspect_ids,
        "existing_trailing_ellipsis_count": sum(
            "trailing_ellipsis" in item["existing_suspected_incomplete"] for item in items
        ),
        "candidate_incomplete_marker_count": sum(
            "incomplete_marker" in item["candidate_suspected_incomplete"] for item in items
        ),
        "answer_text_included": False,
    }

    report: dict[str, Any] = {
        "summary": summary,
        "entries": items,
    }
    if existing_path is not None or raw_dir is not None or extractor_path is not None:
        report["inputs"] = {
            "existing": str(existing_path) if existing_path is not None else None,
            "raw_dir": str(raw_dir) if raw_dir is not None else None,
            "extractor": str(extractor_path) if extractor_path is not None else None,
            "answer_text_included": False,
        }
    return report


def ensure_safe_output_path(
    path: Path | str,
    *,
    project_root: Path | str = PROJECT_ROOT,
    temp_root: Path | str | None = None,
) -> Path:
    candidate = Path(path).expanduser().resolve()
    protected_root = Path(project_root).resolve()
    if candidate == protected_root or candidate.is_relative_to(protected_root):
        raise ValueError(f"Refusing to write inside repository: {candidate}")
    if candidate.exists():
        raise ValueError(f"Refusing to overwrite existing output file: {candidate}")
    allowed_root = Path(temp_root if temp_root is not None else tempfile.gettempdir()).resolve()
    if candidate == allowed_root or not candidate.is_relative_to(allowed_root):
        raise ValueError(f"Output path must be under temporary directory: {allowed_root}")
    if not candidate.parent.is_dir():
        raise ValueError(f"Output parent directory does not exist: {candidate.parent}")
    return candidate


def write_report_safely(
    report: dict[str, Any],
    path: Path | str,
    *,
    project_root: Path | str = PROJECT_ROOT,
    temp_root: Path | str | None = None,
) -> Path:
    target = ensure_safe_output_path(path, project_root=project_root, temp_root=temp_root)
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    with target.open("x", encoding="utf-8") as handle:
        handle.write(payload)
    return target


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--existing", type=Path, default=DEFAULT_EXISTING)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--extractor", type=Path, default=DEFAULT_EXTRACTOR)
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional new report path under the system temporary directory; default is stdout.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    existing_entries = load_entries(args.existing, "existing")
    extractor = load_extractor_module(args.extractor)
    candidate_entries = build_candidate_faq_entries(args.raw_dir, extractor)
    report = build_audit_report(
        existing_entries,
        candidate_entries,
        existing_path=args.existing,
        raw_dir=args.raw_dir,
        extractor_path=args.extractor,
    )
    if args.output is not None:
        written = write_report_safely(report, args.output)
        print(
            json.dumps(
                {"report_written": str(written), "summary": report["summary"]},
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
