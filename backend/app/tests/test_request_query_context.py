from __future__ import annotations

from types import SimpleNamespace

from app.schemas.chat import ChatRequest, ConversationContext, VisionContext
from app.schemas.selection import SelectionContext
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.request_query_context import resolve_request_query_context
from app.services.rag.base import RetrievalScope


def _resolved(*, active_subject=None, selection=None):
    return ResolvedInteraction(
        selection=selection or SelectionContext(),
        scope=RetrievalScope(source_entry_id=12) if active_subject else None,
        resolution_source="history" if active_subject else "default",
        active_subject=active_subject,
    )


def test_vision_hint_enriches_retrieval_but_not_intent_or_inherited_context() -> None:
    class RecordingRewriter:
        def __init__(self):
            self.call = None

        def rewrite(self, query, context):
            self.call = (query, context)
            return f"normalized:{query}"

    class RecordingIntentRouter:
        def __init__(self):
            self.call = None

        def detect(self, query, selection):
            self.call = (query, selection)
            return SimpleNamespace(intent="static_qa", confidence=0.55, matched_keywords=())

    context = ConversationContext(last_subject="旧景点", history_summary="之前的对话")
    selection = SelectionContext(mode="attraction", attraction_id=12)
    request = ChatRequest(query="这是什么建筑", session_id="query-context", context=context, selection=selection)
    vision = VisionContext(retrieval_query="大佛莲花座造型")
    rewriter = RecordingRewriter()
    router = RecordingIntentRouter()

    resolved = resolve_request_query_context(
        request,
        _resolved(selection=selection),
        vision=vision,
        query_rewriter=rewriter,
        intent_router=router,
    )

    assert resolved.retrieval_query == "这是什么建筑\n大佛莲花座造型"
    assert resolved.normalized_query == "normalized:这是什么建筑\n大佛莲花座造型"
    assert rewriter.call == (resolved.retrieval_query, None)
    assert router.call == ("这是什么建筑", selection)
    assert resolved.intent_decision.intent == "static_qa"


def test_resolved_active_subject_replaces_context_subject_and_keeps_history_summary() -> None:
    context = ConversationContext(last_subject="之前景点", history_summary="游客问过交通")
    request = ChatRequest(query="还有什么看点", session_id="query-context-history", context=context)
    rewriter = SimpleNamespace(rewrite=lambda query, rewrite_context: (query, rewrite_context))
    router = SimpleNamespace(detect=lambda query, selection: SimpleNamespace(
        intent="static_qa", confidence=0.55, matched_keywords=(),
    ))

    resolved = resolve_request_query_context(
        request,
        _resolved(active_subject="灵山大佛"),
        vision=None,
        query_rewriter=rewriter,
        intent_router=router,
    )

    normalized_query, rewrite_context = resolved.normalized_query
    assert resolved.retrieval_query == "还有什么看点"
    assert normalized_query == "还有什么看点"
    assert rewrite_context == ConversationContext(
        last_subject="灵山大佛",
        history_summary="游客问过交通",
    )


def test_unscoped_text_request_reuses_conversation_context_object() -> None:
    context = ConversationContext(last_subject="灵山大佛", history_summary="文化讲解")
    request = ChatRequest(query="请展开讲讲", session_id="query-context-same", context=context)
    captured = {}

    def rewrite(query, rewrite_context):
        captured["call"] = (query, rewrite_context)
        return "normalized query"

    resolved = resolve_request_query_context(
        request,
        _resolved(),
        vision=None,
        query_rewriter=SimpleNamespace(rewrite=rewrite),
        intent_router=SimpleNamespace(detect=lambda *_: SimpleNamespace(
            intent="static_qa", confidence=0.55, matched_keywords=(),
        )),
    )

    assert resolved.retrieval_query == request.query
    assert captured["call"] == (request.query, context)


def test_explicit_query_attraction_ignores_conflicting_vision_hint() -> None:
    captured = {}

    def rewrite(query, rewrite_context):
        captured["rewrite"] = (query, rewrite_context)
        return f"normalized:{query}"

    def detect(query, selection):
        captured["intent"] = (query, selection)
        return SimpleNamespace(intent="static_qa", confidence=0.55, matched_keywords=())

    context = ConversationContext(last_subject="旧景点", history_summary="之前的对话")
    selection = SelectionContext(mode="attraction", attraction_id=9)
    request = ChatRequest(
        query="请介绍灵山大佛",
        session_id="query-context-conflict",
        context=context,
        selection=selection,
    )
    vision = VisionContext(
        candidate_attractions=["灵山梵宫"],
        retrieval_query="梵宫莲花穹顶",
    )
    resolved_interaction = ResolvedInteraction(
        selection=selection,
        scope=RetrievalScope(source_entry_id=9),
        resolution_source="query",
        active_subject="灵山大佛",
    )

    resolved = resolve_request_query_context(
        request,
        resolved_interaction,
        vision=vision,
        query_rewriter=SimpleNamespace(rewrite=rewrite),
        intent_router=SimpleNamespace(detect=detect),
    )

    assert resolved.retrieval_query == "请介绍灵山大佛"
    assert resolved.normalized_query == "normalized:请介绍灵山大佛"
    assert captured["rewrite"] == (
        "请介绍灵山大佛",
        ConversationContext(last_subject="灵山大佛", history_summary="之前的对话"),
    )
    assert captured["intent"] == ("请介绍灵山大佛", selection)


