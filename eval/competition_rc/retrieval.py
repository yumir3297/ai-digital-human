"""Paired offline retrieval on one published corpus; run with PYTHONPATH=backend."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import platform
import sqlite3
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import replace
from hashlib import file_digest, sha256
from importlib.metadata import version
from math import ceil
from pathlib import Path
from statistics import mean, median
from time import perf_counter_ns
from uuid import uuid4

from app.models.knowledge_workspace import KnowledgeState, RevisionSubjectLink
from app.repositories.knowledge_chunk import KnowledgeChunkRepository
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.schemas.chat import ConversationContext
from app.schemas.knowledge import KnowledgeCreate
from app.services.evolution.policy import normalize_runtime_rules
from app.services.knowledge.publication import KnowledgePublicationService
from app.services.knowledge.workspace import KnowledgeWorkspaceService
from app.services.rag.base import RetrievedDocument
from app.services.rag.bm25_reranker import tokenize_for_bm25
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.embedder import SentenceTransformerEmbedder, get_cached_embedder
from app.services.rag.index_publication import rebuild_managed_index
from app.tests.async_db import open_test_session
from rank_bm25 import BM25Okapi


ARMS = ("production_default", "pure_bm25", "production_candidate_5", "production_append_subject")
# Each arm occupies each position once and precedes each other arm once per case.
TRIAL_ORDERS = ((0, 1, 3, 2), (1, 2, 0, 3), (2, 3, 1, 0), (3, 0, 2, 1))
CUTOFFS = (1, 3, 5)


def load_fixture(path: Path):
    raw = path.read_bytes()
    fixture = json.loads(raw)
    documents, cases = fixture["documents"], fixture["cases"]
    for rows, fields in ((documents, ("id", "title", "content", "subject")),
                         (cases, ("id", "query", "stratum"))):
        if not rows or any(not isinstance(row[field], str) or not row[field].strip()
                           for row in rows for field in fields):
            raise ValueError(f"Every fixture row needs nonempty values for {fields}.")
        if len({row["id"] for row in rows}) != len(rows):
            raise ValueError("Fixture IDs must be unique within documents and within cases.")
    subjects = {doc["subject"] for doc in documents}
    document_ids = {doc["id"] for doc in documents}
    for case in cases:
        relevant = case["relevant"]
        if not isinstance(relevant, list) or any(not isinstance(doc_id, str) for doc_id in relevant):
            raise ValueError(f"Case {case['id']} needs a list of relevant document IDs.")
        if len(set(relevant)) != len(relevant) or not set(relevant) <= document_ids:
            raise ValueError(f"Case {case['id']} has duplicate or unknown relevant document IDs.")
        if case.get("subject") is not None and case["subject"] not in subjects:
            raise ValueError(f"Case {case['id']} has an unknown configured subject.")
    return documents, cases, sha256(raw).hexdigest()


async def publish_corpus(session, documents, embedder, store):
    # open_test_session creates the schema; seed the singleton that migrations normally insert.
    session.add(KnowledgeState(id=1))
    await session.commit()
    workspace = KnowledgeWorkspaceService(session)
    selections, by_entry, subject_entries = [], {}, {}
    for document in documents:
        entry, revision = await workspace.save_draft(None, KnowledgeCreate(
            title=document["title"], content=document["content"],
            category="景点信息", source="competition-rc synthetic fixture",
        ))
        selections.append({"entry_id": entry.id, "revision_id": revision.id,
                           "expected_version": entry.lock_version})
        by_entry[entry.id] = document
        subject_entries.setdefault(document["subject"], entry.id)

    # Use the first fixture entry for each subject as its scope anchor. Link the other
    # entries to it using the production revision relation; no extra documents are indexed.
    for selection in selections:
        entry_id = selection["entry_id"]
        anchor = subject_entries[by_entry[entry_id]["subject"]]
        if anchor != entry_id:
            session.add(RevisionSubjectLink(id=str(uuid4()), revision_id=selection["revision_id"],
                                            subject_entry_id=anchor))
    await session.commit()
    publisher = KnowledgePublicationService(session, embedder=embedder, vector_store=store)
    job = await publisher.create_publication(selections, idempotency_key="competition-rc-retrieval")
    if not await publisher.run_publication(job.id) or job.state != "succeeded":
        raise RuntimeError(f"Fixture publication did not succeed: {job.state}: {job.error}")
    return by_entry, subject_entries


class FullCorpusBM25:
    def __init__(self, documents: list[RetrievedDocument]) -> None:
        self.documents = documents
        corpus = [tokenize_for_bm25(document.content) for document in documents]
        self.tokens_by_chunk = [set(tokens) for tokens in corpus]
        self.index = BM25Okapi(corpus)

    def retrieve(self, normalized_query: str, top_k: int) -> list[RetrievedDocument]:
        tokens = tokenize_for_bm25(normalized_query)
        unique_tokens = set(tokens)
        # Rank the whole corpus using corpus-wide statistics. No-overlap chunks are
        # not lexical evidence; preserve published order on score ties.
        ranked = sorted(zip(self.index.get_scores(tokens), self.documents, self.tokens_by_chunk, strict=True),
                        key=lambda item: item[0], reverse=True)
        return [replace(doc, score=float(score)) for score, doc, chunk_tokens in ranked
                if unique_tokens & chunk_tokens][:top_k]


def score_trial(evidence, relevant):
    ids = [document["id"] for document in evidence]
    relevant_ids = set(relevant)
    hits = [doc_id for doc_id in dict.fromkeys(ids) if doc_id in relevant_ids]
    if not relevant_ids:
        return {"irrelevant_evidence_count": len(evidence), "returned_any_evidence": bool(evidence)}
    metrics = {"relevant_returned_ids": hits}
    for k in CUTOFFS:
        found = len(relevant_ids.intersection(ids[:k]))
        metrics[f"precision@{k}"] = found / k
        metrics[f"recall@{k}"] = found / len(relevant_ids)
        metrics[f"mrr@{k}"] = next((1 / rank for rank, doc_id in enumerate(ids[:k], 1)
                                    if doc_id in relevant_ids), 0.0)
    return metrics


def summarize(rows):
    result = {"answerable_cases": sum(bool(row["relevant"]) for row in rows)}
    result["no_answer_cases"] = len(rows) - result["answerable_cases"]
    for arm in ARMS:
        answerable, no_answer, elapsed = [], [], []
        for row in rows:
            trials = [trial for trial in row["trials"] if trial["arm"] == arm]
            bucket = answerable if row["relevant"] else no_answer
            bucket.append([trial["metrics"] for trial in trials])
            elapsed.extend(trial["elapsed_ns"] for trial in trials)
        arm_summary = {
            "timed_trials": len(elapsed), "median_ns": median(elapsed),
            "p95_ns": sorted(elapsed)[ceil(0.95 * len(elapsed)) - 1],
        }
        if answerable:
            arm_summary.update({f"{metric}@{k}": mean(mean(trial[f"{metric}@{k}"] for trial in case)
                                                      for case in answerable)
                                for k in CUTOFFS for metric in ("precision", "recall", "mrr")})
        if no_answer:
            arm_summary["no_answer_any_evidence_rate"] = mean(
                mean(trial["returned_any_evidence"] for trial in case) for case in no_answer)
            arm_summary["no_answer_mean_irrelevant_evidence"] = mean(
                mean(trial["irrelevant_evidence_count"] for trial in case) for case in no_answer)
        result[arm] = arm_summary
    return result


async def evaluate(session, settings, documents, cases):
    from app.api.chat import build_pipeline, get_cached_vector_store

    store = get_cached_vector_store(str(settings.chroma_persist_root), settings.rag_collection_name)
    embedder = get_cached_embedder(settings.embedding_model_name, str(settings.model_cache_root))
    if not isinstance(embedder, SentenceTransformerEmbedder):
        raise RuntimeError("The benchmark requires the real sentence-transformer embedder.")
    embedder._model.to("cpu")
    if str(embedder._model.device) != "cpu":
        raise RuntimeError("The BGE model must run on CPU.")
    by_entry, subject_entries = await publish_corpus(session, documents, embedder, store)
    await rebuild_managed_index(session, settings)
    generation = await KnowledgeGenerationRepository(session).get()
    pipeline = await build_pipeline(session, settings)
    rag = pipeline.rag_service
    if not isinstance(rag, VectorBackedRAGService) or not store.is_current(generation.indexed_generation):
        raise RuntimeError("The production factory did not select the managed Chroma retriever.")

    chunks = await KnowledgeChunkRepository(session).list_all()
    if (set(by_entry) != {chunk.source_entry_id for chunk in chunks}
            or store.count(generation=generation.indexed_generation) != len(chunks)):
        raise RuntimeError("BM25 and Chroma must cover every published fixture entry.")
    snapshots = await rag.fallback.published_vector_documents([chunk.chunk_id for chunk in chunks])
    baseline = FullCorpusBM25([snapshots[chunk.chunk_id] for chunk in chunks])
    revisions = {chunk.source_entry_id: chunk.revision_id for chunk in chunks}
    default = pipeline.evolution_policy
    policies = {
        "production_default": default,
        "pure_bm25": default,
        "production_candidate_5": replace(default, rules=normalize_runtime_rules({"retrieval": {"candidate_k": 5}})),
        "production_append_subject": replace(default, rules=normalize_runtime_rules({"scope_mode": "append_subject"})),
    }
    if default.rules != normalize_runtime_rules(None):
        raise RuntimeError("The benchmark expects the neutral production policy.")
    retrievers = {arm: VectorBackedRAGService(
        vector_store=rag.vector_store, embedder=rag.embedder, query_rewriter=rag.query_rewriter,
        reranker=rag.reranker, fallback=rag.fallback, candidate_k=policy.candidate_k(),
        visibility=rag.visibility,
    ) for arm, policy in policies.items() if arm not in {"pure_bm25", "production_default"}}
    retrievers["production_default"] = rag

    async def trial(arm, query, subject):
        policy = policies[arm]
        started = perf_counter_ns()
        context = ConversationContext(last_subject=subject) if subject else None
        normalized = policy.rewrite_query(
            rag.query_rewriter.rewrite(query, context), active_subject=subject,
        )
        scope = policy.scope(None, subject_entry_id=subject_entries.get(subject))
        top_k = policy.top_k()
        if arm == "pure_bm25":
            evidence = baseline.retrieve(normalized, top_k)
            backend, reranker, vector_timing_ms = "full_corpus_bm25", None, None
        else:
            service = retrievers[arm]
            evidence = await service.retrieve(query, normalized_query=normalized, top_k=top_k, scope=scope)
            backend = service.last_mode
            reranker = service.last_reranker_mode if backend == "vector" else None
            vector_timing_ms = None if backend != "vector" else {
                "embedding": service.last_embedding_ms,
                "last_chroma_query": service.last_vector_query_ms,
                "rerank": service.last_rerank_ms,
            }
        elapsed = perf_counter_ns() - started
        if arm in {"production_default", "production_candidate_5"} and backend != "vector":
            raise RuntimeError(f"{arm} unexpectedly fell back to {backend}.")

        rows = []
        for doc in evidence:
            snapshot = snapshots.get(doc.chunk_id)
            if (revisions.get(doc.entry_id) != doc.revision_id or doc.entry_id not in by_entry
                    or (doc.chunk_id is not None and (snapshot is None or snapshot.entry_id != doc.entry_id))):
                raise RuntimeError("Retrieval returned evidence outside the frozen publication.")
            fixture_doc = by_entry[doc.entry_id]
            rows.append({"id": fixture_doc["id"], "entry_id": doc.entry_id, "revision_id": doc.revision_id,
                         "chunk_id": doc.chunk_id, "subject": fixture_doc["subject"], "score": doc.score})
        return {"arm": arm, "normalized_query": normalized, "backend": backend, "reranker": reranker,
                "scope_subject_entry_id": scope.subject_entry_id if scope else None,
                "elapsed_ns": elapsed, "vector_timing_ms": vector_timing_ms, "evidence": rows}

    # Warm every case/arm once, then repeat the same paired inputs in balanced order.
    # Expected fallback warnings are suppressed during timing; actual backend and reranker are recorded.
    for logger in ("app.services.rag.chroma_retriever", "app.services.rag.resilient_reranker"):
        logging.getLogger(logger).setLevel(logging.ERROR)
    for case in cases:
        for arm in ARMS:
            await trial(arm, case["query"], case.get("subject"))

    subject_by_id = {document["id"]: document["subject"] for document in documents}
    rows = []
    groups = defaultdict(list)
    for index, case in enumerate(cases):
        subject, relevant = case.get("subject"), case["relevant"]
        conflict = bool(subject and relevant and all(subject_by_id[doc_id] != subject for doc_id in relevant))
        trials = []
        for repeat in range(len(TRIAL_ORDERS)):
            order = TRIAL_ORDERS[(index + repeat) % len(TRIAL_ORDERS)]
            for position, arm_index in enumerate(order, 1):
                outcome = await trial(ARMS[arm_index], case["query"], subject)
                trials.append({"repeat": repeat + 1, "position": position, **outcome,
                               "metrics": score_trial(outcome["evidence"], relevant)})
        row = {**case, "configured_subject_conflict": conflict, "trials": trials}
        rows.append(row)
        groups[case["stratum"]].append(row)

    metadata = {"job_state": "succeeded", "published_documents": len(by_entry), "published_chunks": len(chunks),
                "knowledge_epoch": default.knowledge_epoch, "knowledge_generation": generation.generation,
                "indexed_generation": generation.indexed_generation, "subject_entry_ids": subject_entries,
                "published_document_versions": [
                    {"id": by_entry[chunk.source_entry_id]["id"], "entry_id": chunk.source_entry_id,
                     "revision_id": chunk.revision_id, "chunk_id": chunk.chunk_id} for chunk in chunks
                ]}
    conflicts = [row for row in rows if row["configured_subject_conflict"]]
    return {"publication": metadata, "policies": {arm: policy.to_dict() for arm, policy in policies.items()},
            "cases": rows, "summary": summarize(rows),
            "by_stratum": {stratum: summarize(group) for stratum, group in groups.items()},
            "configured_subject_conflicts": summarize(conflicts) if conflicts else None}


async def run(args, documents, cases):
    from app.core.config import Settings

    with tempfile.TemporaryDirectory(prefix="competition-rc-retrieval-") as directory:
        scratch = Path(directory)
        os.environ.update({"HF_HOME": str(scratch / "hf-home"), "HF_HUB_OFFLINE": "1",
                           "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
                           "ANONYMIZED_TELEMETRY": "False", "DATABASE_URL": "sqlite+aiosqlite:///:memory:"})
        settings = Settings(
            _env_file=None, embedding_model_name=str(args.model_dir),
            chroma_persist_dir=str(scratch / "chroma"), model_cache_dir=str(scratch / "model-cache"),
            llm_provider="stub", tts_provider="stub", asr_provider="stub", vision_provider="stub",
            reranker_model_name="BAAI/bge-reranker-base", guidematch_enabled=False,
        )
        engine, session = await open_test_session()
        try:
            return await evaluate(session, settings, documents, cases)
        finally:
            await session.close()
            await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=Path(__file__).with_name("retrieval-fixture.json"))
    parser.add_argument("--model-dir", required=True, type=Path, help="Local BAAI/bge-small-zh-v1.5 directory")
    parser.add_argument("--source-sha", help="Source commit for a git archive without .git")
    args = parser.parse_args()
    source_sha = args.source_sha or subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[2], text=True,
    ).strip()
    if len(source_sha) != 40 or any(char not in "0123456789abcdef" for char in source_sha):
        parser.error("source SHA must be a full 40-character Git commit hash")
    args.model_dir = args.model_dir.resolve(strict=True)
    with (args.model_dir / "model.safetensors").open("rb") as weights:
        weights_sha256 = file_digest(weights, "sha256").hexdigest()
    documents, cases, fixture_sha256 = load_fixture(args.fixture)
    report = asyncio.run(run(args, documents, cases))
    model_metadata = args.model_dir / ".cache/huggingface/download/model.safetensors.metadata"
    model_revision = model_metadata.read_text().splitlines() if model_metadata.is_file() else []
    report.update({
        "schema_version": 1,
        "source_sha": source_sha,
        "runner_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "fixture_sha256": fixture_sha256,
        "model": {"name": "BAAI/bge-small-zh-v1.5", "device": "cpu", "weights_sha256": weights_sha256,
                  "local_cache_revision": model_revision[0] if model_revision else None},
        "environment": {"platform": platform.platform(), "python": platform.python_version(),
                        "sqlite": sqlite3.sqlite_version, "packages": {name: version(name) for name in (
                            "aiosqlite", "chromadb", "rank-bm25", "sentence-transformers", "sqlalchemy",
                            "tokenizers", "torch", "transformers",
                        )}},
        "protocol": {
            "boundary": "Retrieval service (not intent/selection resolution, FAQ, answer validation, generation, or HTTP).",
            "production_default": "Production factory and neutral runtime policy. The default candidate window can cover the full fixture; the actual reranker is recorded per trial. Production passes the raw query to its reranker, while BM25-only uses the normalized retrieval query.",
            "pure_bm25": "Prebuilt BM25Okapi over the same published chunks and the default normalized query, using production Chinese unigram/bigram tokenization; no-overlap chunks omitted.",
            "production_candidate_5": "Only candidate_k differs from the default policy; same corpus, rewrite, scope and reranker.",
            "production_append_subject": "Bundled runtime policy: may append configured subject, apply a revision-subject filter, and switch to repository fallback. No production policy is activated or published.",
            "scope_input": "Fixture subject is supplied context, including deliberately wrong context; no labels or strata inform ranking.",
            "metric_unit": "Rank slots are evidence, relevance is by fixture document ID; credit each relevant document once and do not compress duplicate slots.",
            "denominators": "Precision: k (missing slots count as misses). Recall: all relevant document IDs. MRR: first relevant evidence at or before k; zero on misses. Macro-average equally over cases after averaging repeats. Empty qrels are scored only as irrelevant-evidence count/rate, not answer correctness.",
            "timing": "One discarded warm-up per case/arm; four measured repeats with counterbalanced arm order. Wall nanoseconds include query normalization and retrieval; exclude publication, index build, pipeline construction, and scoring. Serial calls in one process with warm caches; fallback warning logging suppressed; no production latency inference. Vector stage timings are production telemetry, not a breakdown guaranteed to sum to wall time.",
            "versions": "Production assigns fresh revision and chunk IDs on each publication. Local cache model revision is reported as metadata; the weights digest is computed from the local file.",
            "warmups_per_case_arm": 1, "repeats_per_case_arm": len(TRIAL_ORDERS), "cutoffs": CUTOFFS,
        },
    })
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
