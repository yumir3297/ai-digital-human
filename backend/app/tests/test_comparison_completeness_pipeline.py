from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.llm.types import LLMStreamEvent
from app.services.qa.cache import QACache
from app.services.qa.faq_matcher import FAQEntry, FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.services.qa.pipeline import QAPipeline
from app.services.qa.intent_router import IntentRouter, is_comparison_query, is_navigation_query
from app.services.rag.base import RetrievedDocument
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


def _entry(entry_id: int, title: str, aliases: str = "", *, withdrawn: bool = False):
    return SimpleNamespace(
        id=entry_id,
        title=title,
        aliases=aliases,
        category="景点信息",
        published_revision_id=None if withdrawn else f"rev-{entry_id}",
        withdrawn_at=datetime.now(UTC) if withdrawn else None,
    )


class FakeKnowledgeRepository:
    def __init__(self, entries):
        self.entries = list(entries)

    async def list_by_category(self, category):
        if category != "景点信息":
            return []
        return [
            entry for entry in self.entries
            if entry.category == category
            and getattr(entry, "withdrawn_at", None) is None
            and getattr(entry, "published_revision_id", None) is not None
        ]

    async def get_attraction(self, attraction_id):
        entries = await self.list_by_category("景点信息")
        return next((entry for entry in entries if entry.id == attraction_id), None)

    async def list_all(self):
        return list(self.entries)


class FakeQuickTopicRepository:
    async def get_enabled(self, topic_key):
        return None


class FakeRoute:
    def __init__(self, route_id="route_001", title="亲子轻松线"):
        self.id = route_id
        self.title = title
        self.duration_label = "2小时"
        self.route_plan = "入口 -> 灵山大佛 -> 梵宫"
        self.guide_points_json = "[]"
        self.experiences_json = "[]"
        self.source = "官方路线模板"
        self.tags = "亲子|家庭|互动"

    def __getattr__(self, name):
        # Needed by RecommendEngine._duration_hours and route builders.
        if name in {"description", "summary"}:
            return ""
        if name in {"stops", "guide_points", "experiences"}:
            return []
        return ""


class FakeRouteRepository:
    def __init__(self, routes=None):
        self.routes = list(routes if routes is not None else [FakeRoute()])

    async def get(self, route_id):
        return next((route for route in self.routes if route.id == route_id), None)

    async def list_all(self):
        return list(self.routes)


class FakeCatalog:
    def __init__(self, entries, *, calls=None):
        self.entries = list(entries)
        self.calls = calls if calls is not None else []

    async def list_for_site(self, site_id):
        self.calls.append(site_id)
        return SimpleNamespace(entries=[entry for entry in self.entries if entry.site_id == site_id])


def _catalog_entry(entry_id="42", title="灵山梵宫", site_id="lingshan"):
    return SimpleNamespace(
        site_id=site_id,
        spot_code="LS-01",
        entry_id=entry_id,
        published_revision_id="revision-1",
        title=title,
    )


class RecordingRAGService:
    def __init__(self, titles_by_entry):
        self.calls = []
        self.titles_by_entry = dict(titles_by_entry)

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        self.calls.append((query, normalized_query, scope, top_k))
        if scope is not None and scope.source_entry_ids:
            documents = [
                RetrievedDocument(
                    title=self.titles_by_entry[entry_id],
                    content=f"{self.titles_by_entry[entry_id]}的已发布资料。",
                    snippet=f"{self.titles_by_entry[entry_id]}的已发布资料。",
                    source="official.docx",
                    score=1.0,
                    entry_id=entry_id,
                    revision_id=f"rev-{entry_id}",
                )
                for entry_id in scope.source_entry_ids
                if entry_id in self.titles_by_entry
            ]
            return documents[:top_k]
        if scope is not None and scope.source_entry_id is not None:
            title = self.titles_by_entry.get(scope.source_entry_id)
            if title is None:
                return []
            return [RetrievedDocument(
                title=title, content=f"{title}资料。", snippet=f"{title}资料。",
                source="official.docx", score=1.0,
                entry_id=scope.source_entry_id, revision_id=f"rev-{scope.source_entry_id}",
            )]
        return []


class RecordingLLMService:
    def __init__(self):
        self.received = []

    async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
        self.received.append({"query": query, "documents": list(documents)})
        yield LLMStreamEvent(type="content", text="基于参考资料回答[证据1]。")
        yield LLMStreamEvent(type="finish", finish_reason="stop")


