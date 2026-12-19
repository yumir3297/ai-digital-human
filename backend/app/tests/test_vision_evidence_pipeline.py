from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.schemas.chat import ChatRequest, ConversationContext
from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.llm.types import LLMStreamEvent
from app.services.qa.cache import QACache
from app.services.qa.faq_matcher import FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.services.qa.pipeline import QAPipeline
from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.rag.query_rewriter import QueryRewriter
from app.services.tts.stub import StubTTSService


class FakeCacheRepository:
    async def get(self, key):
        return None

    async def set(self, key, answer, sources, expires_at):
        return None

    async def invalidate(self, key=None):
        return None


class FakeChatLogRepository:
    async def create(self, **kwargs):
        return SimpleNamespace(id=1, **kwargs)


class FakeKnowledgeRepository:
    def __init__(self):
        self.entries = [
            SimpleNamespace(id=13, title="灵山大佛", aliases="大佛", category="景点信息"),
            SimpleNamespace(id=16, title="五印坛城", aliases="坛城", category="景点信息"),
            SimpleNamespace(id=42, title="灵山梵宫", aliases="梵宫", category="景点信息"),
        ]

    async def list_by_category(self, category):
        return [entry for entry in self.entries if entry.category == category]

    async def get_attraction(self, attraction_id):
        return next(
            (entry for entry in self.entries
             if entry.category == "景点信息" and entry.id == attraction_id),
            None,
        )


class FakeQuickTopicRepository:
    async def get_enabled(self, topic_key):
        if topic_key == "history":
            return SimpleNamespace(key="history", label="历史文化", category="knowledge")
        return None


class FakeRouteRepository:
    async def get(self, route_id):
        return None

    async def list_all(self):
        return []


class FakeCatalog:
    def __init__(self, entries, *, calls=None):
        self.entries = list(entries)
        self.calls = calls if calls is not None else []

    async def list_for_site(self, site_id):
        self.calls.append(site_id)
        return SimpleNamespace(
            entries=[entry for entry in self.entries if entry.site_id == site_id]
        )


def _catalog_entry(
    *,
    site_id="lingshan",
    spot_code="LS-01",
    entry_id="42",
    revision="revision-1",
    title="灵山梵宫",
):
    return SimpleNamespace(
        site_id=site_id,
        spot_code=spot_code,
        entry_id=entry_id,
        published_revision_id=revision,
        title=title,
    )


class RecordingRAGService:
    """Fake retrieval that models single-entry scope truncation vs multi-entry scope."""

    def __init__(self):
        self.calls = []
        self.documents_by_entry = {
            13: RetrievedDocument(
                title="灵山大佛",
                content="灵山大佛高八十八米。",
                snippet="灵山大佛高八十八米。",
                source="official.docx",
                score=1.0,
                entry_id=13,
                revision_id="rev-13",
            ),
            16: RetrievedDocument(
                title="五印坛城",
                content="五印坛城是藏式建筑群。",
                snippet="五印坛城是藏式建筑群。",
                source="official.docx",
                score=0.9,
                entry_id=16,
                revision_id="rev-16",
            ),
            42: RetrievedDocument(
                title="灵山梵宫",
                content="灵山梵宫内有莲花穹顶。",
                snippet="灵山梵宫内有莲花穹顶。",
                source="official.docx",
                score=0.9,
                entry_id=42,
                revision_id="rev-42",
            ),
        }

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        self.calls.append((query, normalized_query, scope))
        if scope is not None and scope.source_entry_ids:
            return [self.documents_by_entry[entry_id] for entry_id in scope.source_entry_ids
                    if entry_id in self.documents_by_entry][:top_k]
        if scope is not None and scope.source_entry_id is not None:
            document = self.documents_by_entry.get(scope.source_entry_id)
            return [document] if document is not None else []
        if scope is not None and scope.category is not None:
            if scope.category != "景点信息":
                return []
            return list(self.documents_by_entry.values())
        if scope is not None and not scope.is_empty():
            return []
        return list(self.documents_by_entry.values())


class RecordingLLMService:
    def __init__(self):
        self.received = []

    async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
        self.received.append(
            {
                "query": query,
                "documents": list(documents),
                "persona": persona,
                "audience": audience,
                "memory": memory,
            }
        )
        yield LLMStreamEvent(type="content", text="基于参考资料回答[证据1]。")
        yield LLMStreamEvent(type="finish", finish_reason="stop")


class RecordingMemoryRepository:
    def __init__(self):
        self.reads = []
        self.visits = []

    async def get(self, visitor_id, *, site_id="default"):
        self.reads.append((visitor_id, site_id))
        return None

    async def record_visit(self, **kwargs):
        self.visits.append(kwargs)
        return None


