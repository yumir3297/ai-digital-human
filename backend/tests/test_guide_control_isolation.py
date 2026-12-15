from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.chat import ChatRequest, ConversationContext, GuideNarrationControl
from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.qa.answer_knowledge_path_resolver import AnswerKnowledgePathResolution
from app.services.qa.cache import QACache
from app.services.qa.faq_matcher import FAQEntry, FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guide_control import build_guide_control_guidance
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.intent_router import IntentRouter
from app.services.llm.types import LLMStreamEvent
from app.services.qa.pipeline import QAPipeline
from app.services.qa.request_query_context import resolve_request_query_context
from app.services.qa.stream_turn_factory import StreamTurnFactory
from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.tts.stub import StubTTSService


class _DummyCacheRepo:
    def __init__(self) -> None:
        self.get_keys: list[str] = []
        self.set_keys: list[str] = []

    async def get(self, key):
        self.get_keys.append(key)
        return None

    async def set(self, key, _answer, _sources, _expires_at):
        self.set_keys.append(key)

    async def invalidate(self, _key=None):
        return None


class _DummyChatLogRepo:
    async def create(self, **kwargs):
        return SimpleNamespace(id=1, **kwargs)


class _RecordingRAG:
    def __init__(self) -> None:
        self.queries: list[tuple[str, str | None]] = []

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        del top_k, scope
        self.queries.append((query, normalized_query))
        return [
            RetrievedDocument(
                title="官方景点资料",
                content="五明桥的已发布资料。",
                snippet="五明桥的已发布资料。",
                source="official.docx",
                score=1.0,
            )
        ]


class _RecordingLLM:
    def __init__(self) -> None:
        self.queries: list[str] = []
        self.documents: list[list[RetrievedDocument]] = []

    async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
        del persona, audience, memory
        self.queries.append(query)
        self.documents.append(list(documents))
        yield LLMStreamEvent(type="content", text="五明桥的讲解。")
        yield LLMStreamEvent(type="finish", finish_reason="stop")


class _DummyGuidedSelector:
    async def resolve(self, _query, selection, _context):
        return ResolvedInteraction(
            selection=selection or SelectionContext(mode="free_chat"),
            scope=RetrievalScope(source_entry_id=getattr(selection, "attraction_id", None)),
            resolution_source="selection",
            active_subject="五明桥",
        )


class _RecordingKnowledgePath:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def resolve(self, **kwargs):
        self.calls.append(kwargs)
        allow_cache = kwargs["allow_cache"]
        return AnswerKnowledgePathResolution(
            faq_path=None,
            cache_allowed=allow_cache,
            cached_answer=None,
        )


def _faq_matcher(query: str, *, answer: str, sources: list[str]) -> FAQMatcher:
    matcher = FAQMatcher()
    matcher.add([
        FAQEntry(
            id="faq-1",
            category="游览",
            aliases=[query],
            answer=answer,
            sources=sources,
        )
    ])
    return matcher


