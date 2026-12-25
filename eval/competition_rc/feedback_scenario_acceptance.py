"""Independent synthetic acceptance of repeated missing-evidence chat turns."""

import argparse
import asyncio
import json
import platform
import sqlite3
import subprocess
import sys
import traceback
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

from app.api.chat import build_pipeline, close_cached_llm_service
from app.core.config import Settings
from app.repositories.chat_log import ChatLogRepository
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.schemas.chat import ChatRequest
from app.schemas.dynamic_evolution import EvolutionReviewRequest
from app.services.evolution.service import DynamicEvolutionService
from app.services.rag.embedder import SimpleEmbedder
from app.services.rag.retriever import RepositoryBackedRAGService
from app.tests.async_db import open_test_session
from eval.competition_rc.evolution import try_gate


TURNS = (
    ("synthetic-1", "琥珀试验舱能测量水晶振幅吗？"),
    ("synthetic-2", "请问琥珀试验舱能测量水晶振幅吗!"),
    ("synthetic-control", "银砂试验台可校验石英频率吗？"),
)
REPEATED = "琥珀试验舱能测量水晶振幅吗"
CONTROL = "银砂试验台可校验石英频率吗"
EXPECTED = {
    "normalized_by_turn": [REPEATED, REPEATED, CONTROL],
    "blind_spot_hits": {REPEATED: 2, CONTROL: 1},
    "blind_spot_status": "open",
    "blind_spot_category": "rag_no_docs",
    "hit_level": "rag_insufficient",
    "sample_status": "observed",
    "sample_signal": "blind_spot",
    "required_trigger": "no_evidence",
    "candidate_kind": "alias_faq",
    "draft_status": "draft",
    "evaluation_status": "evaluation_failed",
    "evaluation_passed": False,
    "candidate_measurements": None,
    "approval_and_publication": {"status": 409, "code": "evaluation_gate_failed"},
    "release_count": 0,
}