def _build_pipeline(*, rag=None, llm=None, catalog=None, memory=None):
    rag = rag or RecordingRAGService()
    llm = llm or RecordingLLMService()
    selector = GuidedSelectionResolver(
        knowledge_repository=FakeKnowledgeRepository(),
        quick_topic_repository=FakeQuickTopicRepository(),
        route_repository=FakeRouteRepository(),
    )
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(FakeCacheRepository(), ttl_seconds=60),
        rag_service=rag,
        llm_service=llm,
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=FakeChatLogRepository(),
        guided_selector=selector,
        followup_suggestions=FollowUpSuggestionService(),
        visitor_memory_repository=memory,
        vision_catalog=catalog,
        vision_site_id="lingshan" if catalog is not None else None,
    )
    return pipeline, rag, llm


def _run(pipeline, **request_kwargs):
    request_kwargs.setdefault("session_id", "pipeline-vision")
    request_kwargs.setdefault("text_only", True)
    request = ChatRequest(**request_kwargs)

    async def scenario():
        events = []
        async for event in pipeline.stream_chat(request):
            events.append(event)
        return events

    return asyncio.run(scenario())


def _context(events):
    return next(event.data for event in events if event.type == "context")


def test_pipeline_same_attraction_confirmation_keeps_vision_hint_with_explicit_query():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(
        rag=rag,
        llm=llm,
        catalog=FakeCatalog([_catalog_entry()]),
    )

    events = _run(
        pipeline,
        query="请介绍灵山梵宫",
        vision_context={
            "retrieval_query": "藻井壁画细节",
            "confirmation": {
                "site_id": "lingshan",
                "spot_code": "LS-01",
                "published_revision_id": "revision-1",
            },
        },
    )

    assert not any(event.type == "error" for event in events)
    context = _context(events)
    assert context["selection"]["attraction_id"] == 42
    assert rag.calls[0][2] == RetrievalScope(source_entry_id=42)
    assert "藻井壁画细节" in rag.calls[0][0]
    assert "灵山梵宫" in llm.received[0]["query"]
    assert "藻井壁画细节" not in llm.received[0]["query"]
    assert events[-1].type == "done"


def test_pipeline_conflicting_confirmation_never_attaches_vision_hint_or_target():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(
        rag=rag,
        llm=llm,
        catalog=FakeCatalog([_catalog_entry()]),
    )

    events = _run(
        pipeline,
        query="请介绍灵山大佛",
        vision_context={
            "retrieval_query": "梵宫藻井壁画细节",
            "confirmation": {
                "site_id": "lingshan",
                "spot_code": "LS-01",
                "published_revision_id": "revision-1",
            },
        },
    )

    assert not any(event.type == "error" for event in events)
    context = _context(events)
    assert context["selection"]["attraction_id"] == 13
    assert rag.calls[0][2] == RetrievalScope(source_entry_id=13)
    assert rag.calls[0][0] == "请介绍灵山大佛"
    assert "梵宫藻井壁画细节" not in rag.calls[0][0]
    assert "灵山梵宫" not in llm.received[0]["query"]
    assert "请介绍灵山大佛" in llm.received[0]["query"]
    assert events[-1].type == "done"


def test_pipeline_stale_old_selection_is_replaced_by_explicit_query_attraction():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    memory = RecordingMemoryRepository()
    pipeline, _, _ = _build_pipeline(rag=rag, llm=llm, memory=memory)

    events = _run(
        pipeline,
        query="请介绍灵山梵宫",
        selection=SelectionContext(mode="attraction", attraction_id=999, topic_key="history"),
        context=ConversationContext(last_subject="灵山大佛"),
        visitor_id="visitor-1",
    )

    assert not any(event.type == "error" for event in events)
    context = _context(events)
    assert context["selection"]["attraction_id"] == 42
    assert context["selection"]["topic_key"] == "history"
    assert context["conversation_context"]["last_subject"] == "灵山梵宫"
    assert rag.calls[0][2] == RetrievalScope(source_entry_id=42)
    assert "999" not in str(context)
    assert events[-1].type == "done"