def _faq_matcher(*aliases: str) -> FAQMatcher:
    matcher = FAQMatcher()
    if aliases:
        matcher.add([
            FAQEntry(
                id="faq-multi",
                category="景点信息",
                aliases=list(aliases),
                answer="FAQ 不应截走完整比较。",
                sources=["旧FAQ"],
            )
        ])
    return matcher


def _build_pipeline(
    repository,
    *,
    rag=None,
    llm=None,
    faq_matcher=None,
    catalog=None,
    guide_loop_session=None,
):
    rag = rag or RecordingRAGService({})
    llm = llm or RecordingLLMService()
    selector = GuidedSelectionResolver(
        knowledge_repository=repository,
        quick_topic_repository=FakeQuickTopicRepository(),
        route_repository=FakeRouteRepository(),
    )
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=faq_matcher or FAQMatcher(),
        qa_cache=QACache(FakeCacheRepository(), ttl_seconds=60),
        rag_service=rag,
        llm_service=llm,
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=FakeChatLogRepository(),
        guided_selector=selector,
        followup_suggestions=FollowUpSuggestionService(),
        vision_catalog=catalog,
        vision_site_id="lingshan" if catalog is not None else None,
        route_repository=FakeRouteRepository(),
        guide_loop_session=guide_loop_session,
        guide_loop_visitor_enabled=guide_loop_session is not None,
    )
    return pipeline, rag, llm


def _run(pipeline, **overrides):
    kwargs = {"session_id": "comparison-completeness", "text_only": True}
    kwargs.update(overrides)
    request = ChatRequest(**kwargs)

    async def scenario():
        events = []
        async for event in pipeline.stream_chat(request):
            events.append(event)
        return events

    return asyncio.run(scenario())


def _text(events) -> str:
    return "".join(str(event.data.get("text", "")) for event in events if event.type == "text")


def _context(events):
    return next(event.data for event in events if event.type == "context")


def _intent(events):
    return next(event.data for event in events if event.type == "intent")


def test_target_missing_during_retrieval_never_sends_partial_comparison():
    repository = FakeKnowledgeRepository([
        _entry(13, "灵山大佛", "大佛"),
        _entry(16, "五印坛城", "坛城"),
    ])
    # Both targets resolve initially, but one is unavailable at retrieval time.
    rag = RecordingRAGService({13: "灵山大佛"})
    pipeline, _, llm = _build_pipeline(repository, rag=rag)
    events = _run(pipeline, query="灵山大佛和五印坛城有什么区别？")
    assert rag.calls
    assert llm.received == []
    assert not any(event.type == "sources" for event in events)
    assert events[-1].type == "done"
    assert events[-1].data["hit_level"] == "rag_insufficient"


def test_intent_router_keeps_comparison_questions_out_of_static_route() -> None:
    router = IntentRouter()
    for query in (
        "比较灵山大佛和五印坛城的路线区别",
        "灵山大佛和五印坛城哪个更值得走这条路线？",
        "对比灵山大佛与五印坛城，推荐路线怎么安排？",
    ):
        decision = router.detect(
            query,
            SelectionContext(mode="route", route_id="route_001", available_hours=2),
        )
        assert decision.intent == "static_qa"
        assert is_comparison_query(query) is True

    assert router.detect("这条路线怎么走？").intent == "static_route"
    assert is_navigation_query("灵山大佛怎么走") is True


@pytest.mark.parametrize(
    "query",
    [
        "比较灵山大佛、灵山梵宫、九龙灌浴、五印坛城、五明桥、梵天花海和五灯湖有什么区别？",
        "灵山大佛、灵山梵宫、九龙灌浴、五印坛城、五明桥、梵天花海和五灯湖哪个更值得看？",
    ],
)
def test_seven_attractions_over_top_k_clarify_instead_of_silently_truncating(query) -> None:
    names = [
        (13, "灵山大佛", "大佛"),
        (16, "五印坛城", "坛城"),
        (42, "灵山梵宫", "梵宫"),
        (51, "九龙灌浴", "灌浴"),
        (52, "五明桥", ""),
        (53, "梵天花海", ""),
        (54, "五灯湖", ""),
    ]
    repository = FakeKnowledgeRepository([_entry(*item) for item in names])
    titles = {item[0]: item[1] for item in names}
    faq = _faq_matcher(query)
    rag = RecordingRAGService(titles)
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(
        repository, rag=rag, llm=llm, faq_matcher=faq, guide_loop_session=object(),
    )

    events = _run(pipeline, query=query)

    answer = _text(events)
    assert events[-1].type == "done"
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "5" in answer and "缩小" in answer
    assert "FAQ 不应截走完整比较" not in answer
    assert rag.calls == []
    assert llm.received == []
    assert "comparison_exceeds_retrieval_limit" in _context(events)["warnings"]