def _pipeline(
    *,
    cache_repo=None,
    rag=None,
    llm=None,
    faq_matcher=None,
    record_knowledge_path=True,
):
    cache_repo = cache_repo or _DummyCacheRepo()
    pipeline = QAPipeline(
        query_rewriter=type("IdentityRewriter", (), {"rewrite": lambda self, text, _ctx=None: text})(),
        faq_matcher=faq_matcher or FAQMatcher(),
        qa_cache=QACache(cache_repo, ttl_seconds=60),
        rag_service=rag or _RecordingRAG(),
        llm_service=llm or _RecordingLLM(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=_DummyChatLogRepo(),
        guided_selector=_DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )
    if not record_knowledge_path:
        return pipeline, None
    knowledge_path = _RecordingKnowledgePath()
    pipeline.answer_knowledge_path_resolver = knowledge_path
    return pipeline, knowledge_path


def _guidance_request(**overrides):
    payload = {
        "query": "请依据已发布的景点资料介绍五明桥。",
        "session_id": "guide-control",
        "text_only": True,
        "selection": SelectionContext(mode="attraction", attraction_id=13),
        "guide_control": {
            "schema_version": "1",
            "style": "short_narration",
            "interests": ["history", "architecture"],
            "time_budget": "short",
            "weather_adaptation": "precipitation",
            "simulated": False,
        },
    }
    payload.update(overrides)
    return ChatRequest(**payload)


def _faq_request(*, guide_control=None, audience=None, query="怎么入园"):
    payload = {
        "query": query,
        "session_id": "guide-control-faq",
        "text_only": True,
        "selection": SelectionContext(mode="free_chat"),
        "guide_control": guide_control,
    }
    if audience is not None:
        payload["audience"] = audience
    return ChatRequest(**payload)


def _control_payload(**overrides):
    payload = {
        "schema_version": "1",
        "style": "short_narration",
        "interests": ["history"],
        "time_budget": "short",
        "weather_adaptation": "precipitation",
        "simulated": False,
    }
    payload.update(overrides)
    return payload


def _consume(pipeline, request):
    async def run():
        return [event async for event in pipeline.stream_chat(request)]

    return asyncio.run(run())


def _done(events):
    return next(event for event in events if event.type == "done")


def _sources(events) -> list[dict]:
    return next(event for event in events if event.type == "sources").data["docs"]


def test_control_schema_is_bounded_and_ignores_unknown_fields() -> None:
    control = GuideNarrationControl.model_validate({
        "style": "short_narration",
        "interests": ["history", "architecture"],
        "time_budget": "short",
        "weather_adaptation": "precipitation",
        "next_stop": "灵山大佛",
        "condition": "小雨",
    })

    assert not hasattr(control, "next_stop")
    assert not hasattr(control, "condition")
    with pytest.raises(ValidationError):
        GuideNarrationControl.model_validate({"interests": ["history", "nature", "culture", "food"]})


def test_old_requests_without_control_keep_existing_defaults() -> None:
    request = ChatRequest(query="灵山大佛有多高", session_id="legacy")

    assert request.guide_control is None
    assert request.context is None


def test_control_does_not_change_query_rewrite_or_intent_path() -> None:
    class CtxRecorder:
        def __init__(self) -> None:
            self.contexts: list[ConversationContext | None] = []

        def rewrite(self, text, context=None):
            self.contexts.append(context)
            return text

    resolved = ResolvedInteraction(
        selection=SelectionContext(mode="attraction", attraction_id=13),
        scope=RetrievalScope(source_entry_id=13),
        resolution_source="selection",
        active_subject="五明桥",
    )
    context = ConversationContext(last_subject="灵山大佛", history_summary="上一轮")
    plain = ChatRequest(
        query="请依据已发布的景点资料介绍五明桥。",
        session_id="plain",
        selection=SelectionContext(mode="attraction", attraction_id=13),
        context=context,
    )
    controlled = _guidance_request(context=context)

    plain_recorder = CtxRecorder()
    controlled_recorder = CtxRecorder()
    plain_context = resolve_request_query_context(
        plain, resolved, vision=None, query_rewriter=plain_recorder, intent_router=IntentRouter(),
    )
    controlled_context = resolve_request_query_context(
        controlled, resolved, vision=None, query_rewriter=controlled_recorder, intent_router=IntentRouter(),
    )

    assert plain_recorder.contexts == controlled_recorder.contexts
    assert plain_context.retrieval_query == controlled_context.retrieval_query
    assert plain_context.normalized_query == controlled_context.normalized_query
    assert plain_context.intent_decision.intent == controlled_context.intent_decision.intent
    assert "guide_control" not in controlled_context.retrieval_query
    assert "小雨" not in controlled_context.retrieval_query
    assert "灵山大佛" not in controlled_context.retrieval_query


def test_turn_factory_adds_guidance_without_weather_or_next_stop_facts() -> None:
    llm = _RecordingLLM()
    factory = StreamTurnFactory(
        llm_service=llm,
        streaming_tts_service=None,
        audio_worker=object(),
        adapt_tts_event=lambda _event: [],
        coerce_llm_event=lambda event: event,
    )
    guidance = build_guide_control_guidance(
        GuideNarrationControl(
            style="short_narration",
            interests=["history"],
            time_budget="short",
            weather_adaptation="precipitation",
        )
    )

    asyncio.run(_consume_factory(factory, llm, guidance))

    prompt = llm.queries[0]
    assert "系统表达要求" in prompt
    assert "约 45 秒" in prompt
    assert "小雨" not in prompt
    assert "灵山大佛" not in prompt


@pytest.mark.parametrize("style,budget", [
    ("short_narration", "extended"),
    ("full_narration", "short"),
    ("short_narration", "short"),
])
def test_short_control_wins_without_conflicting_length_instructions(style, budget) -> None:
    guidance = build_guide_control_guidance(GuideNarrationControl(style=style, time_budget=budget))
    assert "约 45 秒" in guidance
    assert "完整但简洁" not in guidance
    assert "可跳过的观察问题" in guidance
    assert "不得假设游客在现场" in guidance
    assert "不必凑足事实" in guidance


def test_full_control_uses_one_length_hint_and_no_control_keeps_legacy() -> None:
    guidance = build_guide_control_guidance(GuideNarrationControl(style="full_narration", time_budget="extended"))
    assert "完整但简洁" in guidance
    assert "约 45 秒" not in guidance
    assert build_guide_control_guidance(None) is None


async def _consume_factory(factory, llm, guidance) -> None:
    turn, _ = factory.create(
        query="请依据已发布的景点资料介绍五明桥。",
        documents=[],
        persona=None,
        audience=None,
        memory=None,
        confirmed_visual_title=None,
        vision_context_present=False,
        faq_documents_present=False,
        text_only=True,
        epoch_is_current=lambda: _always_true(),
        emotion_aware_query=lambda text: text,
        guide_control_guidance=guidance,
    )
    async for _ in turn.events():
        pass


async def _always_true() -> bool:
    return True


def test_controlled_pipeline_keeps_target_only_query_and_skips_shared_cache() -> None:
    cache_repo = _DummyCacheRepo()
    rag = _RecordingRAG()
    llm = _RecordingLLM()
    pipeline, knowledge_path = _pipeline(cache_repo=cache_repo, rag=rag, llm=llm)

    events = _consume(pipeline, _guidance_request())

    context_event = next(event for event in events if event.type == "context")
    intent_event = next(event for event in events if event.type == "intent")
    assert context_event.data["selection"]["attraction_id"] == 13
    assert context_event.data["conversation_context"]["last_subject"] == "五明桥"
    assert intent_event.data["intent"] == "static_qa"
    assert rag.queries == [("请依据已发布的景点资料介绍五明桥。", "请依据已发布的景点资料介绍五明桥。")]
    assert knowledge_path.calls[0]["allow_cache"] is False
    assert cache_repo.get_keys == []
    assert cache_repo.set_keys == []
    assert "guide_control" not in rag.queries[0][0]
    assert "小雨" not in llm.queries[0]
    assert "灵山大佛" not in llm.queries[0]
    assert "约 45 秒" in llm.queries[0]


def test_plain_request_keeps_shared_cache_enabled() -> None:
    cache_repo = _DummyCacheRepo()
    pipeline, knowledge_path = _pipeline(cache_repo=cache_repo)

    request = ChatRequest(
        query="请依据已发布的景点资料介绍五明桥。",
        session_id="plain",
        text_only=True,
        selection=SelectionContext(mode="attraction", attraction_id=13),
    )
    _consume(pipeline, request)

    assert knowledge_path.calls[0]["allow_cache"] is True
    assert cache_repo.set_keys


def test_controlled_request_keeps_direct_faq_fast_path_without_model_or_cache() -> None:
    query = "怎么入园"
    matcher = _faq_matcher(query, answer="您可以从东门入园。", sources=["官方FAQ"])
    cache_repo = _DummyCacheRepo()
    rag = _RecordingRAG()
    llm = _RecordingLLM()
    pipeline, _ = _pipeline(
        cache_repo=cache_repo,
        rag=rag,
        llm=llm,
        faq_matcher=matcher,
        record_knowledge_path=False,
    )

    events = _consume(pipeline, _faq_request(guide_control=_control_payload()))

    assert _done(events).data["hit_level"] == "faq_exact"
    assert _sources(events)[0]["source"] == "官方FAQ"
    assert rag.queries == []
    assert llm.queries == []
    assert cache_repo.get_keys == []
    assert cache_repo.set_keys == []


def test_controlled_styled_faq_reaches_generation_as_same_evidence() -> None:
    query = "怎么入园"
    answer = "您可以从东门入园，沿途经过五明桥。"
    matcher = _faq_matcher(query, answer=answer, sources=["官方FAQ"])
    cache_repo = _DummyCacheRepo()
    rag = _RecordingRAG()
    llm = _RecordingLLM()
    pipeline, _ = _pipeline(
        cache_repo=cache_repo,
        rag=rag,
        llm=llm,
        faq_matcher=matcher,
        record_knowledge_path=False,
    )

    events = _consume(
        pipeline,
        _faq_request(guide_control=_control_payload(), audience="child"),
    )

    assert rag.queries == []
    assert llm.queries
    assert "系统表达要求" in llm.queries[0]
    assert llm.documents[0][0].content == answer
    sources = _sources(events)
    assert [source["evidence_id"] for source in sources] == ["证据1"]
    assert sources[0]["source"] == "官方FAQ"
    assert _done(events).data["hit_level"] == "faq_exact_styled"
    assert cache_repo.get_keys == []
    assert cache_repo.set_keys == []


def test_plain_styled_faq_keeps_existing_generation_and_shared_cache_behavior() -> None:
    query = "怎么入园"
    answer = "您可以从东门入园，沿途经过五明桥。"
    matcher = _faq_matcher(query, answer=answer, sources=["官方FAQ"])
    cache_repo = _DummyCacheRepo()
    llm = _RecordingLLM()
    pipeline, _ = _pipeline(
        cache_repo=cache_repo,
        llm=llm,
        faq_matcher=matcher,
        record_knowledge_path=False,
    )

    _consume(pipeline, _faq_request(audience="child"))

    assert llm.queries
    assert "系统表达要求" not in llm.queries[0]
    assert llm.documents[0][0].content == answer
    assert cache_repo.get_keys
    assert cache_repo.set_keys