def test_pipeline_stale_old_selection_is_replaced_by_authoritative_visual_confirmation():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    memory = RecordingMemoryRepository()
    pipeline, _, _ = _build_pipeline(
        rag=rag,
        llm=llm,
        memory=memory,
        catalog=FakeCatalog([_catalog_entry()]),
    )

    events = _run(
        pipeline,
        query="请介绍照片里的建筑",
        selection=SelectionContext(mode="attraction", attraction_id=999),
        vision_context={
            "retrieval_query": "莲花穹顶",
            "confirmation": {
                "site_id": "lingshan",
                "spot_code": "LS-01",
                "published_revision_id": "revision-1",
            },
        },
    )

    assert not any(event.type == "error" for event in events)
    context = _context(events)
    assert context["selection"]["attraction_id"] == 42
    assert context["conversation_context"]["last_subject"] == "灵山梵宫"
    assert rag.calls[0][2] == RetrievalScope(source_entry_id=42)
    assert "莲花穹顶" in rag.calls[0][0]
    assert "灵山梵宫" in llm.received[0]["query"]
    assert "999" not in str(context)
    assert events[-1].type == "done"


def test_pipeline_stale_old_selection_with_unconfirmed_image_stays_rejected():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    memory = RecordingMemoryRepository()
    pipeline, _, _ = _build_pipeline(
        rag=rag,
        llm=llm,
        memory=memory,
        catalog=FakeCatalog([_catalog_entry()]),
    )

    events = _run(
        pipeline,
        query="请介绍照片里的建筑",
        selection=SelectionContext(mode="attraction", attraction_id=999),
        vision_context={"candidate_attractions": ["灵山梵宫"], "retrieval_query": "莲花穹顶"},
    )

    assert any(
        event.type == "error" and event.data.get("code") == "attraction_selection_stale"
        for event in events
    )
    assert rag.calls == []
    assert llm.received == []
    assert memory.reads == []
    assert not any(event.type == "text" for event in events)


def test_pipeline_stale_old_selection_with_stale_confirmation_stays_rejected():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    memory = RecordingMemoryRepository()
    pipeline, _, _ = _build_pipeline(
        rag=rag,
        llm=llm,
        memory=memory,
        catalog=FakeCatalog([_catalog_entry(revision="revision-current")]),
    )

    events = _run(
        pipeline,
        query="请介绍照片里的建筑",
        selection=SelectionContext(mode="attraction", attraction_id=999),
        vision_context={
            "confirmation": {
                "site_id": "lingshan",
                "spot_code": "LS-01",
                "published_revision_id": "revision-old",
            },
        },
    )

    assert any(
        event.type == "error" and event.data.get("code") == "attraction_selection_stale"
        for event in events
    )
    assert rag.calls == []
    assert llm.received == []
    assert memory.reads == []


def test_pipeline_multi_attraction_comparison_keeps_both_entries_retrievable():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(rag=rag, llm=llm)

    events = _run(pipeline, query="灵山大佛和五印坛城有什么区别？")

    assert not any(event.type == "error" for event in events)
    context = _context(events)
    assert context["selection"]["attraction_id"] is None
    scope = rag.calls[0][2]
    assert scope is not None
    assert scope.source_entry_id is None
    assert scope.entry_ids == {13, 16}
    titles = {doc.title for doc in llm.received[0]["documents"]}
    assert {"灵山大佛", "五印坛城"} <= titles
    assert events[-1].type == "done"


def test_pipeline_multi_attraction_comparison_replaces_stale_selection_without_leak():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(rag=rag, llm=llm)

    events = _run(
        pipeline,
        query="灵山大佛和五印坛城有什么区别？",
        selection=SelectionContext(mode="attraction", attraction_id=999),
    )

    assert not any(event.type == "error" for event in events)
    context = _context(events)
    assert context["selection"]["attraction_id"] is None
    assert "999" not in str(context)
    scope = rag.calls[0][2]
    assert scope is not None and scope.source_entry_id is None
    assert {doc.title for doc in llm.received[0]["documents"]} == {"灵山大佛", "五印坛城"}


def test_pipeline_multi_attraction_comparison_does_not_adopt_cross_site_image():
    rag = RecordingRAGService()
    llm = RecordingLLMService()
    catalog = FakeCatalog([_catalog_entry(site_id="other-park")])
    pipeline, _, _ = _build_pipeline(rag=rag, llm=llm, catalog=catalog)

    events = _run(
        pipeline,
        query="灵山大佛和五印坛城有什么区别？",
        vision_context={
            "retrieval_query": "另一景区壁画",
            "confirmation": {
                "site_id": "other-park",
                "spot_code": "LS-01",
                "published_revision_id": "revision-1",
            },
        },
    )

    assert not any(event.type == "error" for event in events)
    assert catalog.calls == []
    scope = rag.calls[0][2]
    assert scope is not None and scope.source_entry_id is None
    assert "另一景区壁画" not in rag.calls[0][0]
    assert "灵山梵宫" not in llm.received[0]["query"]
    assert {"灵山大佛", "五印坛城"} <= {doc.title for doc in llm.received[0]["documents"]}
