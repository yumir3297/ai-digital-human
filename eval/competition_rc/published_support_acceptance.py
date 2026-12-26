"""Observe production chat and version-bound reviews on independent synthetic publications."""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
import logging
from pathlib import Path
import platform
import re
import subprocess
from unittest.mock import patch

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api import chat as chat_api
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session_factory
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision, KnowledgeState, RevisionSubjectLink, SourceDocument
from app.services.knowledge.claim_review import visible_claim_reviews
from app.services.knowledge.publication import KnowledgePublicationService
from app.services.qa import pipeline as qa
from app.services.rag.embedder import SimpleEmbedder
from app.services.rag.retriever import RepositoryBackedRAGService
from app.tests.async_db import open_test_session
from app.tests.test_knowledge_publication import FakeVectorStore
from eval.competition_rc.claim_review_demo import RecordingStub, _review_fixture, _stage_revision
from eval.competition_rc.structured_support_probe import Need
from eval.competition_rc.workflow import RepositoryFallbackLog, parse_sse

FIXTURE = Path(__file__).with_name("published_support_fixture.json")
WEEKDAYS = frozenset({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"})


async def publish(session, service, spec, label, *, stage):
    revision_data = spec["revisions"][0]
    entry = await session.get(KnowledgeEntry, spec["id"])
    revision = f"published-{entry.id}-{label}"
    base = entry.published_revision_id
    # Each synthetic revision is a literal snapshot of the fixture's text.
    text = revision_data["text"]
    block = await _stage_revision(session, entry, revision, text, reuse_source_from=base, extra_text="")
    draft = await session.get(KnowledgeRevision, revision)
    draft.base_revision_id = base
    if spec["id"] != spec["subject_id"]:
        session.add(RevisionSubjectLink(id=f"link-{revision}", revision_id=revision,
                                        subject_entry_id=spec["subject_id"]))
    await session.commit()
    for review in revision_data["reviews"]:
        await _review_fixture(session, revision, block, review["quote"],
                              Need(spec["subject_id"], "locker_location", (("day", review["day"]),)),
                              value=review["value"], decision="approved")
    job = await service.create_publication([
        {"entry_id": entry.id, "revision_id": revision, "expected_version": entry.lock_version},
    ], idempotency_key=revision)
    job_id = job.id
    completed = await service.run_publication(job_id)
    job = await service.get_publication(job_id)
    assert completed and job.state == "succeeded", (revision, job.state, job.error)
    await session.refresh(entry)
    assert entry.published_revision_id == revision
    return {"phase": stage, "entry_id": entry.id, "revision_id": revision, "state": job.state}


async def revisions_visible(session, revision):
    return [{"entry_id": row.entry_id, "revision_id": row.revision_id, "subject_id": row.subject_entry_id,
             "subject_revision_id": row.subject_revision_id, "quote": row.quote}
            for row in await visible_claim_reviews(session, revision_id=revision)]


async def ask(client, settings, query, case_id):
    build = chat_api.build_pipeline
    parse = qa.resolve_reviewed_fact
    parsed_requests = []
    recorders = []

    def record_parse(text, resolved, managed):
        result = parse(text, resolved, managed)
        parsed_requests.append({"query_unchanged": text == query,
                                "resolved_subject": resolved.selection.attraction_id,
                                "need": asdict(result) if isinstance(result, qa.ReviewedFactNeed) else None,
                                "decision": "complete" if isinstance(result, qa.ReviewedFactNeed) else
                                "clarify" if isinstance(result, str) else "unmanaged"})
        return result

    async def record_build(session, actual_settings, **kwargs):
        assert settings is actual_settings
        pipeline = await build(session, actual_settings, **kwargs)
        # Observe on the same repository retriever and generation stub used by the app.
        assert isinstance(pipeline.rag_service, RepositoryBackedRAGService)
        retrieve = pipeline.rag_service.retrieve
        calls = []

        async def record_retrieve(query, normalized_query=None, top_k=5, scope=None):
            docs = await retrieve(query, normalized_query=normalized_query, top_k=top_k, scope=scope)
            calls.append({"scope": asdict(scope) if scope else None,
                          "references": [[doc.entry_id, doc.revision_id] for doc in docs]})
            return docs

        stub = RecordingStub()
        recorders.append((calls, stub))
        pipeline.rag_service.retrieve = record_retrieve
        pipeline.stream_turn_factory.llm_service = stub
        return pipeline

    with patch.object(chat_api, "build_pipeline", record_build), patch.object(qa, "resolve_reviewed_fact", record_parse):
        response = await client.post("/api/chat/stream", json={"query": query, "session_id": case_id, "text_only": True})
    response.raise_for_status()
    events = parse_sse(response.text)
    assert events[-1]["type"] == "done" and not any(event["type"] == "error" for event in events), events
    assert len(parsed_requests) == len(recorders) == 1 and parsed_requests[0]["query_unchanged"]
    calls, stub = recorders[0]
    sources = [source for event in events if event["type"] == "sources" for source in event["data"]["docs"]]
    answer = "".join(event["data"]["text"] for event in events if event["type"] == "text")
    markers = re.findall(r"\[(证据\d+)\]", answer)
    citations = [next((source for source in sources if source["evidence_id"] == marker), None) for marker in markers]
    keys_match = markers == [source["evidence_id"] for source in sources]
    inputs_match = [(doc.entry_id, doc.revision_id, doc.content) for doc in stub.documents] == [
        (source["entry_id"], source["revision_id"], source["snippet"]) for source in sources]
    return {"parse": parsed_requests[0], "retrieval": calls,
            "sources": sources, "inputs": [asdict(doc) for doc in stub.documents], "generation_calls": stub.calls,
            "text": answer, "markers": markers, "bound_citations": citations, "aligned": keys_match and inputs_match,
            "events": events}


def passes(result, expected):
    if expected is None:
        return (result["events"][-1]["data"]["hit_level"] == "rag_insufficient"
                and not any(result[key] for key in ("sources", "inputs", "generation_calls", "markers")))
    entry_id, revision_id, quote = expected
    return (result["aligned"] and result["generation_calls"] == 1 and len(result["sources"]) == 1
            and (result["sources"][0]["entry_id"], result["sources"][0]["revision_id"],
                 result["sources"][0]["snippet"]) == (entry_id, revision_id, quote))


async def run(data, root):
    engine, session = await open_test_session(str(root / "publications.db"))
    logger = logging.getLogger("app.api.chat")
    diagnostics = []
    fallback = RepositoryFallbackLog(diagnostics)
    logger.addFilter(fallback)
    try:
        corpus = data["entries"]
        subjects = tuple(item["id"] for item in corpus if item["id"] == item["subject_id"])
        common = dict(_env_file=None, app_env="test", llm_provider="stub", tts_provider="stub",
                      embedding_model_name=SimpleEmbedder.model_name, model_cache_dir=str(root / "models"),
                      chroma_persist_dir=str(root / "vectors"), cache_ttl_seconds=0)
        arms = {"ordinary": Settings(**common), "reviewed": Settings(**common, reviewed_locker_location_entry_ids=subjects)}
        session.add_all([KnowledgeState(id=1), SourceDocument(id="demo-source", name="合成发布资料")])
        session.add_all(KnowledgeEntry(id=item["id"], title=item["title"], content="", source="合成发布资料",
                                       category="景点信息" if item["id"] in subjects else "便民服务") for item in corpus)
        await session.commit()
        service = KnowledgePublicationService(session, SimpleEmbedder(), FakeVectorStore())
        publications = []
        expected_by_quote = {}
        for item in sorted(corpus, key=lambda item: item["id"] != item["subject_id"]):
            revision = await publish(session, service, item, item["revisions"][0]["id"], stage="initial")
            publications.append(revision)
            receipts = await revisions_visible(session, revision["revision_id"])
            assert len(receipts) == len(item["revisions"][0]["reviews"])
            for row in receipts:
                assert row["quote"] not in expected_by_quote
                expected_by_quote[row["quote"]] = row
        initial_reviews = list(expected_by_quote.values())
        app = FastAPI()
        app.include_router(chat_api.router, prefix="/api/chat")
        sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
        app.dependency_overrides[get_db_session_factory] = lambda: sessions
        rows = []
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://published-support.invalid") as client:
            async def ask_arm(query, case_id, arm):
                settings = arms[arm]
                app.dependency_overrides[get_app_settings] = lambda: settings
                return await ask(client, settings, query, f"{case_id}-{arm}")

            for case in data["cases"]:
                quote = case["expected_quote"]
                review = expected_by_quote[quote] if quote else None
                expected = (review["entry_id"], review["revision_id"], quote) if review else None
                observed = {arm: await ask_arm(case["query"], case["id"], arm) for arm in arms}
                print(f'{case["id"]}: ' + ", ".join(f"{arm}={result['parse']['decision']}/{len(result['sources'])} sources"
                                                    for arm, result in observed.items()))
                rows.append({**case, **observed, "expected": expected,
                             "exact": {arm: passes(result, expected) for arm, result in observed.items()}})

            # Keep the linked publication fixed while the subject advances; then
            # explicitly renew the linked review for the new subject version.
            related_case, = [case for case in rows if case["expected"] and (
                expected_by_quote[case["expected_quote"]]["entry_id"] !=
                expected_by_quote[case["expected_quote"]]["subject_id"]
            )]
            quote = related_case["expected_quote"]
            old = expected_by_quote[quote]
            subject = next(item for item in corpus if item["id"] == old["subject_id"])
            notice = next(item for item in corpus if item["id"] == old["entry_id"])
            publications.append(await publish(session, service, subject, "v2", stage="new_subject_revision"))
            stale = await revisions_visible(session, old["revision_id"])
            after_subject = await ask_arm(related_case["query"], "new-subject", "reviewed")
            publications.append(await publish(session, service, notice, "v2", stage="renewed_related_review"))
            current_revision = publications[-1]["revision_id"]
            current = await revisions_visible(session, current_revision)
            after_notice = await ask_arm(related_case["query"], "new-notice", "reviewed")
            retired = await revisions_visible(session, old["revision_id"])
        binding_correct = (not stale and not retired and len(current) == 1
                           and current[0]["subject_revision_id"] == publications[-2]["revision_id"]
                           and current[0]["revision_id"] == current_revision and current[0]["quote"] == quote)
        version_checks = {"review_visibility_correct": binding_correct,
                          "stale_subject_review_visible": stale, "retired_review_visible": retired,
                          "renewed_reviews": current, "stale_turn": after_subject, "renewed_turn": after_notice,
                          "initial_turn_exact": related_case["exact"]["reviewed"],
                          "stale_candidate_retrieved": any(
                              [old["entry_id"], old["revision_id"]] in call["references"]
                              for call in after_subject["retrieval"]),
                          "stale_turn_blocked": passes(after_subject, None),
                          "renewed_turn_exact": passes(after_notice, (notice["id"], current_revision, quote))}
        summary = {arm: {"answerable_exact": sum(row["exact"][arm] for row in rows if row["expected"]),
                         "answerable_total": sum(bool(row["expected"]) for row in rows),
                         "unsupported_suppressed": sum(row["exact"][arm] for row in rows if not row["expected"]),
                         "unsupported_total": sum(not row["expected"] for row in rows),
                         "complete_parse": sum(row[arm]["parse"]["decision"] == "complete" for row in rows),
                         "alignment_failures": sum(not row[arm]["aligned"] for row in rows)} for arm in arms}
        passed = (all(row["exact"]["reviewed"] and row["reviewed"]["aligned"] for row in rows)
                  and binding_correct and version_checks["initial_turn_exact"] and version_checks["stale_candidate_retrieved"]
                  and version_checks["stale_turn_blocked"] and version_checks["renewed_turn_exact"])
        return {"cases": rows, "summary": summary, "publications": publications, "initial_reviews": initial_reviews,
                "fallback_diagnostics": diagnostics, "version_checks": version_checks, "production_sample_passed": passed}
    finally:
        logger.removeFilter(fallback)
        await session.close()
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=FIXTURE)
    parser.add_argument("--fixture-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve().parent
    if root.stat().st_mode & 0o077 or (root / "publications.db").exists():
        parser.error("use a fresh private output directory")
    fixture = args.fixture.read_bytes()
    if sha256(fixture).hexdigest() != args.fixture_sha256:
        parser.error("independent fixture SHA-256 mismatch")
    data = json.loads(fixture)
    for entry in data["entries"]:
        for revision in entry["revisions"]:
            if any(review["day"] not in WEEKDAYS for review in revision["reviews"]):
                parser.error(f"entry {entry['id']}: use lowercase English weekday values in review conditions")
    with args.output.open("x", encoding="utf-8") as output:
        args.output.chmod(0o600)
        result = asyncio.run(run(data, root))
        result.update(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                      fixture_sha256=args.fixture_sha256, runner_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                      protocol_sha256=sha256(FIXTURE.with_name("published_support_protocol.md").read_bytes()).hexdigest(),
                      platform=platform.platform(), python=platform.python_version())
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps({key: result[key] for key in ("summary", "production_sample_passed")}, indent=2))
    return 0 if result["production_sample_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
