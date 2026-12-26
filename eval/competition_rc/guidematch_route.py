"""Measure the production FAQ route with GuideMatch absent or unavailable, not model accuracy."""

import argparse
import json
import platform
import subprocess
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from app.services.qa.faq_matcher import FAQEntry, FAQMatcher
from app.services.qa.faq_path_resolver import resolve_faq_path_for_request
from app.services.qa.guidematch_gate import UnavailableGate


FAQS = [
    FAQEntry("bag", "general", ["这里可以寄存行李"], "可到西门服务台寄存。", ["合成服务台须知"]),
    FAQEntry("hours", "general", ["今天开放吗"], "请看今日开放公告。", ["合成开放公告"]),
]
CASES = [
    {"id": "exact", "query": "这里可以寄存行李", "expected": ("faq_exact", "faq_exact")},
    {"id": "trailing-particle", "query": "这里可以寄存行李吗", "expected": ("faq_fuzzy", None)},
    {"id": "image-with-exact-text", "query": "这里可以寄存行李", "vision": True, "expected": (None, None)},
    {"id": "scoped-with-exact-text", "query": "这里可以寄存行李", "scoped": True, "expected": (None, None)},
    {"id": "date-without-exact-alias", "query": "明天开放吗", "expected": (None, None)},
]


def run():
    matcher = FAQMatcher()
    matcher.add(FAQS)
    rows = []
    for case in CASES:
        observed = {}
        for name, gate in (("gate_absent", None), ("gate_unavailable", UnavailableGate())):
            started = perf_counter_ns()
            decision = resolve_faq_path_for_request(
                matcher, case["query"], audience=None, persona="default",
                vision_present=case.get("vision", False), scoped_attraction=case.get("scoped", False),
                guidematch_gate=gate,
            )
            observed[name] = {
                "hit_level": decision.hit_level if decision else None,
                "sources": decision.sources if decision else [],
                "elapsed_ns": perf_counter_ns() - started,
            }
        rows.append({"input": case, "arms": observed, "matches_expected": (
            tuple(arm["hit_level"] for arm in observed.values()) == case["expected"]
        )})
    return rows


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    cases = run()
    print(json.dumps({
        "source_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "dependencies": {name: version(name) for name in ("SQLAlchemy", "pydantic")},
        "baseline": "Production FAQ route with no configured GuideMatch gate; no embedding index in either arm.",
        "comparison": "Same route inputs, comparing the production fallback object UnavailableGate.",
        "scope": "Synthetic examples checking the FAQ fast path; leaving the path does not prove user-visible clarification or downstream answer quality.",
        "cases": cases,
    }, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(case["matches_expected"] for case in cases) else 2)