async def exercise(evidence, private_dir):
    engine, session = await open_test_session()
    checks = evidence["checks"]
    try:
        pipeline = await build_pipeline(session, Settings(
            _env_file=None, app_env="test", llm_provider="stub", tts_provider="stub",
            embedding_model_name=SimpleEmbedder.model_name,
            model_cache_dir=str(private_dir / "model-cache"),
            guidematch_enabled=False, guide_loop_pilot_enabled=False, guide_loop_visitor_enabled=False,
        ))
        evidence["retriever"] = type(pipeline.rag_service).__name__
        checks["repository_retriever"] = isinstance(pipeline.rag_service, RepositoryBackedRAGService)
        service = DynamicEvolutionService(session)
        evidence["initial_policy"] = (await service.overview())["runtime_policy"]
        chat_logs = ChatLogRepository(session)
        samples_by_query = {REPEATED: [], CONTROL: []}
        for (session_id, query), normalized in zip(TURNS, EXPECTED["normalized_by_turn"], strict=True):
            turn = {"session_id": session_id, "query": query, "sse": []}
            evidence["turns"].append(turn)
            async for event in pipeline.stream_chat(ChatRequest(query=query, session_id=session_id, text_only=True)):
                turn["sse"].append({"type": event.type, "data": event.data})
            types = [event["type"] for event in turn["sse"]]
            checks[f"{session_id}:no_evidence_completion"] = (
                types[-1:] == ["done"] and "text" in types and not {"error", "sources"}.intersection(types)
            )
            if types[-1:] != ["done"]:
                continue
            done = turn["sse"][-1]["data"]
            log_id = done.get("chat_log_id")
            log = await chat_logs.get_for_session(log_id, session_id) if isinstance(log_id, int) else None
            if log is not None:
                turn["chat_log"] = {
                    "id": log.id, "raw_query": log.raw_query, "normalized_query": log.normalized_query,
                    "hit_level": log.hit_level, "sources": json.loads(log.sources),
                }
            checks[f"{session_id}:chat_log"] = (
                log is not None and log.raw_query == query and log.normalized_query == normalized
                and done.get("hit_level") == log.hit_level == EXPECTED["hit_level"]
                and turn["chat_log"]["sources"] == []
            )
            samples = [sample for sample in await service.list_samples() if sample.chat_log_id == log_id]
            turn["samples"] = [{
                "id": sample.id, "chat_log_id": sample.chat_log_id, "raw_query": sample.raw_query,
                "normalized_query": sample.normalized_query, "status": sample.status,
                "signal_type": sample.signal_type, "triggers": json.loads(sample.trigger_codes_json),
                "hit_level": sample.hit_level, "evidence": json.loads(sample.evidence_json),
                "retrieval": json.loads(sample.retrieval_runtime_json),
            } for sample in samples]
            checks[f"{session_id}:evolution_record"] = log is not None and len(samples) == 1 and all(
                sample["raw_query"] == query and sample["normalized_query"] == normalized
                and sample["status"] == EXPECTED["sample_status"] and sample["signal_type"] == EXPECTED["sample_signal"]
                and EXPECTED["required_trigger"] in sample["triggers"]
                and sample["hit_level"] == EXPECTED["hit_level"] and sample["evidence"] == []
                and sample["retrieval"].get("retrieval_executed") is True and sample["retrieval"].get("document_count") == 0
                for sample in turn["samples"]
            )
            samples_by_query[normalized].extend(sample.id for sample in samples)

        blind_spots = await KnowledgeBlindSpotRepository(session).list()
        evidence["blind_spots"] = [{
            "id": spot.id, "normalized_query": spot.normalized_query, "hit_count": spot.hit_count,
            "status": spot.status, "category": spot.category, "raw_queries": json.loads(spot.raw_query_samples_json),
        } for spot in blind_spots]
        checks["blind_spot_grouping"] = (
            {spot.normalized_query: spot.hit_count for spot in blind_spots} == EXPECTED["blind_spot_hits"]
            and all(
                spot["status"] == EXPECTED["blind_spot_status"] and spot["category"] == EXPECTED["blind_spot_category"]
                and spot["raw_queries"] == [query for (_, query), normalized in zip(TURNS, EXPECTED["normalized_by_turn"], strict=True)
                                           if normalized == spot["normalized_query"]]
                for spot in evidence["blind_spots"]
            )
        )

        candidates = await service.generate_candidates()
        evidence["drafts"] = [{
            "id": candidate.id, "kind": candidate.kind, "status": candidate.status,
            "source_sample_ids": json.loads(candidate.source_sample_ids_json),
            "proposal": json.loads(candidate.proposal_json),
        } for candidate in candidates]
        expected_groups = {key: sorted(ids) for key, ids in samples_by_query.items()}
        expected_counts = EXPECTED["blind_spot_hits"]
        checks["draft_grouping"] = (
            {key: len(ids) for key, ids in expected_groups.items()} == expected_counts
            and len(candidates) == len(expected_groups)
            and sorted(draft["source_sample_ids"] for draft in evidence["drafts"]) == sorted(expected_groups.values())
            and all(draft["kind"] == EXPECTED["candidate_kind"] and draft["status"] == EXPECTED["draft_status"]
                    for draft in evidence["drafts"])
        )
        repeated_draft = next((draft for draft in evidence["drafts"]
                               if draft["source_sample_ids"] == expected_groups[REPEATED]), None)
        if repeated_draft is not None:
            proposal = repeated_draft["proposal"]
            checks["proposal"] = (
                proposal.get("strategy") == EXPECTED["candidate_kind"]
                and proposal.get("normalized_queries") == [REPEATED]
                and set(proposal.get("observed_queries", [])) == {query for _, query in TURNS[:2]}
                and proposal.get("safety_constraints", {}).get("no_fact_generation") is True
            )
            row, evaluation = await service.evaluate_candidate(repeated_draft["id"])
            evidence["evaluation"] = {
                "id": evaluation.id, "status": row.status, "sample_count": evaluation.sample_count,
                "passed": evaluation.passed, "candidate_measurements": json.loads(evaluation.optimized_json),
                "metrics": json.loads(evaluation.metrics_json),
                "approval": await try_gate(service.review_candidate(row.id, EvolutionReviewRequest(decision="approved"))),
                "publication": await try_gate(service.publish_candidate(row.id)),
            }
            observed = evidence["evaluation"]
            checks["unvalidated_proposal_blocked"] = (
                observed["sample_count"] == expected_counts[REPEATED]
                and observed["status"] == EXPECTED["evaluation_status"]
                and observed["passed"] is EXPECTED["evaluation_passed"]
                and observed["candidate_measurements"] is EXPECTED["candidate_measurements"]
                and all(observed[stage][key] == value for stage in ("approval", "publication")
                        for key, value in EXPECTED["approval_and_publication"].items())
            )
        else:
            checks["proposal"] = checks["unvalidated_proposal_blocked"] = False
        evidence["final_policy"] = (await service.overview())["runtime_policy"]
        evidence["release_count"] = len(await service.list_releases())
        checks["active_policy_and_releases"] = (
            evidence["initial_policy"] == evidence["final_policy"]
            and evidence["release_count"] == EXPECTED["release_count"]
        )
    finally:
        await close_cached_llm_service()
        await session.close()
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root", type=Path, required=True, help="Existing private evidence parent directory")
    args = parser.parse_args()
    private_dir = Path(mkdtemp(prefix="feedback-scenario-", dir=args.private_root.resolve()))
    private_dir.chmod(0o700)
    runner = Path(__file__).resolve()
    repo = runner.parents[2]
    evidence = {
        "metadata": {
            "source_commit": subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip(),
            "runner_sha256": sha256(runner.read_bytes()).hexdigest(),
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version, "platform": platform.platform(),
            "dependencies": {name: version(name) for name in ("SQLAlchemy", "aiosqlite", "pydantic")},
            "command": [sys.executable, *sys.argv],
            "scope": "Synthetic requests; empty in-memory SQLite catalog; stub LLM/TTS and local simple embedder.",
        },
        "input": TURNS, "expected": EXPECTED, "checks": {}, "turns": [],
    }
    try:
        asyncio.run(exercise(evidence, private_dir))
    except Exception:
        evidence["error"] = traceback.format_exc()
    evidence["passed"] = "error" not in evidence and bool(evidence["checks"]) and all(evidence["checks"].values())
    output = private_dir / "repeated-unknown.json"
    output.touch(mode=0o600, exist_ok=False)
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{'PASS' if evidence['passed'] else 'FAIL'} {output}")
    return 0 if evidence["passed"] else 2


if __name__ == "__main__":
    sys.exit(main())
