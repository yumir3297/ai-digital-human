"""Exercise the real DynEvo preview against isolated, synthetic signals."""

import asyncio
import json
import platform
import sqlite3
import subprocess
import sys
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

from app.core.exceptions import AppError
from app.schemas.dynamic_evolution import EvolutionReviewRequest
from app.services.evolution.recorder import EvolutionSampleRecorder
from app.services.evolution.service import DynamicEvolutionService
from app.tests.async_db import open_test_session


SIGNALS = [
    {"raw_query": "到镜台走哪条路", "normalized_query": "镜台步行路线", "hit_level": "rag_insufficient"},
    {"raw_query": "东苑何时关闭", "normalized_query": "东苑关闭时间", "hit_level": "rag_llm_fallback"},
    {"raw_query": "可以寄放行李吗", "normalized_query": "行李寄存", "hit_level": "rag"},
]


async def try_gate(action):
    started = perf_counter_ns()
    try:
        await action
    except AppError as exc:
        return {"status": exc.status_code, "code": exc.error_code, "elapsed_ns": perf_counter_ns() - started}
    return {"status": "unexpectedly_allowed", "elapsed_ns": perf_counter_ns() - started}


async def evaluate():
    engine, session = await open_test_session()
    try:
        service = DynamicEvolutionService(session)
        recorder = EvolutionSampleRecorder(session)
        initial_policy = (await service.overview())["runtime_policy"]
        observations = []
        for i, signal in enumerate(SIGNALS, start=1):
            started = perf_counter_ns()
            row = await recorder.record_interaction(
                **signal,
                chat_log_id=None,
                session_id=f"synthetic-visit-{i}",
                answer="",
                sources=[],
                latency_ms=0,
            )
            observations.append({
                "input": signal,
                "id": row.id,
                "triggers": json.loads(row.trigger_codes_json),
                "elapsed_ns": perf_counter_ns() - started,
            })
        started = perf_counter_ns()
        candidates = await service.generate_candidates()
        generate_ns = perf_counter_ns() - started
        evaluations = []
        for candidate in candidates:
            started = perf_counter_ns()
            row, report = await service.evaluate_candidate(candidate.id)
            elapsed = perf_counter_ns() - started
            approval = await try_gate(service.review_candidate(row.id, EvolutionReviewRequest(decision="approved")))
            publication = await try_gate(service.publish_candidate(row.id))
            evaluations.append({
                "candidate_id": row.id,
                "kind": row.kind,
                "source_sample_ids": json.loads(row.source_sample_ids_json),
                "proposal": json.loads(row.proposal_json),
                "state": row.status,
                "evaluation_id": report.id,
                "evaluation_mode": json.loads(report.metrics_json)["evaluation_mode"],
                "candidate_measurements": json.loads(report.optimized_json),
                "passed": report.passed,
                "evaluate_ns": elapsed,
                "approve": approval,
                "publish": publication,
            })
        final_policy = (await service.overview())["runtime_policy"]
        release_count = len(await service.list_releases())
    finally:
        await session.close()
        await engine.dispose()

    valid = (
        sorted(item["kind"] for item in evaluations) == ["alias_faq", "reranker"]
        and all(
            not item["passed"] and item["candidate_measurements"] is None
            and item["state"] == "evaluation_failed"
            and all(item[stage]["status"] == 409 and item[stage]["code"] == "evaluation_gate_failed"
                    for stage in ("approve", "publish"))
            for item in evaluations
        )
        and initial_policy == final_policy
        and release_count == 0
    )
    return {
        "observations": observations,
        "generate_ns": generate_ns,
        "evaluations": evaluations,
        "initial_policy": initial_policy,
        "final_policy": final_policy,
        "release_count": release_count,
        "mechanism_check_passed": valid,
    }


if __name__ == "__main__":
    result = asyncio.run(evaluate())
    result["metadata"] = {
        "source_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "sqlite": sqlite3.sqlite_version,
        "dependencies": {name: version(name) for name in ("SQLAlchemy", "aiosqlite", "pydantic")},
        "command": ["python", *sys.argv],
        "scope": "Synthetic signals, in-memory SQLite and real services. Timings are single observations, not SLOs. No strategy comparison, network or providers.",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["mechanism_check_passed"] else 2)