def test_confirmed_vision_hint_enriches_retrieval_with_confirmed_subject() -> None:
    captured = {}

    def rewrite(query, rewrite_context):
        captured["rewrite"] = (query, rewrite_context)
        return query

    request = ChatRequest(
        query="它建于什么时候",
        session_id="query-context-confirmed",
        context=ConversationContext(last_subject="旧景点", history_summary="之前聊过交通"),
    )
    vision = VisionContext(
        retrieval_query="梵宫穹顶",
        confirmation={
            "site_id": "lingshan",
            "spot_code": "LS-01",
            "published_revision_id": "revision-1",
        },
    )
    resolved = resolve_request_query_context(
        request,
        ResolvedInteraction(
            selection=SelectionContext(mode="attraction", attraction_id=42),
            scope=RetrievalScope(source_entry_id=42),
            resolution_source="selection",
            active_subject="灵山梵宫",
        ),
        vision=vision,
        query_rewriter=SimpleNamespace(rewrite=rewrite),
        intent_router=SimpleNamespace(
            detect=lambda query, selection: SimpleNamespace(
                intent="static_qa", confidence=0.55, matched_keywords=(),
            )
        ),
    )

    assert resolved.retrieval_query == "它建于什么时候\n梵宫穹顶"
    assert captured["rewrite"] == (
        "它建于什么时候\n梵宫穹顶",
        ConversationContext(last_subject="灵山梵宫", history_summary="之前聊过交通"),
    )


def test_explicit_query_matching_confirmed_attraction_keeps_vision_hint() -> None:
    captured = {}
    request = ChatRequest(
        query="请介绍灵山梵宫",
        session_id="query-context-same-confirmed",
        selection=SelectionContext(mode="attraction", attraction_id=42),
    )
    vision = VisionContext(
        retrieval_query="藻井壁画",
        confirmation={
            "site_id": "lingshan",
            "spot_code": "LS-01",
            "published_revision_id": "revision-1",
        },
    )
    selection = SelectionContext(mode="attraction", attraction_id=42)
    resolved_interaction = ResolvedInteraction(
        selection=selection,
        scope=RetrievalScope(source_entry_id=42),
        resolution_source="query",
        active_subject="灵山梵宫",
    )

    resolved = resolve_request_query_context(
        request,
        resolved_interaction,
        vision=vision,
        query_rewriter=SimpleNamespace(
            rewrite=lambda query, context: captured.setdefault("call", (query, context))[0]
        ),
        intent_router=SimpleNamespace(
            detect=lambda query, selection: SimpleNamespace(
                intent="static_qa", confidence=0.55, matched_keywords=(),
            )
        ),
        confirmed_visual_title="灵山梵宫",
    )

    assert resolved.retrieval_query == "请介绍灵山梵宫\n藻井壁画"
    assert captured["call"][0] == "请介绍灵山梵宫\n藻井壁画"
    assert captured["call"][1] == ConversationContext(
        last_subject="灵山梵宫", history_summary=None,
    )


def test_explicit_query_without_authoritative_confirmation_drops_vision_hint() -> None:
    request = ChatRequest(
        query="请介绍灵山梵宫",
        session_id="query-context-unconfirmed-match",
        selection=SelectionContext(mode="attraction", attraction_id=42),
    )
    vision = VisionContext(
        retrieval_query="藻井壁画",
        confirmation={
            "site_id": "lingshan",
            "spot_code": "LS-01",
            "published_revision_id": "revision-1",
        },
    )
    selection = SelectionContext(mode="attraction", attraction_id=42)
    resolved = resolve_request_query_context(
        request,
        ResolvedInteraction(
            selection=selection,
            scope=RetrievalScope(source_entry_id=42),
            resolution_source="query",
            active_subject="灵山梵宫",
        ),
        vision=vision,
        query_rewriter=SimpleNamespace(rewrite=lambda query, context: query),
        intent_router=SimpleNamespace(
            detect=lambda query, selection: SimpleNamespace(
                intent="static_qa", confidence=0.55, matched_keywords=(),
            )
        ),
    )

    assert resolved.retrieval_query == "请介绍灵山梵宫"
