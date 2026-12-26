"""Run the competition workflow probes on a new, private PostgreSQL cluster."""

from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime
from hashlib import sha256
from importlib.metadata import version
import json
import logging
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter
import traceback
from urllib.parse import urlencode
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
BASE = "775419572e9a59a848fe4b732b65ab0081316a8f"
CHAT = "/api/chat/stream"
KNOWLEDGE = "/api/knowledge"
PUBLICATIONS = "/api/knowledge-publications/"
CATALOG = "/api/itinerary/catalog"
GUIDE = "/api/admin/guide-loop"
SPOT = "rc-celadon-pavilion"
OTHER_SPOT = "rc-copper-gallery"
TITLE = "青釉试验亭"
OTHER_TITLE = "铜羽试验廊"
VISIBILITY_QUERY = "纹样来源"
VISION_QUERY = "照片里的景点在哪里？"
GUIDE_QUERY = "铜羽纹章象征什么？"
V1 = "纹样来源：合成甲版记载青釉试验亭以纸鸢为纹样，位于模拟东庭。"
V2 = "纹样来源：合成乙版记载青釉试验亭以白鹭为纹样，位于模拟西庭。"
CONTROL = "纹样来源：铜羽试验廊的合成图册把铜羽纹章用于标记雨季观测。"
GUIDE_ANSWER = "按合成图册的图例，铜羽纹章象征雨季观测。"
TRACKED_TESTS = (
    "test_knowledge_workspace_e2e.py",
    "test_knowledge_publication.py",
    "test_vision_api.py",
    "test_vision_confirmation.py",
    "test_guide_loop_matching.py",
    "test_guide_loop_publication.py",
    "test_guide_loop_chat.py",
    "test_guide_loop_knowledge_binding.py",
    "test_guide_loop_visitor.py",
)


def elapsed(start):
    return round((perf_counter() - start) * 1000, 3)


def check(report, name, condition):
    report["checks"].append({"name": name, "passed": bool(condition)})
    if not condition:
        raise AssertionError(name)


