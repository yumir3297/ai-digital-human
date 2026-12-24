"""Offline, synthetic four-stage QA acceptance; never connects to a provider.

Run from the repository root with PYTHONPATH=backend under an outbound-network sandbox.
Requires a preinstalled local BGE model and the original competition_rc fixture.
The reference labels are about query support, not just topical document overlap.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import tempfile
from hashlib import file_digest, sha256
from pathlib import Path

from app.api.chat import build_pipeline, get_cached_vector_store
from app.core.config import Settings
from app.schemas.chat import ChatRequest, ConversationContext
from app.services.qa.evidence_retrieval import retrieve_evidence
from app.services.rag.embedder import SentenceTransformerEmbedder, get_cached_embedder
from app.services.rag.index_publication import rebuild_managed_index
from app.tests.async_db import open_test_session
from eval.competition_rc.retrieval import load_fixture, publish_corpus

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parents[2] / "eval/competition_rc/retrieval-fixture.json"
HOLDOUT = HERE / "subject_scope_holdout.json"
PROBES = HERE / "subject_scope_probes.json"
HOLDOUT_SHA256 = "d44f95e91223ebffba9eacd28aa69bffd7fbaa509bb6c24e32fde6a3a92c1389"
PROBES_SHA256 = "b48c5077ea64b82924570fb13f79f96ff51dd46786d38bebed97dc9211f51a4f"
MARKER = re.compile(r"\[证据([0-9]+)\]")
WEIGHTS_SHA256 = "354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026"
FIXTURE_SHA256 = "31c89c9ab7dc5e2db428588d2e1176f46c3cdc14f658c0c5ec05716f137ec9cd"


def score_one(case: dict, retrieval: list[str], sources: list[str], answer: str, done: dict | None,
              *, chunks: str | None = None) -> dict:
    gold = set(case["relevant"])
    # Empty qrels mean *no document supports the requested fact*. A topical
    # snippet is not counted as a supported answer or citation.
    no_answer = case["kind"] == "no-answer"
    ambiguous = case["kind"] == "ambiguous"
    markers = [int(value) for value in MARKER.findall(answer)]
    cited = [sources[number - 1] if 1 <= number <= len(sources) else None for number in markers]
    clarification = not sources and not markers and any(
        phrase in answer for phrase in ("请确认", "请选择", "哪个景区", "哪一个景区")
    )
    return {
        "id": case["id"], "kind": case["kind"], "gold": sorted(gold),
        "retrieval": retrieval, "sources": sources, "cited": cited,
        "retrieval_recall": len(gold.intersection(retrieval)) / len(gold) if gold else None,
        "evidence_support": sorted(gold.intersection(sources)),
        "irrelevant_sources": len([item for item in sources if item not in gold]),
        "source_precision": len([item for item in sources if item in gold]) / len(sources) if sources else None,
        "source_only_reference_relevant": all(item in gold for item in sources) if sources and gold else None,
        "final_citation_suppressed": not markers if no_answer else None,
        "final_source_suppressed": not sources if no_answer else None,
        "citation_ids_valid": all(item is not None for item in cited),
        "stream_final_aligned": chunks == answer if chunks is not None else None,
        "cited_gold_only": all(item in gold for item in cited) if cited else None,
        "ambiguous_clarification": clarification if ambiguous else None,
        "answer": answer, "done": done,
    }


def source_before_answer(events: list) -> bool:
    """Do not regard post-answer source delivery as evidence for emitted text."""
    types = [event.type for event in events]
    first_answer = next((i for i, kind in enumerate(types) if kind in {"text", "text_chunk", "audio"}), None)
    first_sources = next((i for i, kind in enumerate(types) if kind == "sources"), None)
    return first_answer is None or first_sources is not None and first_sources < first_answer


def summarize(cases: list[dict]) -> dict:
    """Four separate acceptance stages; missing or failed gates remain visible."""
    answerable = [row for row in cases if row["kind"] == "answerable"]
    unsupported = [row for row in cases if row["kind"] == "no-answer"]
    ambiguous = [row for row in cases if row["kind"] == "ambiguous"]
    support = [row for row in cases if row["kind"] != "no-answer"]
    warnings = []
    if any(not row["final_citation_suppressed"] for row in unsupported):
        warnings.append("no_answer_final_citations_not_suppressed")
    if any(not row["final_source_suppressed"] for row in unsupported):
        warnings.append("no_answer_sources_not_suppressed")
    if any(not row["ambiguous_clarification"] for row in ambiguous):
        warnings.append("ambiguous_entity_not_clarified")
    if any(row["cited_gold_only"] is not True for row in support):
        warnings.append("cited_evidence_not_exclusively_reference_relevant")
    if any(not row["citation_ids_valid"] or not row.get("sources_before_answer", True) for row in cases):
        warnings.append("citation_or_source_event_alignment_failed")
    if any(row["stream_final_aligned"] is False for row in cases):
        warnings.append("text_chunks_differ_from_final_answer")
    return {
        "count": len(cases), "answerable": len(answerable),
        "no_answer": len(unsupported), "ambiguous": len(ambiguous),
        "stage_1_retrieval_full_gold": sum(set(row["gold"]) <= set(row["retrieval"]) for row in answerable),
        "stage_1_retrieval_full_gold_denominator": len(answerable),
        "stage_1_retrieval_full_gold_including_ambiguous": sum(
            set(row["gold"]) <= set(row["retrieval"]) for row in support),
        "stage_1_retrieval_full_gold_including_ambiguous_denominator": len(support),
        "stage_2_sources_full_gold": sum(set(row["gold"]) <= set(row["sources"]) for row in answerable),
        "stage_2_sources_full_gold_denominator": len(answerable),
        "stage_2_answerable_sources_gold_only": sum(
            row["source_only_reference_relevant"] is True for row in answerable),
        "stage_2_answerable_sources_gold_only_denominator": len(answerable),
        "stage_2_answerable_irrelevant_source_total": sum(row["irrelevant_sources"] for row in answerable),
        "stage_2_no_answer_sources_suppressed": sum(row["final_source_suppressed"] for row in unsupported),
        "stage_2_no_answer_denominator": len(unsupported),
        "stage_3_valid_citation_ids": sum(row["citation_ids_valid"] for row in cases),
        "stage_3_sources_before_answer": sum(row.get("sources_before_answer", True) for row in cases),
        "stage_3_sources_before_answer_denominator": len(cases),
        "stage_3_stream_final_aligned": sum(row["stream_final_aligned"] is True for row in cases),
        "stage_3_no_answer_final_citations_suppressed": sum(row["final_citation_suppressed"] for row in unsupported),
        "stage_3_no_answer_denominator": len(unsupported),
        "stage_3_supported_case_citations_gold_only": sum(row["cited_gold_only"] is True for row in support),
        "stage_3_supported_case_denominator": len(support),
        "stage_4_ambiguous_clarification": sum(row["ambiguous_clarification"] for row in ambiguous),
        "stage_4_ambiguous_denominator": len(ambiguous),
        "all_cases_done": sum(row["done"] is not None for row in cases),
        "warnings": warnings,
    }


async def evaluate(model_dir: Path, old: list[dict], holdout: list[dict], probes: list[dict]) -> dict:
    with tempfile.TemporaryDirectory(prefix="qa-evidence-acceptance-") as tmp:
        root = Path(tmp)
        os.environ.update({
            "HF_HOME": str(root / "hf"), "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
            "HF_HUB_DISABLE_TELEMETRY": "1", "ANONYMIZED_TELEMETRY": "False",
            "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
        })
        settings = Settings(
            _env_file=None, embedding_model_name=str(model_dir),
            chroma_persist_dir=str(root / "chroma"), model_cache_dir=str(root / "cache"),
            llm_provider="stub", tts_provider="stub", asr_provider="stub", vision_provider="stub",
            reranker_model_name="BAAI/bge-reranker-base", guidematch_enabled=False,
        )
        engine, session = await open_test_session()
        try:
            store = get_cached_vector_store(str(settings.chroma_persist_root), settings.rag_collection_name)
            embedder = get_cached_embedder(settings.embedding_model_name, str(settings.model_cache_root))
            if not isinstance(embedder, SentenceTransformerEmbedder):
                raise RuntimeError("Real offline SentenceTransformer embedder is required")
            embedder._model.to("cpu")
            documents, _, _ = load_fixture(FIXTURE)
            by_entry, subject_entries = await publish_corpus(session, documents, embedder, store)
            await rebuild_managed_index(session, settings)
            pipeline = await build_pipeline(session, settings)
            by_id = {entry["id"]: entry for entry in documents}
            cases = []
            for group, rows in (("historical", old), ("independent", holdout), ("probes", probes)):
                for row in rows:
                    context = ConversationContext(last_subject=row["subject"]) if row.get("subject") else None
                    normalized = pipeline.query_rewriter.rewrite(row["query"], context)
                    normalized = pipeline.evolution_policy.rewrite_query(normalized, active_subject=row.get("subject"))
                    scope = pipeline.evolution_policy.scope(None, subject_entry_id=subject_entries.get(row.get("subject")))
                    retrieved = await retrieve_evidence(
                        pipeline.rag_service, query=row["query"], normalized_query=normalized,
                        top_k=pipeline.evolution_policy.top_k(), scope=scope,
                    )
                    backend = getattr(pipeline.rag_service, "last_mode", "repository")
                    retrieval = [by_entry[doc.entry_id]["id"] for doc in retrieved.documents]
                    events = [event async for event in pipeline.stream_chat(ChatRequest(
                        query=row["query"], session_id=f"evidence-{group}-{row['id']}",
                        context=context, text_only=True,
                    ))]
                    source_events = [event for event in events if event.type == "sources"]
                    sources = [by_entry[doc["entry_id"]]["id"] for event in source_events
                               for doc in event.data["docs"]]
                    answer = "".join(event.data["text"] for event in events if event.type == "text")
                    done = next((event.data for event in events if event.type == "done"), None)
                    chunks = "".join(event.data["token"] for event in events if event.type == "text_chunk")
                    result = score_one(row, retrieval, sources, answer, done, chunks=chunks)
                    result["group"] = group
                    result["retrieval_backend"] = backend
                    result["event_types"] = [event.type for event in events]
                    result["sources_before_answer"] = source_before_answer(events)
                    cases.append(result)
            return {
                "summary": {group: summarize([row for row in cases if row["group"] == group])
                            for group in ("historical", "independent", "probes")},
                "cases": cases,
                "fixture_document_count": len(by_id),
                "model_sha256": WEIGHTS_SHA256,
                "fixture_sha256": sha256(FIXTURE.read_bytes()).hexdigest(),
                "holdout_sha256": sha256(HOLDOUT.read_bytes()).hexdigest(),
                "probes_sha256": sha256(PROBES.read_bytes()).hexdigest(),
                "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "protocol": "Real publication + Chroma/BGE retrieval, production selector and SSE pipeline; built-in stub LLM only. Per-question gold labels score query support, not mere source availability. No human or real-model answer verification; gold-only citation score is reference-label diagnostic, not proof of textual entailment.",
            }
        finally:
            await session.close()
            await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    args = parser.parse_args()
    model_dir = args.model_dir.resolve(strict=True)
    with (model_dir / "model.safetensors").open("rb") as weights:
        if file_digest(weights, "sha256").hexdigest() != WEIGHTS_SHA256:
            parser.error("Local model weights mismatch")
    if sha256(FIXTURE.read_bytes()).hexdigest() != FIXTURE_SHA256:
        parser.error("Historical fixture hash mismatch")
    if sha256(HOLDOUT.read_bytes()).hexdigest() != HOLDOUT_SHA256:
        parser.error("Frozen independent acceptance cases changed")
    if sha256(PROBES.read_bytes()).hexdigest() != PROBES_SHA256:
        parser.error("Frozen independent probes changed")
    old = load_fixture(FIXTURE)[1]
    historical = [{**row, "kind": "no-answer" if not row["relevant"] else
                   "ambiguous" if row["id"] in {"o04", "o05"} else "answerable"} for row in old]
    holdout = json.loads(HOLDOUT.read_text())
    probes = json.loads(PROBES.read_text())
    if (len(historical) != 27 or len(holdout) != 9 or len(probes) != 14
            or len({row["query"] for row in historical + holdout + probes}) != 50):
        parser.error("Old or independent fixture changed; freeze and review labels first")
    print(json.dumps(asyncio.run(evaluate(model_dir, historical, holdout, probes)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
