"""Non-frozen paired missing-knowledge cases on published, synthetic SQLite.

The two arms share the same production selector, repository retrieval and
offline LLM stub. The complete arm enables GuideLoop; neither arm gets a
manufactured empty result. The stub only displays retrieved snippets and its
citations are NOT real model-generated factual answers.
"""

import asyncio

import pytest

from app.core.config import Settings
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.faq_matcher import FAQMatcher
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.tests.async_db import open_test_session
from app.tests.test_guidematch_published_fallback import RecordingPublishedRAG, _observed
from app.tests.test_pipeline import _build_test_pipeline


@pytest.mark.parametrize(
    ("query", "selection", "expected_refs", "unsupported_fact"),
    [
        ("云岬古道观景平台在哪？", SelectionContext(mode="attraction", attraction_id=71),
         [(71, "revision-71")], None),
        ("云岬古道下雨会关闭观景平台吗？", SelectionContext(mode="attraction", attraction_id=71),
         [(71, "revision-71")], "雨"),
        ("云岬古道和溪湾栈道哪个有无障碍坡道？", None,
         [(71, "revision-71"), (72, "revision-72")], "坡道"),
    ],
    ids=["supported-opening-control", "weather-condition-absent", "comparison-attribute-absent"],
)
def test_two_arms_keep_supported_control_but_emit_unsupported_candidates(
    query, selection, expected_refs, unsupported_fact,
):
    async def scenario():
        engine, session = await open_test_session()
        try:
            published = (
                (71, "云岬古道", "云岬古道观景平台位于山顶，周六十点开放。"),
                (72, "溪湾栈道", "溪湾栈道观景平台周日十一点开放。"),
            )
            entries = [
                KnowledgeEntry(id=entry_id, title=title, category="景点信息",
                               content=content, source="合成已发布开放公示")
                for entry_id, title, content in published
            ]
            session.add_all(entries)
            await session.flush()
            session.add_all([
                KnowledgeRevision(id=f"revision-{entry.id}", knowledge_entry_id=entry.id,
                                  title=entry.title, category=entry.category,
                                  content=entry.content, source=entry.source)
                for entry in entries
            ])
            await session.flush()
            for entry in entries:
                entry.published_revision_id = f"revision-{entry.id}"
            await session.commit()

            repository = KnowledgeRepository(session)
            results = []
            for arm in ("ordinary_rag", "full"):
                rag = RecordingPublishedRAG(repository)
                pipeline = _build_test_pipeline(
                    rag_service=rag, faq_matcher=FAQMatcher(),
                    llm_service=OpenAICompatibleLLMService(Settings(_env_file=None, llm_provider="stub")),
                    knowledge_repository=repository,
                    guided_selector=GuidedSelectionResolver(
                        repository, QuickTopicRepository(session), RouteRepository(session),
                    ),
                    guide_loop_session=session if arm == "full" else None,
                    guide_loop_visitor_enabled=arm == "full",
                )
                events = [event async for event in pipeline.stream_chat(ChatRequest(
                    query=query, session_id=f"missing-{arm}", text_only=True, selection=selection,
                ))]
                sources, text, done = _observed(events)
                assert len(rag.calls) == 1
                assert rag.calls[0]["references"] == expected_refs
                assert [(item["entry_id"], item["revision_id"]) for item in sources] == expected_refs
                if unsupported_fact is None:
                    assert "位于山顶" in sources[0]["snippet"]
                else:
                    assert all(unsupported_fact not in item["snippet"] for item in sources)
                assert done["hit_level"] == "rag_llm_fallback"
                assert len(sources) == text.count("[证据")  # stub cites every candidate
                assert events[-1].type == "done"
                results.append((rag.calls, sources, text))

            assert results[0] == results[1]  # full path is not better than fair ordinary RAG
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