def run_command(report, argv, cwd, *, timeout=60, env_overrides=None):
    argv = [str(arg) for arg in argv]
    record = {"argv": argv, "cwd": str(cwd)}
    report["commands"].append(record)
    start = perf_counter()
    environment = None
    if env_overrides:
        record["env_overrides"] = env_overrides
        environment = {**os.environ, **env_overrides}
    try:
        completed = subprocess.run(argv, cwd=cwd, env=environment, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        record.update(
            error="timeout", stdout=(exc.stdout or b"").decode(errors="replace"),
            stderr=(exc.stderr or b"").decode(errors="replace"),
        )
        raise
    finally:
        record["elapsed_ms"] = elapsed(start)
    record.update(exit_code=completed.returncode, stdout=completed.stdout, stderr=completed.stderr)
    completed.check_returncode()
    return completed.stdout.strip()


def parse_sse(body):
    events = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        lines = block.splitlines()
        event_type = next((line[7:] for line in lines if line.startswith("event: ")), None)
        if event_type is not None:
            data = "\n".join(line[6:] for line in lines if line.startswith("data: "))
            events.append({"type": event_type, "data": json.loads(data)})
    return events


class RepositoryFallbackLog(logging.Filter):
    """Keep expected fallback diagnostics in the report instead of repeating tracebacks."""

    def __init__(self, diagnostics):
        super().__init__()
        self.diagnostics = diagnostics

    def filter(self, record):
        if record.exc_info and str(record.exc_info[1]) == "vector index generation is stale":
            self.diagnostics.append({"logger": record.name, "message": record.getMessage(),
                                     "reason": str(record.exc_info[1])})
            return False
        return True


class Workflow:
    def __init__(self, report, client, sessions, settings):
        self.report = report
        self.client = client
        self.sessions = sessions
        self.settings = settings
        self.auth = {}

    async def request(self, name, method, path, status=200, *, admin=False, **kwargs):
        start = perf_counter()
        record = {"method": method, "path": path, "admin": admin, "expected_http_status": status}
        self.report["http"][name] = record
        if path == "/api/auth/login":
            record["input"] = "ephemeral fixture credential; omitted"
        elif "json" in kwargs:
            record["input"] = kwargs["json"]
        elif "content" in kwargs:
            record["input"] = {"sha256": sha256(kwargs["content"]).hexdigest(), "params": kwargs["params"]}
        headers = {**kwargs.pop("headers", {}), **(self.auth if admin else {})}
        try:
            response = await asyncio.wait_for(
                self.client.request(method, path, headers=headers, **kwargs), timeout=25,
            )
        finally:
            record["elapsed_ms"] = elapsed(start)
        record["status"] = response.status_code
        media_type = response.headers.get("content-type", "").split(";")[0]
        record["media_type"] = media_type
        if media_type == "text/event-stream":
            try:
                body = parse_sse(response.text)
            except ValueError:
                record["response"] = response.text
                raise
        elif media_type == "application/json":
            body = response.json()
        else:
            body = response.text
        record["response"] = (
            {"token_type": body.get("token_type")} if path == "/api/auth/login" and status == response.status_code
            else body
        )
        check(self.report, f"{name}: HTTP {status}", record["status"] == status)
        return body

    async def chat(self, name, query, *, path=CHAT, error_code=None, **fields):
        from sqlalchemy import select

        from app.models.dynamic_evolution import EvolutionSample

        events = await self.request(name, "POST", path, admin=path != CHAT, json={
            "query": query, "session_id": f"rc-{name}", "text_only": True, **fields,
        })
        result = {
            "context": None, "done": None, "error": None, "sources": [],
            "text": "", "retrieval_runtime": None,
        }
        self.report["chat"][name] = result
        for event in events:
            kind, data = event["type"], event["data"]
            if kind in ("context", "done", "error"):
                result[kind] = data
            elif kind == "sources":
                result["sources"].extend(data["docs"])
            elif kind == "text":
                result["text"] += data["text"]
        if error_code:
            check(self.report, f"{name}: explicit {error_code} with no answer, sources or completion",
                  bool(events) and events[-1]["type"] == "error" and result["error"].get("code") == error_code
                  and result["done"] is None and not result["sources"] and not result["text"])
            return result
        check(self.report, f"{name}: completed SSE and persisted chat log ID",
              bool(events) and events[-1]["type"] == "done" and result["error"] is None
              and result["done"]["chat_log_id"] is not None)
        # Read only the runtime receipt emitted by the production pipeline.
        # The DynEvo evaluation and its policies are outside this probe.
        async with self.sessions() as session:
            sample = await session.scalar(select(EvolutionSample).where(
                EvolutionSample.chat_log_id == result["done"]["chat_log_id"],
            ))
            check(self.report, f"{name}: production chat runtime recorded", sample is not None)
            result["retrieval_runtime"] = json.loads(sample.retrieval_runtime_json)
            result["normalized_query"] = sample.normalized_query
        return result

    async def entry(self, name, entry_id):
        from app.models.knowledge import KnowledgeEntry
        from app.models.knowledge_generation import KnowledgeGeneration
        from app.models.knowledge_workspace import KnowledgeState

        async with self.sessions() as session:
            entry = await session.get(KnowledgeEntry, entry_id)
            generation = await session.get(KnowledgeGeneration, 1)
            epoch = await session.get(KnowledgeState, 1)
            result = {
                "id": entry.id, "draft_revision_id": entry.draft_revision_id,
                "published_revision_id": entry.published_revision_id, "lock_version": entry.lock_version,
                "withdrawn_at": entry.withdrawn_at.isoformat() if entry.withdrawn_at else None,
                "generation": generation.generation, "indexed_generation": generation.indexed_generation,
                "knowledge_epoch": epoch.epoch,
            }
        self.report["entry_snapshots"][name] = result
        return result

    async def draft(self, name, title, content, spot_code):
        return await self.request(name, "POST", f"{KNOWLEDGE}/", 201, admin=True, json={
            "title": title, "category": "景点信息", "content": content,
            "source": f"合成图册 / {spot_code}", "metadata_json": json.dumps({"attraction_id": spot_code}),
        })

    async def publish(self, name, draft):
        from sqlalchemy import select

        from app.api.chat import get_cached_embedder, get_cached_vector_store
        from app.models.knowledge_chunk import KnowledgeChunk
        from app.models.knowledge_workspace import VectorPublicationIntent
        from app.services.knowledge.publication import KnowledgePublicationService

        queued = await self.request(f"{name}_enqueue", "POST", PUBLICATIONS, 202, admin=True, json={
            "idempotency_key": f"rc-{name}",
            "items": [{"entry_id": draft["id"], "revision_id": draft["draft_revision_id"],
                       "expected_version": draft["lock_version"]}],
        })
        check(self.report, f"{name}: queued before worker call", queued["state"] == "queued")
        start = perf_counter()
        worker = {"job_id": queued["id"], "entry_id": draft["id"], "revision_id": draft["draft_revision_id"]}
        self.report["publication_worker"][name] = worker
        try:
            embedder = get_cached_embedder(self.settings.embedding_model_name, str(self.settings.model_cache_root))
            vector_store = get_cached_vector_store(str(self.settings.chroma_persist_root), self.settings.rag_collection_name)
            async with self.sessions() as session:
                service = KnowledgePublicationService(session, embedder, vector_store)
                worker["claimed"] = await asyncio.wait_for(service.run_publication(queued["id"]), timeout=25)
        finally:
            worker["elapsed_ms"] = elapsed(start)
        finished = await self.request(f"{name}_job", "GET", PUBLICATIONS + queued["id"], admin=True)
        check(self.report, f"{name}: worker succeeded", worker["claimed"] and finished["state"] == "succeeded"
              and finished["error"] is None)
        published = await self.entry(name, draft["id"])
        check(self.report, f"{name}: published pointer moved", published["published_revision_id"] == draft["draft_revision_id"]
              and published["draft_revision_id"] is None)
        async with self.sessions() as session:
            chunks = (await session.scalars(select(KnowledgeChunk).where(
                KnowledgeChunk.revision_id == draft["draft_revision_id"],
            ).order_by(KnowledgeChunk.chunk_index))).all()
            intent = await session.scalar(select(VectorPublicationIntent).where(VectorPublicationIntent.job_id == queued["id"]))
            worker["chunks"] = [{"chunk_id": chunk.chunk_id, "entry_id": chunk.source_entry_id,
                                 "revision_id": chunk.revision_id, "content": chunk.content} for chunk in chunks]
            worker["vector_intent"] = {"id": intent.id, "state": intent.state, "chunk_ids": json.loads(intent.chunk_ids_json)}
        check(self.report, f"{name}: persisted chunks match the committed publication intent",
              bool(chunks) and intent.state == "committed"
              and {chunk.chunk_id for chunk in chunks} == set(worker["vector_intent"]["chunk_ids"]))
        return published

    async def visibility(self, phase, subject_id, control, revision_id=None, content=None):
        entry = await self.entry(phase, subject_id)
        catalog = await self.request(f"{phase}_catalog", "GET", CATALOG)
        chat = await self.chat(phase, VISIBILITY_QUERY)
        actual_catalog = {item["spot_code"]: item["published_revision_id"] for item in catalog["items"]}
        actual_sources = {item["entry_id"]: (item["revision_id"], item["snippet"]) for item in chat["sources"]}
        expected_catalog = {OTHER_SPOT: control["published_revision_id"]}
        expected_sources = {control["id"]: (control["published_revision_id"], CONTROL)}
        if revision_id:
            expected_catalog[SPOT] = revision_id
            expected_sources[subject_id] = (revision_id, content)
        check(self.report, f"{phase}: pointer and catalog match expected visible revisions",
              entry["published_revision_id"] == revision_id and actual_catalog == expected_catalog)
        check(self.report, f"{phase}: repository retrieval matches expected revisions and snippets",
              chat["retrieval_runtime"]["path"] == "repository" and actual_sources == expected_sources)
        for marker in (V1, V2):
            check(self.report, f"{phase}: answer includes {marker} only when published", (marker in chat["text"]) == (marker == content))

    async def vision(self, current, stale_revision):
        image_path = BACKEND / "app/tests/fixtures/images/tiny.png"
        image = image_path.read_bytes()
        self.report["inputs"]["image"] = {"path": str(image_path.relative_to(ROOT)), "size_bytes": len(image),
                                           "sha256": sha256(image).hexdigest()}
        hints = await self.request("vision_analyze", "POST", "/api/vision/analyze", content=image,
                                   params={"filename": "rc-fixture.png", "question": VISION_QUERY},
                                   headers={"Content-Type": "image/png"})
        catalog = await self.request("vision_fixed_catalog", "GET", CATALOG)
        item = next(item for item in catalog["items"] if item["spot_code"] == SPOT)
        confirmed = {key: item[key] for key in ("site_id", "spot_code", "published_revision_id")}
        check(self.report, "vision: confirmation uses the catalog's current revision",
              confirmed["published_revision_id"] == current["published_revision_id"] != stale_revision)
        absent = await self.chat("vision_absent", VISION_QUERY, vision_context=hints)
        good = await self.chat("vision_current", VISION_QUERY, vision_context={**hints, "confirmation": confirmed})
        await self.chat("vision_stale", VISION_QUERY, error_code="vision_confirmation_stale",
                        vision_context={**hints, "confirmation": {**confirmed, "published_revision_id": stale_revision}})
        last_catalog = await self.request("vision_catalog_after", "GET", CATALOG)
        check(self.report, "vision: published corpus stayed fixed", catalog == last_catalog)
        check(self.report, "vision: image hint alone leaves the selection unconfirmed and yields no sources",
              "vision_scope_unconfirmed" in absent["context"]["warnings"] and not absent["sources"]
              and absent["context"]["selection"]["attraction_id"] is None
              and not absent["retrieval_runtime"].get("retrieval_executed")
              and absent["done"]["hit_level"] == "rag_insufficient" and "请先确认" in absent["text"])
        check(self.report, "vision: confirmed selection retrieves only the confirmed current record",
              good["context"]["selection"]["attraction_id"] == current["id"]
              and good["context"]["resolution_source"] == "selection"
              and good["retrieval_runtime"]["path"] == "repository"
              and [(item["entry_id"], item["revision_id"], item["snippet"]) for item in good["sources"]]
              == [(current["id"], current["published_revision_id"], V2)] and V2 in good["text"])

    async def guide_loop(self, control):
        from app.models.guide_loop import GuideLoopCase, GuideLoopPointer, GuideLoopRevision

        observation = {
            "event_id": "rc-event-1", "session_key": "rc-observer-a", "cluster_id": "rc-guide-copper",
            "text": GUIDE_QUERY, "poi_id": OTHER_SPOT, "target_id": "copper-emblem", "origin": "synthetic",
            "evidence_ids": ["rc-copper-legend"], "result_code": "unanswered", "category": "retrieval_gap",
            "replay_id": "rc-observation-replay-1",
        }
        selection = {"mode": "attraction", "attraction_id": control["id"]}
        before = await self.chat("guide_baseline", GUIDE_QUERY, selection=selection)
        check(self.report, "GuideLoop: before publication visitor takes the ordinary repository path",
              before["context"]["guide_loop"]["decision"] == "pass" and GUIDE_ANSWER not in before["text"]
              and before["retrieval_runtime"]["path"] == "repository")
        first = await self.request("guide_observation", "POST", f"{GUIDE}/observations", 201, admin=True, json=observation)
        duplicate = await self.request("guide_duplicate", "POST", f"{GUIDE}/observations", admin=True, json=observation)
        followup = {**observation, "event_id": "rc-event-2", "session_key": "rc-observer-b", "replay_id": "rc-observation-replay-2"}
        await self.request("guide_observation_2", "POST", f"{GUIDE}/observations", 201, admin=True, json=followup)
        cross_poi = await self.request("guide_cross_poi", "POST", f"{GUIDE}/observations", 409, admin=True,
                                       json={**followup, "event_id": "rc-event-3", "poi_id": SPOT})
        cases = await self.request("guide_open_cases", "GET", f"{GUIDE}/cases", admin=True)
        case = next(case for case in cases if case["cluster_id"] == first["cluster_id"])
        check(self.report, "GuideLoop: duplicate does not inflate demand and cross-POI refused",
              duplicate["duplicate"] and case["observation_count"] == case["distinct_session_count"] == 2
              and "poi_conflict" in cross_poi["detail"])
        path = f"{GUIDE}/cases/{case['cluster_id']}"
        draft_payload = {
            "base_revision": "0", "action": "add_alias", "poi_id": OTHER_SPOT, "target_id": "copper-emblem",
            "alias": GUIDE_QUERY, "answer": GUIDE_ANSWER, "effective_from": "2020-01-01T00:00:00Z",
            "evidence": {"evidence_id": "rc-copper-legend", "source_ref": f"合成图册 / {OTHER_SPOT}"},
            "knowledge_entry_id": control["id"], "knowledge_revision_id": control["published_revision_id"],
        }
        draft = await self.request("guide_draft", "POST", f"{path}/draft", admin=True, json=draft_payload)
        publish = {"draft_id": draft["draft_id"], "base_revision": "0", "source_reviewed": True}
        unverified = await self.request("guide_publish_unverified", "POST", f"{path}/publish", 409, admin=True, json=publish)
        verified = await self.request("guide_verify", "POST", f"{path}/verify", admin=True, json={"draft_id": draft["draft_id"]})
        check(self.report, "GuideLoop: verification is scoped to the draft and is not a fact-check",
              verified["passed"] and verified["draft_hash"] == draft["draft_hash"] and verified["fact_checked"] is False)
        unreviewed = await self.request("guide_publish_unreviewed", "POST", f"{path}/publish", 409, admin=True,
                                        json={**publish, "source_reviewed": False})
        stale = await self.request("guide_publish_stale_base", "POST", f"{path}/publish", 409, admin=True,
                                   json={**publish, "base_revision": "rc-old-guide-revision"})
        check(self.report, "GuideLoop: rejects missing verification, missing review, and stale base for the intended reasons",
              unverified["detail"] == "draft has no passing server verification"
              and unreviewed["detail"] == "source review attestation is required"
              and stale["detail"] == "base revision is stale")
        revision = await self.request("guide_publish", "POST", f"{path}/publish", admin=True, json=publish)
        pilot = {"poi_id": OTHER_SPOT}
        await self.request("guide_visitor_replay_denied", "POST", CHAT, 403,
                           json={"query": GUIDE_QUERY, "session_id": "rc-visitor-replay", "text_only": True, "guide_loop": pilot})
        pending = await self.chat("guide_pending", GUIDE_QUERY, selection=selection)
        self.guide_decision("guide_pending", pending, "unavailable")
        replay = await self.chat("guide_replay", GUIDE_QUERY, path=f"{GUIDE}/replay", guide_loop=pilot)
        self.guide_decision("guide_replay", replay, "answer", revision["revision_id"])
        await self.confirm_guide("guide_live_confirmation", replay, case["cluster_id"])
        visitor = await self.chat("guide_visitor_confirmed", GUIDE_QUERY, selection=selection)
        self.guide_decision("guide_visitor_confirmed", visitor, "answer", revision["revision_id"])
        withdraw_payload = {**draft_payload, "action": "withdraw", "base_revision": revision["revision_id"], "answer": None}
        draft = await self.request("guide_withdraw_draft", "POST", f"{path}/draft", admin=True, json=withdraw_payload)
        verified = await self.request("guide_withdraw_verify", "POST", f"{path}/verify", admin=True, json={"draft_id": draft["draft_id"]})
        check(self.report, "GuideLoop: withdrawal draft verified", verified["passed"])
        tombstone = await self.request("guide_withdraw_publish", "POST", f"{path}/publish", admin=True, json={
            "draft_id": draft["draft_id"], "base_revision": revision["revision_id"], "source_reviewed": True,
        })
        check(self.report, "GuideLoop: withdrawal creates a new revision pointing back to its base",
              tombstone["action"] == "withdraw" and tombstone["revision_id"] != revision["revision_id"]
              and tombstone["base_revision"] == revision["revision_id"])
        replay = await self.chat("guide_withdraw_replay", GUIDE_QUERY, path=f"{GUIDE}/replay", guide_loop=pilot)
        self.guide_decision("guide_withdraw_replay", replay, "unavailable", tombstone["revision_id"])
        await self.confirm_guide("guide_withdraw_confirmation", replay, case["cluster_id"])
        visitor = await self.chat("guide_visitor_withdrawn", GUIDE_QUERY, selection=selection)
        self.guide_decision("guide_visitor_withdrawn", visitor, "unavailable")
        cases = await self.request("guide_final_cases", "GET", f"{GUIDE}/cases", admin=True)
        check(self.report, "GuideLoop: closed case leaves the active case list",
              not any(case["cluster_id"] == first["cluster_id"] for case in cases))
        async with self.sessions() as session:
            case = await session.get(GuideLoopCase, first["cluster_id"])
            pointer = await session.get(GuideLoopPointer, f"{OTHER_SPOT}:copper-emblem")
            original = await session.get(GuideLoopRevision, revision["revision_id"])
            withdrawn = await session.get(GuideLoopRevision, tombstone["revision_id"])
            final = {
                "case_id": case.cluster_id, "case_status": case.status, "scope_key": pointer.scope_key,
                "active_revision_id": pointer.revision_id, "previous_revision_id": original.revision_id,
                "tombstone_status": withdrawn.status, "tombstone_base_revision_id": withdrawn.base_revision,
                "knowledge_entry_id": withdrawn.knowledge_entry_id,
                "knowledge_revision_id": withdrawn.knowledge_revision_id,
            }
        self.report["guide_final_state"] = final
        check(self.report, "GuideLoop: closed case retains the old audit revision and points to the tombstone",
              final["case_status"] == "closed" and final["active_revision_id"] == tombstone["revision_id"]
              and final["tombstone_status"] == "withdrawn"
              and final["tombstone_base_revision_id"] == final["previous_revision_id"]
              and final["knowledge_revision_id"] == control["published_revision_id"])

    def guide_decision(self, name, result, decision, revision=None):
        context = result["context"]["guide_loop"]
        check(self.report, f"{name}: {decision} and expected text/revision",
              context["decision"] == decision and context["revision_id"] == revision
              and result["done"]["hit_level"] == f"guide_loop_{decision}"
              and (GUIDE_ANSWER in result["text"]) == (decision == "answer"))
        if decision == "answer":
            check(self.report, f"{name}: source from the approved synthetic record",
                  [source["evidence_id"] for source in result["sources"]] == ["rc-copper-legend"])

    async def confirm_guide(self, name, replay, case_id):
        from app.models.guide_loop import GuideLoopCheck

        replay_context = replay["context"]["guide_loop"]
        check_id = replay_context["check_id"]
        async with self.sessions() as session:
            receipt = await session.get(GuideLoopCheck, check_id)
            persisted = {"check_id": receipt.check_id, "case_id": receipt.case_id, "revision_id": receipt.revision_id,
                         "decision": receipt.decision, "passed": receipt.passed, "operator_passed": receipt.operator_passed}
        self.report["guide_replay_receipts"][name] = persisted
        check(self.report, f"{name}: replay persisted a passing check awaiting confirmation",
              persisted["case_id"] == case_id and persisted["revision_id"] == replay_context["revision_id"]
              and persisted["decision"] == replay_context["decision"] and persisted["passed"]
              and persisted["operator_passed"] is None)
        result = await self.request(name, "POST", f"{GUIDE}/confirm-live", admin=True, json={"check_id": check_id, "passed": True})
        check(self.report, f"{name}: operator check closes the case",
              result["case_id"] == case_id and result["status"] == "closed" and result["operator_passed"] is True)


async def run_workflow(report, db_url):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import text
    from sqlalchemy.engine import make_url

    from app.api import vision
    from app.api.router import api_router
    from app.core.config import get_settings
    from app.core.exceptions import register_exception_handlers
    from app.db.session import AsyncSessionLocal, engine
    from app.services.vision.base import BaseVisionService, VisionResult

    class SyntheticImageHints(BaseVisionService):
        async def analyze(self, content, *, filename=None, mime_type=None, prompt=None):
            check(report, "vision fixture: validated image reached model boundary",
                  sha256(content).hexdigest() == report["inputs"]["image"]["sha256"]
                  and mime_type == "image/png" and filename == "rc-fixture.png" and prompt == VISION_QUERY)
            return VisionResult(
                scene_summary="合成图像提示：亭与廊，仅用于流程测试", candidate_attractions=(TITLE, OTHER_TITLE),
                visual_tags=("合成青釉",), query_hints=("模拟西庭",), confidence=0.85, provider="synthetic-image-hints",
            )

    settings = get_settings()
    check(report, "all application database sessions use the private test URL",
          settings.database_url == db_url and engine.url == make_url(db_url))
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(api_router)
    app.dependency_overrides[vision.get_vision_service] = SyntheticImageHints
    chat_logger = logging.getLogger("app.api.chat")
    fallback_filter = RepositoryFallbackLog(report["runtime_diagnostics"])
    chat_logger.addFilter(fallback_filter)
    try:
        async with AsyncSessionLocal() as session:
            row = (await session.execute(text(
                "SELECT current_database() AS database, inet_server_addr() AS tcp_address, "
                "current_setting('server_version') AS version, current_setting('listen_addresses') AS listen_addresses, "
                "current_setting('unix_socket_directories') AS socket_directory"
            ))).mappings().one()
            report["environment"]["database_connection"] = dict(row)
            check(report, "PostgreSQL session is connected over the private Unix socket",
                  row["database"] == "guide_test_workflow" and row["tcp_address"] is None
                  and row["listen_addresses"] == "" and row["socket_directory"] == engine.url.query["host"])
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://workflow.invalid") as client:
            workflow = Workflow(report, client, AsyncSessionLocal, settings)
            login = await workflow.request("login", "POST", "/api/auth/login", json={"password": settings.admin_password})
            workflow.auth["Authorization"] = f"Bearer {login['token']}"
            control_draft = await workflow.draft("control_draft", OTHER_TITLE, CONTROL, OTHER_SPOT)
            control = await workflow.publish("publish_control", control_draft)
            subject = await workflow.draft("subject_draft_v1", TITLE, V1, SPOT)
            await workflow.visibility("draft_only", subject["id"], control)
            v1 = await workflow.publish("publish_v1", subject)
            await workflow.visibility("published_v1", subject["id"], control, v1["published_revision_id"], V1)
            draft_v2 = await workflow.request("subject_draft_v2", "PUT", f"{KNOWLEDGE}/{subject['id']}", admin=True,
                                              json={"content": V2, "expected_version": v1["lock_version"]})
            await workflow.visibility("draft_v2", subject["id"], control, v1["published_revision_id"], V1)
            v2 = await workflow.publish("publish_v2", draft_v2)
            await workflow.visibility("published_v2", subject["id"], control, v2["published_revision_id"], V2)
            await workflow.vision(v2, v1["published_revision_id"])
            await workflow.request("withdraw_subject", "DELETE", f"{KNOWLEDGE}/{subject['id']}", admin=True)
            await workflow.visibility("withdrawn", subject["id"], control)
            check(report, "withdrawn: database withdrawal timestamp set", report["entry_snapshots"]["withdrawn"]["withdrawn_at"] is not None)
            await workflow.guide_loop(control)
    finally:
        chat_logger.removeFilter(fallback_filter)
        await engine.dispose()


def run_postgres(report, pg_bin, scratch, socket, port, db_url):
    db_dir = scratch / "pg"
    run_command(report, [pg_bin / "initdb", "-D", db_dir, "-U", "workflow", "-A", "trust", "--no-locale", "-E", "UTF8"], scratch)
    try:
        # pg_ctl passes -o to a shell; the empty setting must survive that layer.
        options = f"-c listen_addresses='' -k {shlex.quote(str(socket))} -p {port} -c unix_socket_permissions=0700"
        run_command(report, [pg_bin / "pg_ctl", "-D", db_dir, "-l", scratch / "postgres.log", "-o", options,
                             "-w", "-t", "15", "start"], scratch, timeout=20)
        run_command(report, [pg_bin / "createdb", "-h", socket, "-p", port, "-U", "workflow", "guide_test_workflow"], scratch)
        run_command(report, [sys.executable, "-m", "app.cli.deployment", "migrate"], scratch)
        report["environment"]["alembic_head"] = run_command(
            report, [sys.executable, "-m", "app.cli.deployment", "check-schema"], scratch,
        )
        asyncio.run(run_workflow(report, db_url))
    finally:
        try:
            if (db_dir / "postmaster.pid").exists():
                run_command(report, [pg_bin / "pg_ctl", "-D", db_dir, "-m", "fast", "-w", "-t", "15", "stop"],
                            scratch, timeout=20)
        except Exception:
            report["failures"].append({"stage": "postgres_cleanup", "traceback": traceback.format_exc()})
        report["environment"]["private_postgres_stopped"] = not (db_dir / "postmaster.pid").exists()


def isolated_run(args, report, scratch):
    # Export only experiment settings. No developer .env or remote provider
    # keys are inherited; work from a new directory even for deployment CLI.
    home = scratch / "home"
    home.mkdir(mode=0o700)
    socket = scratch / "s"
    socket.mkdir(mode=0o700)
    port = "55439"
    db_url = "postgresql+asyncpg://workflow@/guide_test_workflow?" + urlencode({"host": str(socket), "port": port})
    overlay = args.python_overlay
    old_cwd = Path.cwd()
    clean_env = {
        "PATH": f"{args.pg_bin}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home), "TMPDIR": str(scratch),
        "LANG": "en_US.UTF-8", "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(str(path) for path in (BACKEND, overlay) if path is not None),
        "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "ANONYMIZED_TELEMETRY": "False",
        "DATABASE_URL": db_url, "APP_ENV": "test", "SITE_ID": "rc-synthetic-site",
        "ADMIN_PASSWORD": uuid4().hex, "ADMIN_TOKEN_SECRET": uuid4().hex,
        "LLM_PROVIDER": "stub", "VISION_PROVIDER": "stub", "ASR_PROVIDER": "stub", "TTS_PROVIDER": "stub",
        "GUIDE_LOOP_PILOT_ENABLED": "true", "GUIDE_LOOP_VISITOR_ENABLED": "true", "GUIDEMATCH_ENABLED": "false",
        "ENABLE_SAMPLE_DATA": "false", "SERVE_FRONTEND": "false", "EMBEDDING_MODEL_NAME": "simple-dev-embedder",
        "PROCESSED_DATA_DIR": str(scratch / "processed"), "FAQ_DATA_PATH": str(scratch / "faq.json"),
        "CHROMA_PERSIST_DIR": str(scratch / "chroma"), "MODEL_CACHE_DIR": str(scratch / "models"),
        "ASR_UPLOAD_DIR": str(scratch / "asr"), "KNOWLEDGE_UPLOAD_DIR": str(scratch / "knowledge"),
        "UI_ASSET_UPLOAD_DIR": str(scratch / "ui"), "UI_ASSET_MANIFEST_PATH": str(scratch / "ui.json"),
    }
    report["environment"]["isolated_settings"] = {key: value for key, value in clean_env.items() if not key.startswith("ADMIN_")}
    environment = report["environment"]
    # This is a CLI process, so clearing the process environment also protects
    # production globals initialized by app imports later in the run.
    os.environ.clear()
    os.environ.update(clean_env)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(BACKEND))
    if overlay:
        sys.path.insert(1, str(overlay))
    os.chdir(scratch)
    try:
        environment["packages"] = {package: version(package) for package in (
            "fastapi", "starlette", "httpx", "sqlalchemy", "asyncpg", "psycopg", "psycopg-binary",
            "alembic", "chromadb", "pydantic", "pytest", "aiosqlite",
        )}
        try:
            environment["postgres"] = run_command(report, [args.pg_bin / "postgres", "--version"], scratch)
            run_postgres(report, args.pg_bin, scratch, socket, port, db_url)
        except Exception:
            report["failures"].append({"stage": "workflow", "traceback": traceback.format_exc()})
            log = scratch / "postgres.log"
            if log.is_file():
                report["postgres_log_tail"] = log.read_text(errors="replace")[-8000:]
        try:
            database = f"sqlite+aiosqlite:///{scratch / 'tracked-tests.db'}"
            environment["tracked_tests_database_url"] = database
            run_command(report, [sys.executable, "-m", "pytest", *(BACKEND / "app/tests" / name for name in TRACKED_TESTS),
                                 "-q", "-rs", "-p", "no:cacheprovider"], scratch, timeout=150,
                        env_overrides={"DATABASE_URL": database})
        except Exception:
            report["failures"].append({"stage": "tracked_tests", "traceback": traceback.format_exc()})
    finally:
        os.chdir(old_cwd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, required=True, help="PostgreSQL binary directory")
    parser.add_argument("--temp-root", type=Path, required=True, help="parent directory for disposable state")
    parser.add_argument("--python-overlay", type=Path, help="optional read-only dependency directory")
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("workflow-fixture.json"))
    parser.add_argument("--previous-report", action="append", type=Path, default=[],
                        help="include failure records from an earlier probe attempt")
    args = parser.parse_args()
    args.pg_bin = args.pg_bin.absolute()
    args.output = args.output.absolute()
    if args.python_overlay:
        args.python_overlay = args.python_overlay.resolve(strict=True)
    logging.basicConfig(level=logging.WARNING)
    report = {
        "schema_version": 1, "base": BASE, "started_at": datetime.now(UTC).isoformat(),
        "environment": {"platform": platform.platform(), "python": sys.version, "executable": sys.executable,
                        "launch_argv": sys.orig_argv, "launch_cwd": str(Path.cwd()),
                        "launch_wrapper": os.environ.get("WORKFLOW_LAUNCH_WRAPPER")},
        "design": {
            "knowledge_visibility": "Five ordered publication states; same visitor query and fixed published control.",
            "vision_confirmation": "Same image hints, generic location question and corpus; only confirmation varies.",
            "guide_loop": "Same visitor query and selection through approval, admin replay, operator check and tombstone.",
            "data": "Fabricated non-personal records. One deterministic run per arm; no random sampling.",
            "timings": "HTTP elapsed is buffered in-process ASGI request/response time, not network or time to first token.",
        },
        "limitations": [
            "Mounted production routers and real chat.build_pipeline, without application lifespan, browser or reverse proxy.",
            "Publication calls one production job directly; worker polling, concurrent traffic and crash recovery are not measured.",
            "Publication uses simple-dev-embedder and a real private Chroma store; visitor evidence is repository-backed. No vector hits or ranking quality were measured.",
            "Vision replaces only the model service with fixed synthetic hints; LLM uses the built-in stub fallback. No provider, OCR, appearance recognition or generated-answer accuracy was measured.",
            "GuideLoop uses exact alias routing in a test-only pilot. Source review and operator acceptance are scripted against the fabricated fixture; verification does not fact-check. Withdrawal is a new tombstone revision.",
            "Context7 documentation was unavailable due to quota; commands follow the repository's PostgreSQL acceptance procedure.",
        ],
        "inputs": {}, "commands": [], "checks": [], "failures": [], "previous_attempts": [], "runtime_diagnostics": [],
        "http": {}, "chat": {}, "entry_snapshots": {}, "publication_worker": {}, "guide_replay_receipts": {},
    }
    start = perf_counter()
    try:
        report["head"] = run_command(report, ["git", "rev-parse", "HEAD"], ROOT)
        report["tracked_status"] = run_command(report, ["git", "status", "--porcelain", "-uno"], ROOT)
        report["runner_sha256"] = sha256(Path(__file__).read_bytes()).hexdigest()
        for path in args.previous_report:
            prior = json.loads(path.read_text(encoding="utf-8"))
            report["previous_attempts"].append({
                "started_at": prior["started_at"], "head": prior["head"], "runner_sha256": prior["runner_sha256"],
                "status": prior["status"], "failures": prior["failures"],
                "launch_argv": prior["environment"]["launch_argv"],
                "last_checks": prior["checks"][-4:],
                "private_postgres_stopped": prior["environment"].get("private_postgres_stopped"),
            })
        scratch = Path(tempfile.mkdtemp(prefix="wf-", dir=args.temp_root.resolve(strict=True)))
        try:
            isolated_run(args, report, scratch)
        finally:
            if (scratch / "pg/postmaster.pid").exists():
                report["environment"]["retained_scratch"] = str(scratch)
            else:
                shutil.rmtree(scratch)
    except Exception:
        report["failures"].append({"stage": "setup", "traceback": traceback.format_exc()})
    report["elapsed_ms"] = elapsed(start)
    report["finished_at"] = datetime.now(UTC).isoformat()
    report["status"] = "failed" if report["failures"] else "passed"
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{report['status']}: {len(report['checks'])} checks recorded; {args.output}")
    return int(bool(report["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
