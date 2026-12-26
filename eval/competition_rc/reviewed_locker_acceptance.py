"""Paired synthetic comparison on the production QA entry point, without a model call."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api.chat import build_pipeline
from app.core.config import Settings
from app.models.guide_loop import GuideLoopCase, GuideLoopCheck, GuideLoopPointer, GuideLoopRevision
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision, SourceDocument
from app.schemas.chat import ChatRequest
from app.schemas.guide_loop import GuideLoopContext
from app.schemas.selection import SelectionContext
from app.services.qa.faq_matcher import FAQEntry
from app.services.qa.guided_selector import build_selection_cache_key
from app.services.rag.embedder import SimpleEmbedder
from app.services.rag.retriever import RepositoryBackedRAGService
from app.tests.async_db import open_test_session
from app.tests.test_guidematch_published_fallback import RecordingPublishedRAG, _observed
from eval.competition_rc.claim_review_demo import RecordingStub, _publish, _review_fixture, _stage_revision
from eval.competition_rc.structured_support_probe import Need


MANAGED_ID = 431
OTHER_ID = 432
MANAGED = "灰鹭工坊"
OTHER = "纸帆展亭"
INITIAL_QUOTE = "灰鹭工坊每周二的寄存点设在铜门厅。"
UPDATED_QUOTE = "灰鹭工坊每周二的寄存点改设在玻璃厅。"
OTHER_QUOTE = "纸帆展亭星期二在西柜台存包。"
TUESDAY_QUESTION = "周二去灰鹭工坊，包存哪儿？"
MISSING_EVIDENCE = "灰鹭工坊星期五的寄存点在哪里？"
GUIDELOOP_QUESTION = "灰鹭工坊星期五包存哪儿？"
REUSED_TEXT = "旧位置在检票台。"


async def _stage(session, entry, revision, quote, *, approve, value="", reuse_source_from=None):
    block = await _stage_revision(
        session, entry, revision, quote, reuse_source_from=reuse_source_from,
        extra_text="灰鹭工坊设有步道和休息区。",
    )
    if approve:
        await _review_fixture(
            session, revision, block, quote, Need(MANAGED_ID, "locker_location", (("day", "tuesday"),)),
            value=value, decision="approved",
        )
    await _publish(session, entry)


async def _build_arm(session, root, *, enabled=False, activity_facts=None):
    settings = Settings(
        _env_file=None, app_env="test", llm_provider="stub", tts_provider="stub",
        embedding_model_name=SimpleEmbedder.model_name, model_cache_dir=str(root / "model-cache"),
        guide_loop_pilot_enabled=True, guidematch_enabled=False,
        reviewed_locker_location_entry_ids=(MANAGED_ID,) if enabled else (),
        reviewed_activity_fact_entry_ids=activity_facts or {},
    )
    pipeline = await build_pipeline(session, settings)
    # This fixture deliberately uses the normal stale-index repository
    # fallback; the recorder uses the very same repository retriever.
    assert isinstance(pipeline.rag_service, RepositoryBackedRAGService)
    pipeline.rag_service = RecordingPublishedRAG(pipeline.knowledge_repository)
    return pipeline


async def _ask(pipeline, case, query, *, selection=None, guide_loop=None):
    # Observe the actual arguments to the same built-in generation stub.
    stub = RecordingStub()
    pipeline.stream_turn_factory.llm_service = stub
    pipeline.rag_service.calls.clear()
    events = [event async for event in pipeline.stream_chat(ChatRequest(
        query=query, session_id=f"locker-{case}", text_only=True,
        selection=selection, guide_loop=guide_loop,
    ))]
    assert events[-1].type == "done" and not any(event.type == "error" for event in events), case
    sources, text, done = _observed(events)
    if sources:
        source_index = next(index for index, event in enumerate(events) if event.type == "sources")
        text_index = next(index for index, event in enumerate(events) if event.type in {"text_chunk", "text"})
        assert source_index < text_index, case
    return {
        "retrieval": [list(pair) for call in pipeline.rag_service.calls for pair in call["references"]],
        "sse_sources": [[source.get("entry_id"), source.get("revision_id")] for source in sources],
        "sse_snippets": [source["snippet"] for source in sources],
        "generation_input": [doc.content for doc in stub.documents],
        "generation_calls": stub.calls,
        "citation_markers": re.findall(r"\[(证据\d+)\]", text),
        "hit_level": done["hit_level"],
        "text": text,
    }


async def _compare(ordinary, gated, cases, case, query, *, expected, quote=None, control=None, **request):
    left = await _ask(ordinary, case, query, **request)
    right = await _ask(gated, case, query, **request)
    if expected == "unchanged":
        assert left == right and right["generation_calls"] == 1 and right["citation_markers"], case
    elif expected == "retain":
        assert left["retrieval"] == right["retrieval"] == right["sse_sources"] != [], (case, left, right)
        assert left["generation_calls"] == right["generation_calls"] == 1, case
        assert right["generation_input"] == right["sse_snippets"] == [quote], case
        assert right["citation_markers"] == ["证据1"] and quote in right["text"], case
        assert "休息区" in left["text"] and "休息区" not in right["text"], case
    else:
        assert right["sse_sources"] == right["generation_input"] == right["citation_markers"] == [], case
        assert right["generation_calls"] == 0 and right["hit_level"] == "rag_insufficient", case
        assert not any(term in right["text"] for term in ("铜门厅", "玻璃厅", "检票台")), case
        if expected == "clarify":
            assert any(term in right["text"] for term in ("星期几", "请确认景点名称")) and not right["retrieval"], case
        else:
            assert right["retrieval"], case
        if control is None and expected == "block":
            assert left["retrieval"] == right["retrieval"] and left["citation_markers"], case
        if control is not None:
            assert left["hit_level"] == control and REUSED_TEXT in left["text"], (case, left)
    cases[case] = {"query": query, "expected": expected, "ordinary": left, "reviewed": right}


async def run(root: Path):
    engine, session = await open_test_session()
    cases = {}
    try:
        managed = KnowledgeEntry(id=MANAGED_ID, title=MANAGED, category="景点信息", content="", source="合成公示")
        other = KnowledgeEntry(id=OTHER_ID, title=OTHER, category="景点信息", content=OTHER_QUOTE, source="合成公示")
        session.add_all([managed, other, SourceDocument(id="demo-source", name="合成公示")])
        await session.flush()
        session.add(KnowledgeRevision(id="other-v1", knowledge_entry_id=other.id, title=other.title,
                                      category=other.category, content=other.content, source=other.source))
        await session.flush()
        other.published_revision_id = "other-v1"
        await session.commit()
        await _stage(session, managed, "locker-v1", INITIAL_QUOTE, approve=True, value="铜门厅")
        ordinary = await _build_arm(session, root, enabled=False)
        reviewed = await _build_arm(session, root, enabled=True)

        await _compare(ordinary, reviewed, cases, "approved-weekday", TUESDAY_QUESTION, expected="retain", quote=INITIAL_QUOTE)
        await _compare(ordinary, reviewed, cases, "approved-with-selection", "星期二的寄存点在哪儿？",
                       expected="retain", quote=INITIAL_QUOTE, selection=SelectionContext(mode="attraction", attraction_id=MANAGED_ID))
        await _compare(ordinary, reviewed, cases, "unsupported-weekday", MISSING_EVIDENCE, expected="block")
        await _compare(ordinary, reviewed, cases, "missing-weekday", "灰鹭工坊的包存哪儿？", expected="clarify")
        await _compare(ordinary, reviewed, cases, "unknown-condition", "灰鹭工坊周二遇上闭馆演练，包还存哪儿？", expected="clarify")
        await _compare(ordinary, reviewed, cases, "multiple-weekdays", "灰鹭工坊周二和周五分别在哪儿存包？", expected="clarify")
        await _compare(ordinary, reviewed, cases, "multiple-attractions", "灰鹭工坊和纸帆展亭周二各去哪儿存包？", expected="clarify")
        await _compare(ordinary, reviewed, cases, "unmanaged-attraction", "纸帆展亭周二的寄存点在哪儿？", expected="unchanged")
        await _compare(ordinary, reviewed, cases, "unmanaged-attribute", "灰鹭工坊有没有休息区？", expected="unchanged")

        faq_query = "周五寄存点在哪里？"
        ordinary.faq_matcher.add([FAQEntry(id="old-locker", category="寄存", aliases=[faq_query.rstrip("？")],
                                          answer=REUSED_TEXT, sources=["旧公示"])])
        await _compare(ordinary, reviewed, cases, "unscoped-faq", faq_query, expected="clarify", control="faq_exact")

        resolved = await ordinary.request_context_resolver.resolve(ChatRequest(query=MISSING_EVIDENCE, session_id="cache-seed"))
        cache_key = build_selection_cache_key(
            resolved.query_context.normalized_query, resolved.resolved.selection,
            answer_namespace=ordinary.answer_cache_namespace, audience=resolved.audience,
            persona=ChatRequest(query=MISSING_EVIDENCE, session_id="cache-seed").persona, original_query=MISSING_EVIDENCE,
        )
        await ordinary.qa_cache.set(
            cache_key, f"{REUSED_TEXT} [证据1]",
            [{"evidence_id": "证据1", "title": "旧公示", "snippet": REUSED_TEXT, "source": "合成缓存"}],
            epoch=await ordinary.visibility_service.read_epoch(),
        )
        await _compare(ordinary, reviewed, cases, "cache", MISSING_EVIDENCE, expected="block", control="cache")
        await ordinary.qa_cache.invalidate()

        session.add(GuideLoopCase(cluster_id="locker-synthetic", category="retrieval_gap", status="closed"))
        await session.flush()
        session.add_all([
            GuideLoopRevision(revision_id="locker-guide", base_revision="0", case_id="locker-synthetic",
                              poi_id="locker-fixture", target_id="locker", action="add_alias", alias=GUIDELOOP_QUESTION,
                              answer=REUSED_TEXT, evidence_id="locker-evidence", source_ref="旧公示",
                              knowledge_entry_id=MANAGED_ID, knowledge_revision_id="locker-v1",
                              status="published", source_reviewed=True,
                              effective_from=datetime(2020, 1, 1, tzinfo=timezone.utc)),
            GuideLoopPointer(scope_key="locker-fixture:locker", poi_id="locker-fixture", target_id="locker", revision_id="locker-guide"),
            GuideLoopCheck(check_id="locker-check", case_id="locker-synthetic", revision_id="locker-guide",
                           decision="answer", passed=True, operator_passed=True),
        ])
        await session.commit()
        await _compare(ordinary, reviewed, cases, "guideloop", GUIDELOOP_QUESTION,
                       expected="block", control="guide_loop_answer", guide_loop=GuideLoopContext(poi_id="locker-fixture"))

        await _stage(session, managed, "locker-v2", UPDATED_QUOTE, approve=False)
        await _compare(ordinary, reviewed, cases, "new-pending-version", TUESDAY_QUESTION, expected="block")
        await _compare(ordinary, reviewed, cases, "new-pending-version-modal", "周二行李可以存在哪里？",
                       expected="block", selection=SelectionContext(mode="attraction", attraction_id=MANAGED_ID))
        await _stage(session, managed, "locker-v3", UPDATED_QUOTE, approve=True,
                     value="玻璃厅", reuse_source_from="locker-v2")
        await _compare(ordinary, reviewed, cases, "new-approved-version", TUESDAY_QUESTION, expected="retain", quote=UPDATED_QUOTE)
        assert cases["new-pending-version"]["ordinary"]["text"] == cases["new-approved-version"]["ordinary"]["text"]
        return cases
    finally:
        await session.close()
        await engine.dispose()


if __name__ == "__main__":
    with TemporaryDirectory(prefix="locker-acceptance-") as directory:
        print(json.dumps(asyncio.run(run(Path(directory))), ensure_ascii=False, indent=2))
