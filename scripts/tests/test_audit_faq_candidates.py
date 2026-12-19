#!/usr/bin/env python3
"""Isolated tests for scripts/audit_faq_candidates.py.

Run with:
    python3 -m unittest discover -s scripts/tests -v

The real-data integration test is skipped unless python-docx is available.
To run it offline:
    uv run --offline --no-project --with python-docx==1.2.0 \
        python -m unittest discover -s scripts/tests -v
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_faq_candidates as audit  # noqa: E402


def make_entry(
    entry_id: str,
    *,
    category: str = "景点介绍",
    aliases: list[str] | None = None,
    sources: list[str] | None = None,
    answer: str = "这是一段长度足够用于测试的完整答案内容，不包含任何敏感讲解信息。",
) -> dict:
    return {
        "id": entry_id,
        "category": category,
        "aliases": aliases if aliases is not None else [f"{entry_id}别名"],
        "sources": sources if sources is not None else [f"source.docx - {entry_id}"],
        "answer": answer,
    }


class FakeExtractor:
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []

    def extract_spot_records(self, path: Path):
        self.calls.append(("extract_spot_records", path.name))
        return [{"景点名称": "假景点"}]

    def extract_guide_sections(self, path: Path):
        self.calls.append(("extract_guide_sections", path.name))
        return [{"title": "景区概况与千年历史渊源", "content": "概况正文"}]

    def load_clean_paragraphs(self, path: Path):
        self.calls.append(("load_clean_paragraphs", path.name))
        return ["导览段落"]

    def build_guide_mentions(self, paragraphs, spot_names):
        self.calls.append(("build_guide_mentions", (len(paragraphs), list(spot_names))))
        return {name: ["不应进入候选答案的讲解词"] for name in spot_names}

    def build_overview_faq(self, sections, source_name: str):
        self.calls.append(("build_overview_faq", source_name))
        return [
            make_entry(
                "faq_overview_001",
                category="景区概况",
                aliases=["景区在哪里"],
                sources=[f"{source_name} - 景区概况与千年历史渊源"],
                answer="概况候选答案内容足够长，用于验证内存生成不会写入现有文件。",
            )
        ]

    def build_spot_faqs(self, records, source_name: str, guide_mentions):
        self.calls.append(("build_spot_faqs", (len(records), source_name, sorted(guide_mentions))))
        return [
            make_entry(
                "faq_spot_001",
                aliases=["假景点是什么"],
                sources=[f"{source_name} - 假景点"],
                answer="假景点候选介绍答案内容足够长，且不包含导览讲解补充。",
            )
        ]

    def deduplicate_faq_entries(self, entries):
        self.calls.append(("deduplicate_faq_entries", len(entries)))
        return list(entries)


class AuditComparisonTests(unittest.TestCase):
    def test_compare_lists_metadata_and_omits_answer_bodies(self) -> None:
        old_truncated = "这是旧答案的完整前缀内容用于检测截断恢复情况并且长度足够长…"
        new_expanded = "这是旧答案的完整前缀内容用于检测截断恢复情况并且长度足够长补充的新内容。"
        old_marker = "某景点建筑参数约为一百米长，"
        new_marker = "某景点建筑参数约为一百米长，【原始参数疑似不完整】"
        sensitive_old = "OLD_SENSITIVE_PRESENTER_NOTE 旧答案正文长度足够避免短文本标记"
        sensitive_new = "NEW_SENSITIVE_PRESENTER_NOTE 新答案正文长度足够避免短文本标记"

        existing = [
            make_entry("faq_same", aliases=["相同别名"], sources=["guide.docx - 相同"]),
            make_entry("faq_expand", answer=old_truncated),
            make_entry(
                "faq_meta",
                category="景点参数",
                aliases=["旧别名"],
                sources=["old.docx - 某景点"],
                answer=old_marker,
            ),
            make_entry("faq_content", answer=sensitive_old),
            make_entry("faq_removed", category="开放信息", answer="被移除条目的旧答案内容足够长用于测试目的。"),
        ]
        candidate = [
            make_entry("faq_same", aliases=["相同别名"], sources=["guide.docx - 相同"]),
            make_entry("faq_expand", answer=new_expanded),
            make_entry(
                "faq_meta",
                category="景点介绍",
                aliases=["新别名", "补充别名"],
                sources=["new.docx - 某景点"],
                answer=new_marker,
            ),
            make_entry("faq_content", answer=sensitive_new),
            make_entry(
                "faq_added",
                category="景区概况",
                aliases=["新增别名"],
                sources=["new.docx - 新增"],
                answer="新增条目的答案内容足够长用于测试新增状态和标记处理。",
            ),
        ]

        report = audit.build_audit_report(existing, candidate)
        entries = {item["id"]: item for item in report["entries"]}
        summary = report["summary"]

        self.assertEqual(
            summary["status_counts"],
            {"unchanged": 1, "changed": 3, "added": 1, "removed": 1},
        )
        self.assertEqual(summary["existing_count"], 5)
        self.assertEqual(summary["candidate_count"], 5)
        self.assertEqual(summary["changed_field_counts"]["answer"], 3)
        self.assertFalse(summary["answer_text_included"])

        same = entries["faq_same"]
        self.assertEqual(same["status"], "unchanged")
        self.assertEqual(same["category"], "景点介绍")
        self.assertEqual(same["aliases"], ["相同别名"])
        self.assertEqual(same["sources"], ["guide.docx - 相同"])
        self.assertEqual(same["changed_fields"], [])
        self.assertFalse(same["answer_change"]["changed"])

        expanded = entries["faq_expand"]
        self.assertEqual(expanded["status"], "changed")
        self.assertEqual(expanded["changed_fields"], ["answer"])
        self.assertEqual(expanded["answer_change"]["classification"], "truncated_answer_expanded")
        self.assertTrue(expanded["answer_change"]["existing_ends_with_ellipsis"])
        self.assertTrue(expanded["answer_change"]["existing_ellipsis_prefix_matches_candidate"])
        self.assertIn("trailing_ellipsis", expanded["existing_suspected_incomplete"])
        self.assertEqual(expanded["candidate_suspected_incomplete"], [])

        meta = entries["faq_meta"]
        self.assertEqual(meta["status"], "changed")
        self.assertEqual(
            meta["changed_fields"],
            ["answer", "category", "aliases", "sources"],
        )
        self.assertEqual(meta["category"], "景点介绍")
        self.assertEqual(meta["aliases"], ["新别名", "补充别名"])
        self.assertEqual(meta["sources"], ["new.docx - 某景点"])
        self.assertEqual(meta["answer_change"]["classification"], "incomplete_marker_added")
        self.assertIn("dangling_separator", meta["existing_suspected_incomplete"])
        self.assertIn("incomplete_marker", meta["candidate_suspected_incomplete"])
        self.assertEqual(
            set(meta["metadata_changes"]),
            {"category", "aliases", "sources"},
        )
        self.assertEqual(meta["metadata_changes"]["category"]["existing"], "景点参数")
        self.assertEqual(meta["metadata_changes"]["category"]["candidate"], "景点介绍")

        content = entries["faq_content"]
        self.assertEqual(content["answer_change"]["classification"], "content_changed")
        self.assertFalse(content["answer_change"]["existing_ends_with_ellipsis"])

        removed = entries["faq_removed"]
        self.assertEqual(removed["status"], "removed")
        self.assertEqual(removed["category"], "开放信息")
        self.assertEqual(removed["answer_change"]["classification"], "entry_removed")

        added = entries["faq_added"]
        self.assertEqual(added["status"], "added")
        self.assertEqual(added["category"], "景区概况")
        self.assertEqual(added["aliases"], ["新增别名"])
        self.assertEqual(added["sources"], ["new.docx - 新增"])
        self.assertEqual(added["answer_change"]["classification"], "entry_added")

        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
        self.assertNotIn("OLD_SENSITIVE_PRESENTER_NOTE", serialized)
        self.assertNotIn("NEW_SENSITIVE_PRESENTER_NOTE", serialized)
        self.assertNotIn(old_truncated, serialized)
        self.assertNotIn(new_expanded, serialized)
        self.assertNotIn(old_marker, serialized)
        self.assertNotIn(new_marker, serialized)

    def test_incomplete_heuristics(self) -> None:
        self.assertEqual(audit.detect_incomplete_reasons(make_entry("ok")), [])
        self.assertIn("empty_answer", audit.detect_incomplete_reasons(make_entry("empty", answer="   ")))
        self.assertIn("short_answer", audit.detect_incomplete_reasons(make_entry("short", answer="太短")))
        self.assertIn(
            "trailing_ellipsis",
            audit.detect_incomplete_reasons(make_entry("ellipsis", answer="答案在句末被截断了并且使用省略号收尾……")),
        )
        self.assertIn(
            "trailing_ellipsis",
            audit.detect_incomplete_reasons(make_entry("dots", answer="答案在句末被截断并且使用三个点收尾...")),
        )
        self.assertIn(
            "incomplete_marker",
            audit.detect_incomplete_reasons(
                make_entry("marker", answer="参数内容足够长并且带有【原始参数疑似不完整】标记。")
            ),
        )
        self.assertIn(
            "dangling_separator",
            audit.detect_incomplete_reasons(make_entry("dangling", answer="这是一段长度足够的参数内容但是以逗号结尾，")),
        )
        self.assertIn(
            "missing_unit",
            audit.detect_incomplete_reasons(make_entry("unit", answer="这是一段长度足够的参数内容但是缺少单位约45.5")),
        )
        structural = make_entry("structure", aliases=[], sources=[], answer="这是一段长度足够的正常答案内容用于结构检查。")
        structural["category"] = ""
        reasons = audit.detect_incomplete_reasons(structural)
        for reason in ("missing_aliases", "missing_sources", "missing_category"):
            self.assertIn(reason, reasons)

    def test_validation_rejects_duplicate_ids_and_bad_shapes(self) -> None:
        with self.assertRaisesRegex(ValueError, "top-level JSON value must be a list"):
            audit.validate_entries({"id": "x"}, "existing")
        with self.assertRaisesRegex(ValueError, "missing a non-empty string id"):
            audit.validate_entries([{}], "existing")
        with self.assertRaisesRegex(ValueError, "duplicate id"):
            audit.validate_entries([make_entry("dup"), make_entry("dup")], "candidate")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            path.write_text(json.dumps([make_entry("dup"), make_entry("dup")]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate id"):
                audit.load_entries(path, "existing")


class CandidateBuildAndSafetyTests(unittest.TestCase):
    def test_candidate_build_is_in_memory_and_does_not_touch_processed_data(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw_dir = root / "raw"
            processed_dir = root / "processed"
            raw_dir.mkdir()
            processed_dir.mkdir()
            (raw_dir / "灵山胜境 结构化数据集.docx").write_bytes(b"fake structured docx")
            (raw_dir / "灵山胜境：游览指南.docx").write_bytes(b"fake guide docx")
            existing_path = processed_dir / "faq_entries.json"
            original_content = json.dumps([make_entry("faq_overview_001")], ensure_ascii=False)
            existing_path.write_text(original_content, encoding="utf-8")

            before_files = sorted(path.relative_to(root) for path in root.rglob("*"))
            before_bytes = existing_path.read_bytes()
            extractor = FakeExtractor()

            candidates = audit.build_candidate_faq_entries(raw_dir, extractor)

            after_files = sorted(path.relative_to(root) for path in root.rglob("*"))
            self.assertEqual(before_files, after_files)
            self.assertEqual(existing_path.read_bytes(), before_bytes)
            self.assertEqual([entry["id"] for entry in candidates], ["faq_overview_001", "faq_spot_001"])
            for entry in candidates:
                self.assertNotIn("不应进入候选答案的讲解词", entry["answer"])
            self.assertIn(("extract_spot_records", "灵山胜境 结构化数据集.docx"), extractor.calls)
            self.assertIn(("extract_guide_sections", "灵山胜境：游览指南.docx"), extractor.calls)
            self.assertIn(("deduplicate_faq_entries", 2), extractor.calls)

    def test_load_extractor_does_not_write_pycache(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            extractor_path = root / "fake_extractor.py"
            extractor_path.write_text("VALUE = 7\n", encoding="utf-8")
            module = audit.load_extractor_module(extractor_path)
            self.assertEqual(module.VALUE, 7)
            self.assertFalse((root / "__pycache__").exists())

    def test_safe_output_rejects_overwrites_and_repository_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            temp_root = Path(directory).resolve()
            repo_root = temp_root / "repo"
            protected = repo_root / "data" / "processed"
            protected.mkdir(parents=True)
            existing_data = protected / "faq_entries.json"
            existing_data.write_text("original-data", encoding="utf-8")

            report_path = temp_root / "faq_audit_report.json"
            written = audit.write_report_safely(
                {"ok": True},
                report_path,
                project_root=repo_root,
                temp_root=temp_root,
            )
            self.assertEqual(written, report_path)
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), {"ok": True})

            with self.assertRaisesRegex(ValueError, "Refusing to overwrite"):
                audit.write_report_safely(
                    {"ok": False},
                    report_path,
                    project_root=repo_root,
                    temp_root=temp_root,
                )
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8")), {"ok": True})

            with self.assertRaisesRegex(ValueError, "Refusing to write inside repository"):
                audit.write_report_safely(
                    {"ok": False},
                    existing_data,
                    project_root=repo_root,
                    temp_root=temp_root,
                )
            self.assertEqual(existing_data.read_text(encoding="utf-8"), "original-data")

            with self.assertRaisesRegex(ValueError, "Refusing to write inside repository"):
                audit.write_report_safely(
                    {"ok": False},
                    repo_root / "new_report.json",
                    project_root=repo_root,
                    temp_root=temp_root,
                )
            self.assertFalse((repo_root / "new_report.json").exists())

            allowed_temp = temp_root / "allowed_tmp"
            allowed_temp.mkdir()
            outside_temp = temp_root / "outside_report.json"
            with self.assertRaisesRegex(ValueError, "under temporary directory"):
                audit.write_report_safely(
                    {"ok": False},
                    outside_temp,
                    project_root=repo_root,
                    temp_root=allowed_temp,
                )
            self.assertFalse(outside_temp.exists())


_RAW_READY = (
    audit.DEFAULT_EXISTING.is_file()
    and audit.DEFAULT_EXTRACTOR.is_file()
    and audit.DEFAULT_RAW_DIR.is_dir()
    and any(audit.DEFAULT_RAW_DIR.glob("*.docx"))
)
_DOCX_AVAILABLE = importlib.util.find_spec("docx") is not None


@unittest.skipUnless(
    _RAW_READY and _DOCX_AVAILABLE,
    "python-docx or repository raw/processed data is unavailable",
)
class RealDataIntegrationTests(unittest.TestCase):
    def test_real_audit_is_read_only_and_omits_answer_text(self) -> None:
        existing_path = audit.DEFAULT_EXISTING
        before_hash = hashlib.sha256(existing_path.read_bytes()).hexdigest()
        existing = audit.load_entries(existing_path, "existing")
        extractor = audit.load_extractor_module(audit.DEFAULT_EXTRACTOR)
        candidates = audit.build_candidate_faq_entries(audit.DEFAULT_RAW_DIR, extractor)
        report = audit.build_audit_report(
            existing,
            candidates,
            existing_path=existing_path,
            raw_dir=audit.DEFAULT_RAW_DIR,
            extractor_path=audit.DEFAULT_EXTRACTOR,
        )
        after_hash = hashlib.sha256(existing_path.read_bytes()).hexdigest()

        self.assertEqual(before_hash, after_hash)
        self.assertGreater(len(candidates), 0)
        self.assertEqual(report["summary"]["existing_count"], len(existing))
        self.assertEqual(report["summary"]["candidate_count"], len(candidates))
        self.assertFalse(report["summary"]["answer_text_included"])

        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
        for entry in [*existing, *candidates]:
            answer = entry.get("answer")
            if isinstance(answer, str) and len(answer) >= 12:
                self.assertNotIn(answer, serialized)


if __name__ == "__main__":
    unittest.main()
