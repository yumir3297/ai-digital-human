"""Replay frozen v2 K01–K03 on the managed vector path with no provider calls."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import sys
from tempfile import mkdtemp
import traceback
from unittest.mock import patch
from urllib.parse import urlencode
from uuid import uuid4

from eval.competition_rc import workflow as rc
from eval.scenario_rubric.score_existing import digest, evaluate_assertion, normalize


RUBRIC = rc.ROOT / "eval/scenario_rubric"
INDEX = "/api/admin/knowledge-index-status"
BUILD = "/api/admin/build-rag-index"


def vector_snippet(title, content):
    # Unlike the archived repository path, the indexed document includes
    # the title and category ahead of the original content.
    return "\n".join((title, "景点信息", content))


class UpdateWorkflow(rc.Workflow):
    async def observe(self, phase, subject_id, control, revision_id=None, content=None):
        from app.api.chat import get_cached_embedder, get_cached_vector_store

        state = await self.entry(phase, subject_id)
        index = await self.request(f"{phase}_index", "GET", INDEX, admin=True)
        catalog = await self.request(f"{phase}_catalog", "GET", rc.CATALOG)
        store = get_cached_vector_store(str(self.settings.chroma_persist_root), self.settings.rag_collection_name)
        embedder = get_cached_embedder(self.settings.embedding_model_name, str(self.settings.model_cache_root))
        raw = store.query(embedder.embed(rc.VISIBILITY_QUERY), top_k=5, generation=state["generation"])
        chat = await self.chat(phase, rc.VISIBILITY_QUERY)

        expected_catalog = {rc.OTHER_SPOT: control["published_revision_id"]}
        expected_sources = {(control["id"], control["published_revision_id"], vector_snippet(rc.OTHER_TITLE, rc.CONTROL))}
        if revision_id is not None:
            expected_catalog[rc.SPOT] = revision_id
            expected_sources.add((subject_id, revision_id, vector_snippet(rc.TITLE, content)))

        actual_catalog = {item["spot_code"]: item["published_revision_id"] for item in catalog["items"]}
        actual_sources = {(item["entry_id"], item["revision_id"], item["snippet"]) for item in chat["sources"]}
        candidates = [{"chunk_id": hit.id, "score": hit.score, "metadata": hit.metadata,
                       "document": hit.document} for hit in raw]
        expected_pairs = {(entry, revision) for entry, revision, _ in expected_sources}
        raw_pairs = {(int(hit.metadata["source_entry_id"]), hit.metadata["revision_id"]) for hit in raw}
        checks = {
            "current_managed_index": index == {"current": True, "knowledge_generation": state["generation"],
                                               "indexed_generation": state["generation"]},
            "same_query_actual_vector_path": chat["normalized_query"] == rc.VISIBILITY_QUERY
            and chat["retrieval_runtime"]["path"] == "vector" and chat["retrieval_runtime"]["retrieval_executed"],
            "published_pointer": state["published_revision_id"] == revision_id,
            "catalog_and_control": actual_catalog == expected_catalog and len(catalog["items"]) == len(expected_catalog),
            "current_sse_sources_and_control": actual_sources == expected_sources
            and len(chat["sources"]) == len(expected_sources),
            "control_in_stub_text": rc.CONTROL in chat["text"],
            "expected_revision_in_stub_text": all(
                (marker in chat["text"]) == (marker == content) for marker in (rc.V1, rc.V2)
            ),
            "current_revisions_present_in_raw_index": expected_pairs <= raw_pairs,
            "withdrawal_state": (state["withdrawn_at"] is not None) == (phase == "withdrawn"),
        }
        if phase in {"draft_only", "draft_v2"}:
            checks["draft_never_indexed"] = state["draft_revision_id"] is not None and (
                subject_id, state["draft_revision_id"]
            ) not in raw_pairs

        self.report["phases"][phase] = {"checks": checks, "raw_candidates": candidates}


async def replay(report, db_url):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import text
    from sqlalchemy.engine import make_url

    from app.api.router import api_router
    from app.core.config import get_settings
    from app.core.exceptions import register_exception_handlers
    from app.db.session import AsyncSessionLocal, engine

    settings = get_settings()
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(api_router)
    try:
        rc.check(report, "private database and credential-free stub",
                 settings.database_url == db_url and engine.url == make_url(db_url)
                 and settings.llm_provider == "stub" and not settings.llm_api_key)
        async with AsyncSessionLocal() as session:
            connection = (await session.execute(text(
                "SELECT current_database() AS database, inet_server_addr() AS tcp_address, "
                "current_setting('server_version') AS version, current_setting('listen_addresses') AS listen_addresses, "
                "current_setting('unix_socket_directories') AS socket_directory"
            ))).mappings().one()
            report["environment"]["database_connection"] = dict(connection)
            rc.check(report, "PostgreSQL is private and socket-only", connection["database"] == "guide_test_workflow"
                     and connection["tcp_address"] is None and connection["listen_addresses"] == ""
                     and connection["socket_directory"] == engine.url.query["host"])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://workflow.invalid") as client:
            workflow = UpdateWorkflow(report, client, AsyncSessionLocal, settings)
            login = await workflow.request("login", "POST", "/api/auth/login", json={"password": settings.admin_password})
            workflow.auth["Authorization"] = f"Bearer {login['token']}"
            control_draft = await workflow.draft("control_draft", rc.OTHER_TITLE, rc.CONTROL, rc.OTHER_SPOT)
            control = await workflow.publish("publish_control", control_draft)
            await workflow.request("index_build", "POST", BUILD, admin=True)
            subject = await workflow.draft("subject_draft_v1", rc.TITLE, rc.V1, rc.SPOT)
            await workflow.observe("draft_only", subject["id"], control)
            v1 = await workflow.publish("publish_v1", subject)
            await workflow.observe("published_v1", subject["id"], control, v1["published_revision_id"], rc.V1)
            draft_v2 = await workflow.request("subject_draft_v2", "PUT", f"{rc.KNOWLEDGE}/{subject['id']}",
                                              admin=True, json={"content": rc.V2, "expected_version": v1["lock_version"]})
            await workflow.observe("draft_v2", subject["id"], control, v1["published_revision_id"], rc.V1)
            v2 = await workflow.publish("publish_v2", draft_v2)
            await workflow.observe("published_v2", subject["id"], control, v2["published_revision_id"], rc.V2)
            await workflow.request("withdraw_subject", "DELETE", f"{rc.KNOWLEDGE}/{subject['id']}", admin=True)
            await workflow.observe("withdrawn", subject["id"], control)
    finally:
        await engine.dispose()


def score(report, cases):
    for case in cases:
        phase = case["fixture"]["selector"]["phase"]
        row = {"id": case["id"], "phase": phase, "status": "blocked"}
        report["cases"].append(row)
        if phase not in report["phases"]:
            continue
        selector = {"phase": phase, "subject": rc.SPOT}
        arms = normalize({"scenario": "publication", "input": {"fixture_selector": selector}}, {"workflow": report})
        row["observed"] = arms
        row["checks"] = []
        for assertion in case["checks"]:
            passed, observed = evaluate_assertion(arms, assertion)
            row["checks"].append({"assertion": assertion, "observed": observed, "passed": passed})
        prerequisites = {
            **report["phases"][phase]["checks"],
            **{f"{prior}_passed": all(report["phases"].get(prior, {}).get("checks", {"missing": False}).values())
               for prior in {"published_v2": ("published_v1", "draft_v2"),
                             "withdrawn": ("published_v2",)}.get(phase, ())},
        }
        row["prerequisites"] = prerequisites
        row["status"] = "passed" if all(prerequisites.values()) and all(x["passed"] for x in row["checks"]) else "failed"


def execute(report, pg_bin, scratch):
    home = scratch / "home"
    home.mkdir(mode=0o700)
    port = "55439"
    db_url = "postgresql+asyncpg://workflow@/guide_test_workflow?" + urlencode({"host": str(scratch), "port": port})
    env = {
        "PATH": f"{pg_bin}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home), "TMPDIR": str(scratch),
        "LANG": "en_US.UTF-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(rc.BACKEND),
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "ANONYMIZED_TELEMETRY": "False",
        "DATABASE_URL": db_url, "APP_ENV": "test", "SITE_ID": "rc-synthetic-site",
        "ADMIN_PASSWORD": uuid4().hex, "ADMIN_TOKEN_SECRET": uuid4().hex,
        "LLM_PROVIDER": "stub", "VISION_PROVIDER": "stub", "ASR_PROVIDER": "stub", "TTS_PROVIDER": "stub",
        "ENABLE_SAMPLE_DATA": "false", "SERVE_FRONTEND": "false", "EMBEDDING_MODEL_NAME": "simple-dev-embedder",
        "PROCESSED_DATA_DIR": str(scratch / "processed"), "FAQ_DATA_PATH": str(scratch / "faq.json"),
        "CHROMA_PERSIST_DIR": str(scratch / "chroma"), "MODEL_CACHE_DIR": str(scratch / "models"),
    }
    report["environment"]["settings"] = {key: value for key, value in env.items() if not key.startswith("ADMIN_")}
    sys.path.insert(0, str(rc.BACKEND))
    try:
        # Reuse the RC runner's migrated PostgreSQL lifecycle. Replace only its
        # test callback; all product routes/services remain untouched.
        with patch.dict(os.environ, env, clear=True), patch.object(rc, "run_workflow", replay):
            os.chdir(scratch)
            report["environment"]["packages"] = {name: rc.version(name) for name in (
                "fastapi", "starlette", "httpx", "sqlalchemy", "asyncpg", "psycopg", "psycopg-binary",
                "alembic", "chromadb", "pydantic",
            )}
            rc.run_postgres(report, pg_bin, scratch, scratch, port, db_url)
    finally:
        os.chdir(rc.ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="new JSON file in a private 0700 directory")
    args = parser.parse_args()
    os.umask(0o077)
    output = args.output.absolute()
    output_root = output.parent.resolve(strict=True)
    if output_root.stat().st_mode & 0o077 or output_root.is_relative_to(rc.ROOT):
        parser.error("output must be outside the worktree in a private directory")
    logging.basicConfig(level=logging.WARNING)
    cases_path, schema_path = (RUBRIC / name for name in ("cases-v2.json", "v2-scoring-schema.json"))
    frozen = json.loads(cases_path.read_text())
    cases = [case for case in frozen["cases"] if case["category"] == "knowledge_dynamic"]
    if [case["id"] for case in cases] != ["K01", "K02", "K03"]:
        parser.error("unexpected frozen case set")
    inputs = (cases_path, schema_path, Path(rc.__file__), RUBRIC / "score_existing.py", Path(__file__))
    report = {
        "started_at": datetime.now(UTC).isoformat(), "frozen_rubric_source": frozen["source_commit"],
        "comparison_mode": "workflow", "data": "frozen synthetic fixture", "provider": "built-in LLM stub",
        "scope": "one in-process ASGI run; single production worker job per publication; no browser or polling loop",
        "sha256": {str(path.resolve().relative_to(rc.ROOT)): digest(path) for path in inputs},
        "environment": {"platform": platform.platform(), "python": sys.version, "argv": sys.orig_argv},
        "commands": [], "checks": [], "failures": [], "cases": [], "phases": {},
        "http": {}, "chat": {}, "entry_snapshots": {}, "publication_worker": {},
    }
    with output.open("x", encoding="utf-8") as handle:
        scratch = None
        try:
            report["head"] = rc.run_command(report, ["git", "rev-parse", "HEAD"], rc.ROOT)
            report["backend_tree"] = rc.run_command(report, ["git", "rev-parse", "HEAD:backend"], rc.ROOT)
            tracked = rc.run_command(report, ["git", "status", "--porcelain", "--untracked-files=no", "--",
                                               "backend", "eval/competition_rc/workflow.py", "eval/scenario_rubric"], rc.ROOT)
            rc.check(report, "production backend and frozen inputs match recorded HEAD", not tracked)
            # A short path leaves room for the macOS Unix socket filename.
            scratch = Path(mkdtemp(prefix="", dir=output_root))
            execute(report, args.pg_bin.resolve(strict=True), scratch)
        except Exception:
            report["failures"].append({"stage": "workflow", "traceback": traceback.format_exc()})
            if scratch and (scratch / "postgres.log").is_file():
                report["postgres_log_tail"] = (scratch / "postgres.log").read_text(errors="replace")[-8000:]
        finally:
            if scratch and not (scratch / "pg/postmaster.pid").exists():
                shutil.rmtree(scratch)
        score(report, cases)
        passed = sum(row["status"] == "passed" for row in report["cases"])
        report["summary"] = {"passed": passed, "denominator": len(cases),
                             "nonpassing_ids": [row["id"] for row in report["cases"] if row["status"] != "passed"]}
        report["finished_at"] = datetime.now(UTC).isoformat()
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps(report["summary"], ensure_ascii=False))
    return int(passed != len(cases) or bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