def test_withdrawn_target_before_and_after_never_falls_back_to_single_faq_or_guide_loop(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    target = _entry(16, "五印坛城", "坛城")
    repository = FakeKnowledgeRepository([
        _entry(13, "灵山大佛", "大佛"),
        target,
        _entry(42, "灵山梵宫", "梵宫"),
    ])
    titles = {13: "灵山大佛", 16: "五印坛城", 42: "灵山梵宫"}
    rag = RecordingRAGService(titles)
    llm = RecordingLLMService()
    query = "灵山大佛和五印坛城有什么区别？"
    pipeline, _, _ = _build_pipeline(
        repository,
        rag=rag,
        llm=llm,
        faq_matcher=_faq_matcher(query, "大佛和坛城区别"),
        guide_loop_session=object(),
    )

    before = _run(pipeline, query=query)
    assert not any(event.type == "error" for event in before)
    assert before[-1].type == "done"
    assert _intent(before)["intent"] == "static_qa"
    assert rag.calls and rag.calls[-1][2].entry_ids == {13, 16}
    assert {doc.title for doc in llm.received[-1]["documents"]} == {"灵山大佛", "五印坛城"}
    assert _context(before)["selection"]["attraction_id"] is None
    assert calls == []
    assert "FAQ 不应截走完整比较" not in _text(before)

    # Withdraw the target from the published directory while keeping its history row.
    target.withdrawn_at = datetime.now(UTC)
    target.published_revision_id = None
    rag_calls_before = len(rag.calls)
    llm_calls_before = len(llm.received)

    after = _run(pipeline, query=query)
    answer = _text(after)
    assert after[-1].type == "done"
    assert after[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "已撤回" in answer and "确认" in answer
    assert "FAQ 不应截走完整比较" not in answer
    assert "GuideLoop 不应抢答" not in answer
    assert len(rag.calls) == rag_calls_before
    assert len(llm.received) == llm_calls_before
    assert calls == []
    assert "withdrawn_attraction_target" in _context(after)["warnings"]
    assert _context(after)["selection"]["attraction_id"] is None


def test_withdrawn_single_target_clarifies_without_single_faq_or_guide_loop(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    withdrawn = _entry(16, "五印坛城", "坛城", withdrawn=True)
    repository = FakeKnowledgeRepository([_entry(13, "灵山大佛", "大佛"), withdrawn])
    rag = RecordingRAGService({13: "灵山大佛"})
    llm = RecordingLLMService()
    query = "五印坛城开放时间"
    pipeline, _, _ = _build_pipeline(
        repository,
        rag=rag,
        llm=llm,
        faq_matcher=_faq_matcher(query),
        guide_loop_session=object(),
    )

    events = _run(pipeline, query=query, selection=SelectionContext(mode="attraction", attraction_id=13))
    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "已撤回" in answer and "不足" in answer
    assert rag.calls == [] and llm.received == [] and calls == []
    assert "FAQ 不应截走完整比较" not in answer


def test_no_catalog_comparison_never_falls_back_to_faq(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    repository = FakeKnowledgeRepository([])
    rag = RecordingRAGService({})
    llm = RecordingLLMService()
    query = "比较灵山大佛和五印坛城有什么区别"
    pipeline, _, _ = _build_pipeline(
        repository,
        rag=rag,
        llm=llm,
        faq_matcher=_faq_matcher(query, "灵山大佛和五印坛城有什么区别"),
        guide_loop_session=object(),
    )

    events = _run(pipeline, query=query)

    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "确认" in answer
    assert "FAQ 不应截走完整比较" not in answer
    assert "GuideLoop 不应抢答" not in answer
    assert rag.calls == [] and llm.received == [] and calls == []
    assert "comparison_targets_incomplete" in _context(events)["warnings"]


def test_missing_unknown_comparison_target_requests_confirmation_not_single_faq(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    repository = FakeKnowledgeRepository([_entry(13, "灵山大佛", "大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    llm = RecordingLLMService()
    query = "灵山大佛和未知景点有什么区别？"
    pipeline, _, _ = _build_pipeline(
        repository,
        rag=rag,
        llm=llm,
        faq_matcher=_faq_matcher(query),
        guide_loop_session=object(),
    )

    events = _run(pipeline, query=query)

    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "确认" in answer
    assert rag.calls == [] and llm.received == [] and calls == []
    assert "FAQ 不应截走完整比较" not in answer


def test_comparison_with_unconfirmed_image_keeps_explicit_multi_scope_without_hint() -> None:
    repository = FakeKnowledgeRepository([
        _entry(13, "灵山大佛", "大佛"),
        _entry(16, "五印坛城", "坛城"),
        _entry(42, "灵山梵宫", "梵宫"),
    ])
    rag = RecordingRAGService({13: "灵山大佛", 16: "五印坛城", 42: "灵山梵宫"})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm)

    events = _run(
        pipeline,
        query="灵山大佛和五印坛城有什么区别？",
        vision_context={
            "candidate_attractions": ["灵山梵宫"],
            "retrieval_query": "梵宫壁画",
        },
    )

    assert not any(event.type == "error" for event in events)
    assert events[-1].type == "done"
    scope = rag.calls[-1][2]
    assert scope is not None and scope.entry_ids == {13, 16}
    assert rag.calls[-1][0] == "灵山大佛和五印坛城有什么区别？"
    assert "梵宫壁画" not in rag.calls[-1][0]
    assert {doc.title for doc in llm.received[-1]["documents"]} == {"灵山大佛", "五印坛城"}
    assert "灵山梵宫" not in llm.received[-1]["query"]


def test_photo_comparison_without_named_targets_does_not_invent_or_answer_from_image(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    repository = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    rag = RecordingRAGService({13: "灵山大佛", 16: "五印坛城"})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm, guide_loop_session=object())

    events = _run(
        pipeline,
        query="照片里这两个景点哪个更值得看？",
        vision_context={"candidate_attractions": ["灵山大佛"], "retrieval_query": "大佛"},
    )

    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "确认" in answer
    assert rag.calls == [] and llm.received == [] and calls == []


def test_unconfirmed_photo_location_requires_confirmation_before_route_or_retrieval() -> None:
    repository = FakeKnowledgeRepository([_entry(42, "灵山梵宫", "梵宫")])
    rag = RecordingRAGService({42: "灵山梵宫"})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm)

    for query in ("照片里这是哪里？", "这个建筑怎么走？", "导航去照片里这个地方"):
        events = _run(
            pipeline,
            query=query,
            vision_context={"candidate_attractions": ["灵山梵宫"], "retrieval_query": "梵宫建筑"},
        )
        answer = _text(events)
        assert events[-1].type == "done"
        assert events[-1].data["hit_level"] == "rag_insufficient"
        assert "确认" in answer and ("照片" in answer or "图片" in answer)
        assert "推荐亲子轻松线" not in answer
        assert rag.calls == [] and llm.received == []


def test_confirmed_photo_location_still_uses_confirmed_published_entry() -> None:
    repository = FakeKnowledgeRepository([_entry(42, "灵山梵宫", "梵宫")])
    rag = RecordingRAGService({42: "灵山梵宫"})
    llm = RecordingLLMService()
    catalog = FakeCatalog([_catalog_entry()])
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm, catalog=catalog)

    events = _run(
        pipeline,
        query="照片里这是哪里？",
        vision_context={
            "retrieval_query": "藻井",
            "confirmation": {
                "site_id": "lingshan",
                "spot_code": "LS-01",
                "published_revision_id": "revision-1",
            },
        },
    )

    assert not any(event.type == "error" for event in events)
    assert rag.calls and rag.calls[-1][2].entry_ids == {42}
    assert llm.received and "灵山梵宫" in llm.received[-1]["query"]
    assert events[-1].type == "done"


def test_comparison_question_with_route_keywords_never_takes_static_route_fast_path() -> None:
    repository = FakeKnowledgeRepository([
        _entry(13, "灵山大佛", "大佛"),
        _entry(16, "五印坛城", "坛城"),
    ])
    rag = RecordingRAGService({13: "灵山大佛", 16: "五印坛城"})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm)

    events = _run(
        pipeline,
        query="比较灵山大佛和五印坛城的路线区别，推荐路线怎么安排？",
        selection=SelectionContext(mode="route", route_id="route_001", available_hours=2),
    )

    assert events[-1].type == "done"
    assert events[-1].data["hit_level"] != "static_route"
    assert _intent(events)["intent"] == "static_qa"
    assert rag.calls and rag.calls[-1][2].entry_ids == {13, 16}
    assert {doc.title for doc in llm.received[-1]["documents"]} == {"灵山大佛", "五印坛城"}
    assert "推荐亲子轻松线" not in _text(events)


def test_navigation_is_never_stolen_by_guide_loop(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    repository = FakeKnowledgeRepository([_entry(13, "灵山大佛", "大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm, guide_loop_session=object())

    for query in ("灵山大佛怎么走", "导航去灵山大佛"):
        events = _run(
            pipeline,
            query=query,
            selection=SelectionContext(mode="attraction", attraction_id=13),
            context={"last_subject": "灵山大佛"},
        )
        assert any(event.type in {"text", "error"} for event in events)
        assert "GuideLoop 不应抢答" not in _text(events)
        assert calls == []
        assert _intent(events)["intent"] in {"static_route", "static_qa"}


@pytest.mark.parametrize(
    "query",
    ["灵山大佛和梵宫在哪里", "灵山大佛和五印坛城在哪里"],
)
def test_no_catalog_multi_attraction_location_does_not_fall_back_to_faq(query) -> None:
    repository = FakeKnowledgeRepository([])
    rag = RecordingRAGService({})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(
        repository,
        rag=rag,
        llm=llm,
        faq_matcher=_faq_matcher(query),
    )

    events = _run(pipeline, query=query)

    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "确认" in answer
    assert "FAQ 不应截走完整比较" not in answer
    assert rag.calls == [] and llm.received == []
    warnings = _context(events)["warnings"]
    assert "missing_attraction_target" in warnings or "withdrawn_attraction_target" in warnings


def test_missing_second_attraction_in_non_comparison_query_is_not_single_fallback(monkeypatch) -> None:
    from app.services.guide_loop import publication

    calls = []

    async def fail_guide_loop(*args, **kwargs):
        calls.append((args, kwargs))
        return {"decision": "answer", "answer": "GuideLoop 不应抢答", "sources": []}

    monkeypatch.setattr(publication, "resolve_visitor_answer", fail_guide_loop)
    monkeypatch.setattr(publication, "resolve_public_answer", fail_guide_loop)

    repository = FakeKnowledgeRepository([_entry(13, "灵山大佛", "大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    llm = RecordingLLMService()
    query = "灵山大佛和五印坛城在哪里"
    pipeline, _, _ = _build_pipeline(
        repository,
        rag=rag,
        llm=llm,
        faq_matcher=_faq_matcher(query),
        guide_loop_session=object(),
    )

    events = _run(
        pipeline,
        query=query,
        selection=SelectionContext(mode="attraction", attraction_id=13),
    )

    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "不足" in answer and "确认" in answer
    assert rag.calls == [] and llm.received == [] and calls == []
    assert "FAQ 不应截走完整比较" not in answer


def test_unconfirmed_photo_navigation_with_named_attraction_still_requires_confirmation() -> None:
    repository = FakeKnowledgeRepository([_entry(13, "灵山大佛", "大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    llm = RecordingLLMService()
    pipeline, _, _ = _build_pipeline(repository, rag=rag, llm=llm)

    events = _run(
        pipeline,
        query="照片里的灵山大佛怎么走？",
        vision_context={"candidate_attractions": ["灵山大佛"], "retrieval_query": "大佛"},
    )

    answer = _text(events)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "确认" in answer
    assert rag.calls == [] and llm.received == []


@pytest.mark.parametrize("query", [
    "灵山大佛、五印坛城还是未知景点哪个更值得看？",
    "比较灵山大佛、五印坛城及未知景点的区别",
    "灵山大佛和未知景点在哪里",
    "介绍一下灵山大佛和未知景点",
    "未知景点和灵山大佛在哪里",
])
def test_unknown_additional_target_clarifies_in_pipeline(query):
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    pipeline, rag, llm = _build_pipeline(repo, faq_matcher=_faq_matcher(query))
    events = _run(pipeline, query=query)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "确认" in _text(events)
    assert not rag.calls and not llm.received


@pytest.mark.parametrize("query", ["灵山大佛和五印坛城有什么区别？", "介绍一下灵山大佛和五印坛城"])
def test_explicit_guide_loop_cannot_steal_multi_target(monkeypatch, query):
    from app.services.guide_loop import publication
    calls = []

    async def fake(*args, **kwargs):
        calls.append(1)
        return {"decision": "answer", "answer": "错误单目标回答", "sources": []}

    monkeypatch.setattr(publication, "resolve_public_answer", fake)
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    pipeline, rag, llm = _build_pipeline(repo, rag=RecordingRAGService({13: "灵山大佛", 16: "五印坛城"}), guide_loop_session=object())
    events = _run(pipeline, query=query, guide_loop={"poi_id": "p"})
    assert not calls
    assert rag.calls[-1][2].entry_ids == {13, 16}
    assert llm.received and "错误单目标回答" not in _text(events)


@pytest.mark.parametrize("query", ["你好和早上好", "介绍灵山大佛和它的历史", "灵山大佛的历史和文化介绍一下", "介绍一下灵山大佛和五印坛城"])
def test_ordinary_coordination_is_not_treated_as_missing_attraction(query):
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    pipeline, _, _ = _build_pipeline(repo)
    events = _run(pipeline, query=query)
    assert "missing_attraction_target" not in _context(events)["warnings"]


@pytest.mark.parametrize("query", [
    "对比灵山大佛和五印坛城：逐个写通行条件及停留多久；缺资料就说不清楚。",
    "请对比一下：灵山大佛和五印坛城。分别说明通行条件及停留多久。",
    "灵山大佛是不是有电梯，五印坛城有坡道？先纠正错误，再分别说明通行条件和未核验项。",
])
def test_comparison_attributes_and_later_instructions_are_not_additional_targets(query):
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    rag = RecordingRAGService({13: "灵山大佛", 16: "五印坛城"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag)

    events = _run(pipeline, query=query)

    assert events[-1].data["hit_level"] == "rag"
    assert rag.calls[-1][2].entry_ids == {13, 16}
    assert llm.received


def test_explicit_guide_loop_still_handles_single_target(monkeypatch):
    from app.services.guide_loop import publication

    async def fake(*args, **kwargs):
        return {"decision": "answer", "answer": "单目标已确认回答", "sources": []}

    monkeypatch.setattr(publication, "resolve_public_answer", fake)
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛")])
    pipeline, rag, llm = _build_pipeline(repo, guide_loop_session=object())
    events = _run(pipeline, query="介绍灵山大佛", guide_loop={"poi_id": "p"})
    assert "单目标已确认回答" in _text(events)
    assert not rag.calls and not llm.received


@pytest.mark.parametrize("query", [
    "灵山大佛和未知景点分别有哪些特色？",
    "灵山大佛和紫云阁在哪里？",
    "灵山大佛、五印坛城以及未知景点在哪里",
    "灵山大佛和五印坛城加未知景点有什么区别？",
    "灵山大佛和文化宫在哪里？",
    "未知园和灵山大佛分别有哪些特色？",
])
def test_unverified_coordinated_targets_never_take_single_path(monkeypatch, query):
    from app.services.guide_loop import publication
    calls = []

    async def fake(*args, **kwargs):
        calls.append(1)
        return {"decision": "answer", "answer": "单目标错误回答", "sources": []}

    monkeypatch.setattr(publication, "resolve_public_answer", fake)
    monkeypatch.setattr(publication, "resolve_visitor_answer", fake)
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    rag = RecordingRAGService({13: "灵山大佛", 16: "五印坛城"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag, faq_matcher=_faq_matcher(query), guide_loop_session=object())
    events = _run(pipeline, query=query, guide_loop={"poi_id": "p"})
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "确认" in _text(events)
    assert not calls and not rag.calls and not llm.received


@pytest.mark.parametrize("query", [
    "灵山大佛和它所在的山介绍一下",
    "灵山大佛和它的历史介绍一下",
    "灵山大佛和周边的交通介绍一下",
])
def test_relation_coordination_is_not_an_unknown_target(query):
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag)
    events = _run(pipeline, query=query)
    assert "missing_attraction_target" not in _context(events)["warnings"]
    assert rag.calls and llm.received


@pytest.mark.parametrize("query", [
    "灵山大佛，未知景点分别介绍一下",
    "灵山大佛，未知景点分别有什么特色",
    "灵山大佛,紫云阁各自有什么特色",
])
def test_comma_list_unknown_never_reaches_guide_loop(monkeypatch, query):
    from app.services.guide_loop import publication
    calls = []

    async def fake(*args, **kwargs):
        calls.append(1)
        return {"decision": "answer", "answer": "单目标错误回答", "sources": []}

    monkeypatch.setattr(publication, "resolve_public_answer", fake)
    monkeypatch.setattr(publication, "resolve_visitor_answer", fake)
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag, faq_matcher=_faq_matcher(query), guide_loop_session=object())
    events = _run(pipeline, query=query, guide_loop={"poi_id": "p"})
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "确认" in _text(events)
    assert not calls and not rag.calls and not llm.received


@pytest.mark.parametrize("query", [
    "灵山大佛与佛教的关系是什么",
    "灵山大佛和它周围的环境如何",
    "灵山大佛和我一起拍照可以吗",
    "灵山大佛和家人合影可以吗",
    "灵山大佛，适合什么时候去？",
    "灵山大佛，我想了解它的历史",
    "灵山大佛，拍照可以吗？",
    "灵山大佛，我想分别了解开放时间和门票",
])
def test_relation_action_and_comma_clause_are_not_missing_targets(query):
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag)
    events = _run(pipeline, query=query)
    assert "missing_attraction_target" not in _context(events)["warnings"]
    assert (rag.calls and llm.received) or events[-1].data["hit_level"] == "schedule_unverified"


@pytest.mark.parametrize("query", [
    "灵山大佛，紫云阁介绍一下",
    "介绍灵山大佛，紫云阁",
    "灵山大佛，紫云阁都有什么特色",
    "灵山大佛，紫云阁在哪里",
    "灵山大佛、五印坛城，紫云阁介绍一下",
])
@pytest.mark.parametrize("explicit_guide_loop", [True, False])
def test_ambiguous_comma_targets_clarify_before_guide_loop_or_rag(monkeypatch, query, explicit_guide_loop):
    from app.services.guide_loop import publication
    calls = []

    async def fake(*args, **kwargs):
        calls.append(1)
        return {"decision": "answer", "answer": "不完整的单目标回答", "sources": []}

    monkeypatch.setattr(publication, "resolve_public_answer", fake)
    monkeypatch.setattr(publication, "resolve_visitor_answer", fake)
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛"), _entry(16, "五印坛城")])
    rag = RecordingRAGService({13: "灵山大佛", 16: "五印坛城"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag, faq_matcher=_faq_matcher(query), guide_loop_session=object())
    kwargs = {"guide_loop": {"poi_id": "p"}} if explicit_guide_loop else {}
    events = _run(pipeline, query=query, **kwargs)
    assert events[-1].data["hit_level"] == "rag_insufficient"
    assert "确认" in _text(events)
    assert not calls and not rag.calls and not llm.received


def test_surrounding_transport_is_not_a_missing_target():
    query = "灵山大佛和周边交通方便吗"
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    pipeline, _, llm = _build_pipeline(repo, rag=rag)
    events = _run(pipeline, query=query)
    assert "missing_attraction_target" not in _context(events)["warnings"]
    assert rag.calls and llm.received


@pytest.mark.parametrize("query, expected_hit, expected_text", [
    ("灵山大佛，门票多少钱？", "ticket_unverified", "无法核实"),
    ("灵山大佛，开放时间是几点？", "schedule_unverified", "无法核实"),
    ("灵山大佛，带老人去方便吗？", None, None),
    ("灵山大佛，离入口远吗？", None, None),
    ("灵山大佛，乘车怎么去？", None, None),
])
def test_comma_single_attraction_questions_preserve_pipeline_answers(query, expected_hit, expected_text):
    repo = FakeKnowledgeRepository([_entry(13, "灵山大佛")])
    rag = RecordingRAGService({13: "灵山大佛"})
    pipeline, _, _ = _build_pipeline(repo, rag=rag)
    events = _run(pipeline, query=query)
    assert "missing_attraction_target" not in _context(events)["warnings"]
    assert events[-1].data["hit_level"] != "rag_insufficient"
    if expected_hit:
        assert events[-1].data["hit_level"] == expected_hit
        assert expected_text in _text(events)
    else:
        assert _text(events)
