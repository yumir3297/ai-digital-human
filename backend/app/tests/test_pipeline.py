import asyncio
from types import SimpleNamespace
from pathlib import Path

from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.cache import QACache
from app.services.qa.faq_matcher import FAQEntry, FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.intent_router import IntentRouter
from app.services.qa.pipeline import QAPipeline
from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.rag.query_rewriter import QueryRewriter
from app.services.tts.stub import StubTTSService
from app.services.tts.streaming import StreamingTTSEvent


class DummyCacheRepo:
    def __init__(self):
        self.set_keys = []

    async def get(self, normalized_query):
        return None

    async def set(self, normalized_query, answer, sources, expires_at):
        self.set_keys.append(normalized_query)
        return None

    async def invalidate(self, normalized_query=None):
        return None


class DummyChatLogRepo:
    async def create(self, **kwargs):
        return SimpleNamespace(id=1, **kwargs)


class DummyRAGService:
    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        del query, normalized_query, top_k, scope
        return []


class DummyRouteRepository:
    class Route:
        id = "route_001"
        title = "亲子轻松线"
        duration_label = "2小时"
        route_plan = "入口 -> 灵山大佛 -> 梵宫"
        guide_points_json = "[]"
        experiences_json = "[]"
        source = "官方路线模板"
        tags = "亲子|家庭|互动"

    async def list_all(self):
        return [self.Route()]


class DummyKnowledgeRepository:
    class Entry:
        def __init__(self, item_id, title, aliases=""):
            self.id = item_id
            self.title = title
            self.aliases = aliases

    def list_by_category(self, category):
        del category
        return [
            self.Entry(13, "灵山大佛", "大佛"),
            self.Entry(15, "梵宫", ""),
        ]


class RecordingBlindSpotTracker:
    def __init__(self):
        self.calls = []

    async def record(self, **kwargs):
        self.calls.append(kwargs)


class DummyGuidedSelector:
    async def resolve(self, query, selection, context):
        del query, context
        return ResolvedInteraction(
            selection=selection or SelectionContext(),
            scope=RetrievalScope(subject_entry_id=13) if selection and selection.attraction_id else None,
            resolution_source="selection" if selection else "default",
            active_subject="灵山大佛" if selection and selection.attraction_id else None,
        )


class RecordingRAGService:
    def __init__(self):
        self.scopes = []

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        del query, normalized_query, top_k
        self.scopes.append(scope)
        return [
            RetrievedDocument(
                title="官方景点",
                content="官方证据",
                snippet="官方证据",
                source="official.docx",
                score=1.0,
            )
        ]


class DummyLLMService:
    def __init__(self):
        self.received = []

    async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
        from app.services.llm.types import LLMStreamEvent

        self.received.append(
            {
                "query": query,
                "documents": list(documents),
                "persona": persona,
                "audience": audience,
                "memory": memory,
            }
        )
        yield LLMStreamEvent(type="content", text="基于官方证据回答。")
        yield LLMStreamEvent(type="finish", finish_reason="stop")


class FakeStreamingTTSSession:
    def __init__(self):
        self.events = asyncio.Queue()
        self.sent_text = []
        self.closed = False

    async def connect(self):
        return None

    async def send_text(self, text):
        self.sent_text.append(text)
        await self.events.put(StreamingTTSEvent(type="audio_chunk", data=b"\x00\x00" * 20))
        await self.events.put(StreamingTTSEvent(type="word_timestamps", data={
            "words": [{"text": "答", "begin_time": 0, "end_time": 100}],
            "characters": sum(len(item) for item in self.sent_text),
            "sentence_index": 0,
        }))

    async def finish(self):
        await self.events.put(StreamingTTSEvent(type="done"))

    async def receive(self, timeout=None):
        del timeout
        return await self.events.get()

    async def close(self):
        self.closed = True


class FakeStreamingTTSService:
    def __init__(self):
        self.session = FakeStreamingTTSSession()

    def create_session(self):
        return self.session


class FallbackLLMService:
    async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
        del query, documents, persona, audience, memory
        from app.services.llm.types import LLMStreamEvent

        yield LLMStreamEvent(type="content", text="证据降级回答。[证据1]")
        yield LLMStreamEvent(type="finish", finish_reason="fallback_http_429")


class DummyVisitorMemoryRepo:
    """替身仓储：只替换 I/O，不替换记忆解码与提示词构建（那是真实代码）。"""

    def __init__(self, memory=None):
        self.memory = memory
        self.recorded = []

    async def get(self, visitor_id, *, site_id="default"):
        return self.memory

    async def record_visit(self, **kwargs):
        self.recorded.append(kwargs)
        return self.memory


def _memory_row(**overrides):
    from app.models.visitor_memory import VisitorMemory

    values = {
        "visitor_id": "v-1",
        "site_id": "default",
        "visited_attractions": '["灵山大佛"]',
        "preference_tags": "[]",
        "narration_audience": "child",
        "visit_count": 2,
        "last_session_id": "s-0",
    }
    values.update(overrides)
    return VisitorMemory(**values)


async def collect_events():
    matcher = FAQMatcher()
    matcher.load_from_file(Path(__file__).resolve().parents[3] / "data" / "processed" / "faq_entries.json")
    from app.core.config import get_settings

    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=matcher,
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=DummyRAGService(),
        llm_service=OpenAICompatibleLLMService(get_settings()),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    events = []
    async for event in pipeline.stream_chat(
        ChatRequest(query="灵山大佛有多高", session_id="test-session", text_only=True),
    ):
        events.append(event.type)
    return events


def test_pipeline_faq_path_emits_done() -> None:
    events = asyncio.run(collect_events())

    assert "status" in events
    assert "context" in events
    assert "text" in events
    assert "followups" in events
    assert "done" in events


def test_pipeline_passes_resolved_scope_and_uses_selection_cache_key() -> None:
    cache_repository = DummyCacheRepo()
    rag_service = RecordingRAGService()
    llm_service = DummyLLMService()
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(cache_repository, ttl_seconds=60),
        rag_service=rag_service,
        llm_service=llm_service,
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    async def run():
        events = []
        async for event in pipeline.stream_chat(
            ChatRequest(
                query="有什么特色",
                session_id="selection-pipeline",
                text_only=True,
                selection=SelectionContext(mode="attraction", attraction_id=13),
            )
        ):
            events.append(event)
        return events

    events = asyncio.run(run())

    assert events[0].type == "context"
    assert events[0].data["selection"]["attraction_id"] == 13
    assert events[0].data["conversation_context"]["last_subject"] == "灵山大佛"
    assert rag_service.scopes == [RetrievalScope(subject_entry_id=13)]
    source_event = next(event for event in events if event.type == "sources")
    assert source_event.data["docs"][0]["evidence_id"] == "证据1"
    assert len(cache_repository.set_keys) == 1
    assert cache_repository.set_keys[0].startswith("qa:v9:")
    assert events[-2].type == "followups"
    assert 2 <= len(events[-2].data["items"]) <= 4
    assert events[-1].type == "done"
    # 受众必须一路透传到 LLM（未指定 == adult）
    assert llm_service.received[-1]["audience"] == "adult"


def test_pipeline_stops_streaming_and_does_not_cache_when_epoch_changes() -> None:
    class ChangingVisibility:
        reads = 0

        async def read_epoch(self):
            self.reads += 1
            # Capture, retrieval checks, and first stream iteration see epoch 1;
            # the next stream iteration observes a concurrent withdrawal.
            return 1 if self.reads <= 5 else 2

    cache_repository = DummyCacheRepo()
    pipeline = _build_test_pipeline(
        rag_service=RecordingRAGService(),
        visibility_service=ChangingVisibility(),
        qa_cache=QACache(cache_repository, ttl_seconds=60),
    )

    events = asyncio.run(_collect_pipeline_events(pipeline))

    assert any(event.type == "text_chunk" for event in events)
    assert not any(event.type == "text" and event.data.get("is_complete") for event in events)
    assert events[-1].type == "error"
    assert cache_repository.set_keys == []


async def _collect_pipeline_events(pipeline):
    events = []
    async for event in pipeline.stream_chat(
        ChatRequest(
            query="有什么特色",
            session_id="withdraw-during-stream",
            text_only=True,
            selection=SelectionContext(mode="attraction", attraction_id=13),
        )
    ):
        events.append(event)
    return events


def test_pipeline_forwards_child_audience_to_llm_and_cache_key() -> None:
    cache_repository = DummyCacheRepo()
    llm_service = DummyLLMService()
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(cache_repository, ttl_seconds=60),
        rag_service=RecordingRAGService(),
        llm_service=llm_service,
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    def run(audience):
        async def scenario():
            events = []
            async for event in pipeline.stream_chat(
                ChatRequest(
                    query="有什么特色",
                    session_id=f"audience-{audience}",
                    text_only=True,
                    selection=SelectionContext(mode="attraction", attraction_id=13),
                    audience=audience,
                )
            ):
                events.append(event)
            return events

        return asyncio.run(scenario())

    cache_repository.set_keys.clear()
    run("child")
    assert llm_service.received[-1]["audience"] == "child"
    child_keys = set(cache_repository.set_keys)

    cache_repository.set_keys.clear()
    run("expert")
    assert llm_service.received[-1]["audience"] == "expert"
    expert_keys = set(cache_repository.set_keys)

    assert child_keys and expert_keys
    assert child_keys.isdisjoint(expert_keys), "不同受众不得共用缓存键"


def test_pipeline_persists_answer_version_and_generated_speech_profile():
    class RecordingRepository:
        async def create(self, **kwargs):
            self.created = kwargs
            return SimpleNamespace(id=1, **kwargs)

    profile = {
        "provider": "bailian",
        "model": "cosyvoice-v3-flash",
        "voice_preset": "deep-male",
        "voice_id": "longsanshu_v3",
        "format": "mp3",
        "sample_rate": 24000,
        "rate": 100,
        "profile_hash": "profile-hash",
    }
    repository = RecordingRepository()
    pipeline = _build_test_pipeline(speech_profile=profile, chat_log_repository=repository)
    request = ChatRequest(
        query="问题",
        session_id="speech-profile-session",
        tts_voice="deep-male",
    )

    asyncio.run(pipeline._persist_interaction(
        session_id=request.session_id,
        raw_query=request.query,
        normalized_query=request.query,
        answer="持久保存的回答",
        sources=[],
        hit_level="rag",
        latency_ms=1,
        request=request,
    ))

    metadata = repository.created["speech_metadata"]
    assert metadata["answer_version"]
    assert metadata["profile_hash"] == "profile-hash"
    assert metadata["voice_preset"] == "deep-male"
    assert metadata["voice_id"] == "longsanshu_v3"


def _build_test_pipeline(**overrides):
    kwargs = dict(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=RecordingRAGService(),
        llm_service=DummyLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )
    kwargs.update(overrides)
    return QAPipeline(**kwargs)


def test_done_event_uses_configured_llm_provider_not_hardcoded_name():
    async def scenario():
        pipeline = _build_test_pipeline(llm_provider_name="custom-compatible")
        events = [event async for event in pipeline.stream_chat(
            ChatRequest(query="介绍景点", session_id="provider-test", text_only=True))]
        done = next(event for event in events if event.type == "done")
        assert done.data["provider"] == "custom-compatible"
    asyncio.run(scenario())


def test_opening_hours_do_not_return_unverified_faq_as_current():
    matcher = FAQMatcher()
    matcher.add([FAQEntry(id="hours", category="开放信息", aliases=["大照壁开放时间"],
                          answer="全天开放，无时间限制", sources=["旧资料"])])
    async def scenario():
        pipeline = _build_test_pipeline(faq_matcher=matcher)
        events = [event async for event in pipeline.stream_chat(
            ChatRequest(query="大照壁开放时间", session_id="hours", text_only=True))]
        text = "".join(str(event.data.get("text", "")) for event in events if event.type == "text")
        assert "全天开放" not in text
        assert "官方" in text
    asyncio.run(scenario())


def test_stale_explicit_attraction_does_not_fall_back_to_other_subject():
    class StaleSelector:
        async def resolve(self, query, selection, context):
            return ResolvedInteraction(selection=SelectionContext(), scope=RetrievalScope(source_entry_id=99),
                resolution_source="history", active_subject="旧景点", warnings=("invalid_attraction_id",))
    async def scenario():
        rag = RecordingRAGService()
        pipeline = _build_test_pipeline(guided_selector=StaleSelector(), rag_service=rag)
        events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍当前景点", session_id="stale",
            text_only=True, selection=SelectionContext(mode="attraction", attraction_id=13)))]
        assert any(event.type == "error" and event.data.get("code") == "attraction_selection_stale" for event in events)
        assert not any(event.type == "text" for event in events)
        assert rag.scopes == []
    asyncio.run(scenario())


def test_schedule_guard_speaks_only_the_unverified_notice():
    pipeline = _build_test_pipeline(streaming_tts_service=FakeStreamingTTSService())
    events = _run_turn(pipeline, query="九龙灌浴演出时间", text_only=False, selection=None)
    final_text = next(event.data["text"] for event in events if event.type == "text")
    spoken = [event.data["text"] for event in events if event.type == "audio"]
    assert "官方" in final_text
    assert spoken == [final_text]
    assert events[-1].data["hit_level"] == "schedule_unverified"
    assert events[-1].data["provider"] == "local"
    assert events[-1].data["degraded"] is True


def test_ticket_prices_do_not_return_unverified_faq():
    matcher = FAQMatcher()
    matcher.add([FAQEntry(id="ticket", category="票务", aliases=["门票价格"],
                          answer="成人票100元", sources=["旧资料"])])
    events = _run_turn(_build_test_pipeline(faq_matcher=matcher), query="门票价格", text_only=True, selection=None)
    final = next(event.data["text"] for event in events if event.type == "text")
    assert "100元" not in final
    assert "官方" in final
    assert events[-1].data["degraded"] is True


def test_train_ticket_query_is_not_mislabeled_as_scenic_admission():
    events = _run_turn(_build_test_pipeline(), query="无锡火车票价是多少", text_only=True, selection=None)
    final = next(event.data["text"] for event in events if event.type == "text")
    assert "门票" not in final
    assert "官方" in final


def test_attraction_scoped_query_does_not_use_unscoped_faq():
    matcher = FAQMatcher()
    matcher.add([FAQEntry(id="general-location", category="实用信息", aliases=["景区位置"],
                          answer="通用景区位置", sources=["通用资料"])])
    rag = RecordingRAGService()
    pipeline = _build_test_pipeline(faq_matcher=matcher, rag_service=rag)
    async def scenario():
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="景区位置", session_id="scoped-faq", text_only=True,
            selection=SelectionContext(mode="attraction", attraction_id=13)))]
        text = "".join(event.data.get("text", "") for event in events if event.type == "text")
        assert "通用景区位置" not in text
        assert rag.scopes == [RetrievalScope(source_entry_id=13)]
    asyncio.run(scenario())


def test_published_source_identifiers_survive_stream_log_and_cached_answer():
    import json
    from sqlalchemy import select
    from app.models.chat_log import ChatLog
    from app.repositories.chat_log import ChatLogRepository
    from app.repositories.qa_cache import QACacheRepository
    from app.tests.async_db import open_test_session

    class PublishedRag:
        async def retrieve(self, *args, **kwargs):
            return [RetrievedDocument(title="景点", content="资料", snippet="资料", source="资料来源",
                                      score=1.0, entry_id=42, revision_id="revision-123", chunk_id="chunk-42")]

    async def scenario():
        engine, db = await open_test_session()
        try:
            def new_pipeline():
                return _build_test_pipeline(rag_service=PublishedRag(),
                    chat_log_repository=ChatLogRepository(db),
                    qa_cache=QACache(QACacheRepository(db), ttl_seconds=60))
            request = ChatRequest(query="介绍景点", session_id="trace-test", text_only=True)
            first = [event async for event in new_pipeline().stream_chat(request)]
            second = [event async for event in new_pipeline().stream_chat(request)]
            for events in (first, second):
                source = next(event.data["docs"][0] for event in events if event.type == "sources")
                assert source["entry_id"] == 42
                assert source["revision_id"] == "revision-123"
                assert source["chunk_id"] == "chunk-42"
            logs = (await db.scalars(select(ChatLog).order_by(ChatLog.id))).all()
            assert json.loads(logs[0].sources)[0]["entry_id"] == 42
            assert json.loads(logs[1].sources)[0]["revision_id"] == "revision-123"
            assert json.loads(logs[1].sources)[0]["chunk_id"] == "chunk-42"
            assert logs[1].hit_level == "cache"
        finally:
            await db.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_personal_memory_neither_reads_nor_writes_shared_answer_cache():
    class MemoryRepository:
        async def get(self, visitor_id):
            return SimpleNamespace(visitor_id=visitor_id, site_id="default", visit_count=2,
                visited_attractions='["私有偏好景点"]', preference_tags="[]", narration_audience="adult",
                first_seen_at=None, last_seen_at=None)
        async def record_visit(self, **kwargs): pass

    class MemoryLLM:
        async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
            yield "私人偏好内容" if memory else "通用回答"

    async def scenario():
        cache = QACache(DummyCacheRepo(), ttl_seconds=60)
        def pipeline():
            return _build_test_pipeline(qa_cache=cache, visitor_memory_repository=MemoryRepository(), llm_service=MemoryLLM())
        async def ask(query, visitor=None):
            events = [event async for event in pipeline().stream_chat(
                ChatRequest(query=query, session_id="cache-isolation", visitor_id=visitor, text_only=True))]
            return "".join(event.data.get("text", "") for event in events if event.type == "text")

        assert "通用回答" in await ask("介绍景点一")
        assert "私人偏好内容" in await ask("介绍景点一", "visitor-a")
        assert "私人偏好内容" in await ask("介绍景点二", "visitor-a")
        assert "私人偏好内容" not in await ask("介绍景点二")
    asyncio.run(scenario())


def test_different_personas_do_not_share_generated_answers():
    class PersonaLLM:
        async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
            yield f"角色内容：{persona}"

    async def scenario():
        cache = QACache(DummyCacheRepo(), ttl_seconds=60)
        async def ask(persona):
            pipeline = _build_test_pipeline(qa_cache=cache, llm_service=PersonaLLM())
            events = [event async for event in pipeline.stream_chat(
                ChatRequest(query="介绍景点", session_id="persona-test", persona=persona, text_only=True))]
            return "".join(event.data.get("text", "") for event in events if event.type == "text")
        assert "角色内容：hanfu" in await ask("hanfu")
        assert "角色内容：monk" in await ask("monk")
    asyncio.run(scenario())


def test_queries_with_same_retrieval_normalization_do_not_share_generated_answers():
    class EchoLLM:
        async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
            yield f"原始问题：{query}"

    async def scenario():
        cache = QACache(DummyCacheRepo(), ttl_seconds=60)
        async def ask(query):
            pipeline = _build_test_pipeline(qa_cache=cache, llm_service=EchoLLM())
            events = [event async for event in pipeline.stream_chat(
                ChatRequest(query=query, session_id="query-test", text_only=True))]
            return "".join(event.data.get("text", "") for event in events if event.type == "text")
        assert "请问介绍景点" in await ask("请问介绍景点")
        assert "请问介绍景点" not in await ask("介绍景点")
    asyncio.run(scenario())


def test_non_neutral_audio_context_does_not_reuse_neutral_cached_generation():
    from app.schemas.chat import EmotionContext
    class RecordingLLM:
        def __init__(self): self.queries = []
        async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
            self.queries.append(query)
            yield "景点介绍。"

    async def scenario():
        cache = QACache(DummyCacheRepo(), ttl_seconds=60)
        llm = RecordingLLM()
        async def ask(emotion=None):
            pipeline = _build_test_pipeline(qa_cache=cache, llm_service=llm)
            return [event async for event in pipeline.stream_chat(ChatRequest(
                query="介绍景点", session_id="emotion-cache", text_only=True, emotion_context=emotion))]
        await ask()
        events = await ask(EmotionContext(audio_emotion="anxious", audio_confidence=1, audio_source="audio"))
        assert next(event for event in events if event.type == "emotion").data["label"] == "anxious"
        assert len(llm.queries) == 2
        assert "服务表达要求" in llm.queries[-1]
    asyncio.run(scenario())


def test_shared_pipeline_keeps_emotion_state_isolated_between_concurrent_requests():
    from app.schemas.chat import EmotionContext

    gate = asyncio.Event()

    class GatedSelector(DummyGuidedSelector):
        def __init__(self):
            self.arrivals = 0

        async def resolve(self, query, selection, context):
            result = await super().resolve(query, selection, context)
            self.arrivals += 1
            if self.arrivals == 2:
                gate.set()
            await gate.wait()
            return result

    pipeline = _build_test_pipeline(guided_selector=GatedSelector())

    async def collect(emotion):
        return [
            event
            async for event in pipeline.stream_chat(ChatRequest(
                query="介绍景点",
                session_id=f"emotion-{emotion}",
                text_only=True,
                emotion_context=EmotionContext(
                    audio_emotion=emotion,
                    audio_confidence=1,
                    audio_source="audio",
                ),
            ))
        ]

    async def scenario():
        anxious, positive = await asyncio.gather(collect("anxious"), collect("positive"))
        anxious_event = next(event.data for event in anxious if event.type == "emotion")
        positive_event = next(event.data for event in positive if event.type == "emotion")
        assert anxious_event["label"] == "anxious"
        assert anxious_event["avatar_emotion"] == "sad"
        assert positive_event["label"] == "positive"
        assert positive_event["avatar_emotion"] == "happy"

    asyncio.run(scenario())


def test_shared_pipeline_keeps_visitor_memory_isolated_between_concurrent_requests():
    gate = asyncio.Event()

    class PerVisitorMemoryRepo:
        def __init__(self):
            self.arrivals = 0
            self.rows = {
                "visitor-a": _memory_row(visitor_id="visitor-a", visited_attractions='["灵山大佛"]'),
                "visitor-b": _memory_row(visitor_id="visitor-b", visited_attractions='["梵宫"]'),
            }

        async def get(self, visitor_id, *, site_id="default"):
            self.arrivals += 1
            if self.arrivals == 2:
                gate.set()
            await gate.wait()
            return self.rows[visitor_id]

        async def record_visit(self, **kwargs):
            return self.rows[kwargs["visitor_id"]]

    llm_service = DummyLLMService()
    pipeline = _build_test_pipeline(visitor_memory_repository=PerVisitorMemoryRepo(), llm_service=llm_service)

    async def collect(visitor_id):
        return [
            event
            async for event in pipeline.stream_chat(ChatRequest(
                query=f"介绍景点给{visitor_id}",
                session_id=f"session-{visitor_id}",
                visitor_id=visitor_id,
                text_only=True,
            ))
        ]

    async def scenario():
        await asyncio.gather(collect("visitor-a"), collect("visitor-b"))
        received_by_query = {item["query"]: item["memory"] for item in llm_service.received}
        assert "灵山大佛" in received_by_query["介绍景点给visitor-a"]
        assert "梵宫" not in received_by_query["介绍景点给visitor-a"]
        assert "梵宫" in received_by_query["介绍景点给visitor-b"]
        assert "灵山大佛" not in received_by_query["介绍景点给visitor-b"]

    asyncio.run(scenario())


def test_closing_chat_stream_resets_request_local_emotion_state():
    from app.schemas.chat import EmotionContext
    from app.services.emotion import EmotionLabel

    pipeline = _build_test_pipeline()

    async def scenario():
        stream = pipeline.stream_chat(ChatRequest(
            query="介绍景点",
            session_id="cancel-emotion",
            text_only=True,
            emotion_context=EmotionContext(
                audio_emotion="anxious",
                audio_confidence=1,
                audio_source="audio",
            ),
        ))
        await anext(stream)
        await stream.aclose()
        assert pipeline._active_emotion.label == EmotionLabel.NEUTRAL

    asyncio.run(scenario())


def test_closing_chat_stream_closes_the_active_llm_source():
    class BlockingLLMService:
        def __init__(self):
            self.started = asyncio.Event()
            self.closed = asyncio.Event()

        async def stream_generate(self, query, documents, *, persona=None, audience=None, memory=None):
            del query, documents, persona, audience, memory
            self.started.set()
            try:
                yield "部分回答"
                await asyncio.Event().wait()
            finally:
                self.closed.set()

    async def scenario():
        llm = BlockingLLMService()
        pipeline = _build_test_pipeline(llm_service=llm)
        stream = pipeline.stream_chat(ChatRequest(
            query="介绍一个没有 FAQ 快路径的问题",
            session_id="cancel-active-llm",
            text_only=True,
        ))
        async def advance_to_first_chunk():
            async for event in stream:
                if event.type == "text_chunk":
                    return
            raise AssertionError("the active LLM should emit a text chunk")

        await asyncio.wait_for(advance_to_first_chunk(), timeout=1)
        await asyncio.wait_for(llm.started.wait(), timeout=1)
        await stream.aclose()
        assert llm.closed.is_set(), "closing SSE must join the LLM source before returning"
        await asyncio.wait_for(llm.closed.wait(), timeout=1)

    asyncio.run(scenario())


def test_closing_chat_stream_closes_fast_path_event_source():
    from app.services.qa.stream_events import StreamEvent

    class BlockingFastPathFactory:
        def __init__(self):
            self.closed = asyncio.Event()

        def events(self, **_kwargs):
            async def source():
                try:
                    yield StreamEvent(type="text", data={"text": "回答"})
                    await asyncio.Event().wait()
                finally:
                    self.closed.set()

            return source()

    async def scenario():
        pipeline = _build_test_pipeline(faq_matcher=_faq_matcher())
        factory = BlockingFastPathFactory()
        pipeline.fast_path_answer_factory = factory
        stream = pipeline.stream_chat(ChatRequest(
            query="景区在哪里",
            session_id="cancel-fast-path",
            text_only=True,
        ))

        async for event in stream:
            if event.type == "text":
                break
        await stream.aclose()

        assert factory.closed.is_set(), "closing SSE must close the fast-path source before returning"

    asyncio.run(scenario())


def test_closing_chat_stream_closes_no_evidence_handler_source():
    from app.services.qa.stream_events import StreamEvent

    class BlockingFastPathFactory:
        def __init__(self):
            self.closed = asyncio.Event()
            self.calls = 0

        def events(self, **_kwargs):
            self.calls += 1
            async def source():
                try:
                    yield StreamEvent(type="text", data={"text": "无证据答复"})
                    await asyncio.Event().wait()
                finally:
                    self.closed.set()

            return source()

    async def scenario():
        pipeline = _build_test_pipeline(rag_service=DummyRAGService())
        factory = BlockingFastPathFactory()
        pipeline.fast_path_answer_factory = factory
        pipeline.no_evidence_answer_handler.fast_path_answer_factory = factory
        stream = pipeline.stream_chat(ChatRequest(
            query="一个没有检索证据的特殊问题",
            session_id="cancel-no-evidence",
            text_only=True,
        ))

        async for event in stream:
            if event.type == "text":
                break
        await stream.aclose()

        assert factory.calls == 1
        assert factory.closed.is_set(), "closing SSE must close the no-evidence source before returning"

    asyncio.run(scenario())


def _run_turn(pipeline, **request_overrides):
    request_kwargs = {
        "query": "有什么特色",
        "session_id": "s-1",
        "text_only": True,
        "selection": SelectionContext(mode="attraction", attraction_id=13),
    }
    request_kwargs.update(request_overrides)

    async def scenario():
        events = []
        async for event in pipeline.stream_chat(ChatRequest(**request_kwargs)):
            events.append(event)
        return events

    return asyncio.run(scenario())


def test_pipeline_injects_visitor_memory_and_records_visit() -> None:
    llm_service = DummyLLMService()
    memory_repo = DummyVisitorMemoryRepo(_memory_row())
    pipeline = _build_test_pipeline(
        llm_service=llm_service,
        visitor_memory_repository=memory_repo,
    )

    _run_turn(pipeline, visitor_id="v-1")

    memory_prompt = llm_service.received[-1]["memory"]
    assert memory_prompt is not None
    assert "【游客记忆】" in memory_prompt
    assert "欢迎回来" not in memory_prompt
    assert "已经游览过" not in memory_prompt
    assert "不代表游客实际来过" in memory_prompt
    assert "灵山大佛" in memory_prompt

    recorded = memory_repo.recorded[-1]
    assert recorded["visitor_id"] == "v-1"
    assert recorded["session_id"] == "s-1"
    assert recorded["attraction_title"] is None
    assert recorded["count_as_visit"] is False
    assert recorded["narration_audience"] == "adult"


def test_pipeline_without_visitor_id_never_touches_memory() -> None:
    llm_service = DummyLLMService()
    memory_repo = DummyVisitorMemoryRepo(_memory_row())
    pipeline = _build_test_pipeline(
        llm_service=llm_service,
        visitor_memory_repository=memory_repo,
    )

    _run_turn(pipeline)

    assert llm_service.received[-1]["memory"] is None
    assert memory_repo.recorded == []


def test_pipeline_forwards_streaming_tts_events_without_waiting_for_http_audio() -> None:
    streaming_tts = FakeStreamingTTSService()
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=RecordingRAGService(),
        llm_service=DummyLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        streaming_tts_service=streaming_tts,
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    async def run():
        return [
            event
            async for event in pipeline.stream_chat(
                ChatRequest(query="介绍灵山大佛", session_id="streaming-tts")
            )
        ]

    events = asyncio.run(run())
    event_types = [event.type for event in events]

    assert event_types.count("audio_chunk") == 2
    assert "audio" not in event_types
    assert streaming_tts.session.sent_text == ["基于官方证据回答。"]
    assert streaming_tts.session.closed is True
    assert event_types[-1] == "done"


def test_streaming_word_timestamps_event_converts_to_real_viseme_timeline() -> None:
    """词级时间戳必须原样驱动口型时间线，而不是退回 pypinyin 均匀估算。"""
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=DummyRAGService(),
        llm_service=DummyLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    event = StreamingTTSEvent(type="word_timestamps", data={
        "words": [
            {"text": "灵山", "begin_time": 0, "end_time": 200},
            {"text": "大佛", "begin_time": 200, "end_time": 500},
        ],
        "sentence_index": 2,
        "characters": 4,
    })

    sse_events = pipeline._handle_streaming_tts_event(event)

    assert len(sse_events) == 1
    assert sse_events[0].type == "audio_chunk"
    assert sse_events[0].data["sentence_index"] == 2
    timeline = sse_events[0].data["viseme_timeline"]
    # CosyVoice 字级时间戳：每个字一个词条，每词条一帧
    assert len(timeline) == 2
    assert timeline[0]["start"] == 0
    assert timeline[0]["end"] == 200   # 帧边界严格来自真实时间戳
    assert timeline[1]["start"] == 200
    assert timeline[-1]["end"] == 500  # 结束时间来自真实时间戳而非估算
    for frame in timeline:
        assert set(frame) == {"start", "end", "value", "form"}


def test_streaming_word_timestamps_event_carries_raw_word_timeline() -> None:
    """word_timestamps 必须同时下发原始逐字时间（word_timeline），供前端字幕逐字同步。"""
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=DummyRAGService(),
        llm_service=DummyLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    event = StreamingTTSEvent(type="word_timestamps", data={
        "words": [
            {"text": "灵山", "begin_time": 0, "end_time": 200},
            {"text": "大佛", "begin_time": 200, "end_time": 500},
        ],
        "sentence_index": 2,
        "characters": 4,
    })

    sse_events = pipeline._handle_streaming_tts_event(event)

    chunk = next(e for e in sse_events if e.type == "audio_chunk")
    # 原始逐字时间必须原样透传（text/begin_time/end_time），不得只转口型
    assert chunk.data["word_timeline"] == [
        {"text": "灵山", "begin_time": 0, "end_time": 200},
        {"text": "大佛", "begin_time": 200, "end_time": 500},
    ]


def test_streamed_audio_uses_the_provider_sample_rate() -> None:
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(), faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60), rag_service=DummyRAGService(),
        llm_service=DummyLLMService(), tts_service=StubTTSService(), avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(), guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )
    event = StreamingTTSEvent(type="audio_chunk", data=b"\0\0", sample_rate=16000)
    chunk = pipeline._handle_streaming_tts_event(event)[0]
    assert chunk.data["sample_rate"] == 16000


def test_pipeline_records_blind_spot_only_when_rag_has_no_evidence(caplog) -> None:
    import logging
    caplog.set_level(logging.INFO, logger="app.services.qa.pipeline")
    tracker = RecordingBlindSpotTracker()
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=DummyRAGService(),
        llm_service=DummyLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
        blind_spot_tracker=tracker,
    )

    async def run():
        events = []
        async for event in pipeline.stream_chat(
            ChatRequest(query="卫生间在哪里", session_id="blind-spot", text_only=True)
        ):
            events.append(event)
        return events

    events = asyncio.run(run())

    assert tracker.calls == [
        {
            "raw_query": "卫生间在哪里",
            "normalized_query": "卫生间在哪里",
            "category": "rag_no_docs",
        }
    ]
    assert events[-1].type == "done"
    assert "卫生间在哪里" not in caplog.text


def test_pipeline_does_not_cache_provider_fallback_answer() -> None:
    cache_repository = DummyCacheRepo()
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(cache_repository, ttl_seconds=60),
        rag_service=RecordingRAGService(),
        llm_service=FallbackLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    async def run():
        return [
            event
            async for event in pipeline.stream_chat(
                ChatRequest(query="讲解景点", session_id="fallback-cache", text_only=True)
            )
        ]

    events = asyncio.run(run())

    assert cache_repository.set_keys == []
    assert events[-1].type == "done"


def test_partial_model_interruption_marks_answer_incomplete() -> None:
    from app.services.llm.types import LLMStreamEvent

    class InterruptedLLM:
        async def stream_generate(self, *args, **kwargs):
            yield LLMStreamEvent(type="content", text="尚未讲完")
            yield LLMStreamEvent(type="finish", finish_reason="interrupted_network")

    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(), faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=RecordingRAGService(), llm_service=InterruptedLLM(),
        tts_service=StubTTSService(), avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(), guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    async def run():
        return [event async for event in pipeline.stream_chat(
            ChatRequest(query="讲解景点", session_id="interrupted", text_only=True)
        )]

    events = asyncio.run(run())
    final_text = next(event for event in events if event.type == "text")
    assert final_text.data["text"] == "尚未讲完"
    assert final_text.data["is_complete"] is False
    assert events[-1].type == "done"
    assert events[-1].data["completion"] == "incomplete"


def test_http_tts_preserves_sentence_order_when_later_synthesis_finishes_first() -> None:
    from app.services.tts.base import TTSAudio

    class SentencesLLM:
        async def stream_generate(self, *args, **kwargs):
            yield "第一句话。"
            await asyncio.sleep(0.002)
            yield "第二句话。"

    class OutOfOrderTTS:
        async def synthesize(self, text):
            await asyncio.sleep(0.02 if text.startswith("第一") else 0.001)
            return TTSAudio(base64_audio="AA==", duration_ms=100, provider="fake")

    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(), faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60), rag_service=RecordingRAGService(),
        llm_service=SentencesLLM(), tts_service=OutOfOrderTTS(), avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(), guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )

    async def run():
        return [event async for event in pipeline.stream_chat(
            ChatRequest(query="讲解景点", session_id="ordered-audio", text_only=False)
        )]

    events = asyncio.run(run())
    assert [event.data["text"] for event in events if event.type == "audio"] == ["第一句话。", "第二句话。"]


def test_stopping_generation_cancels_pending_http_tts() -> None:
    async def run():
        started = asyncio.Event()
        cancelled = asyncio.Event()

        class WaitingLLM:
            async def stream_generate(self, *args, **kwargs):
                yield "第一句话。"
                await asyncio.Event().wait()

        class WaitingTTS:
            async def synthesize(self, text):
                started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    cancelled.set()
                    raise

        pipeline = QAPipeline(
            query_rewriter=QueryRewriter(), faq_matcher=FAQMatcher(),
            qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60), rag_service=RecordingRAGService(),
            llm_service=WaitingLLM(), tts_service=WaitingTTS(), avatar_service=StubAvatarService(),
            chat_log_repository=DummyChatLogRepo(), guided_selector=DummyGuidedSelector(),
            followup_suggestions=FollowUpSuggestionService(),
        )

        async def consume():
            async for _ in pipeline.stream_chat(ChatRequest(query="讲解景点", session_id="stop-tts", text_only=False)):
                pass

        consumer = asyncio.create_task(consume())
        await asyncio.wait_for(started.wait(), timeout=1)
        consumer.cancel()
        try:
            await consumer
        except asyncio.CancelledError:
            pass
        assert cancelled.is_set()

    asyncio.run(run())


def test_closing_full_answer_stream_during_completion_cancels_tts_before_cache_and_persist():
    async def run():
        tts_started = asyncio.Event()
        tts_cancelled = asyncio.Event()
        completion_started = asyncio.Event()
        cache_repository = DummyCacheRepo()

        class WaitingTTS:
            async def synthesize(self, _text):
                tts_started.set()
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    tts_cancelled.set()
                    raise

        class RecordingChatLogs:
            def __init__(self):
                self.created = []

            async def create(self, **kwargs):
                self.created.append(kwargs)
                return SimpleNamespace(id=len(self.created), **kwargs)

        class RecordingCompletion:
            def __init__(self, delegate):
                self.delegate = delegate

            async def events(self, **kwargs):
                completion_started.set()
                async for event in self.delegate.events(**kwargs):
                    yield event

        class OneSentenceLLM:
            async def stream_generate(self, *args, **kwargs):
                yield "基于官方证据回答。"

        chat_logs = RecordingChatLogs()
        pipeline = _build_test_pipeline(
            llm_service=OneSentenceLLM(),
            tts_service=WaitingTTS(),
            qa_cache=QACache(cache_repository, ttl_seconds=60),
            chat_log_repository=chat_logs,
        )
        observed_completion = RecordingCompletion(pipeline.stream_completion)
        pipeline.stream_completion = observed_completion
        pipeline.stream_answer_orchestrator.completion = observed_completion

        async def consume():
            async for _ in pipeline.stream_chat(ChatRequest(
                query="讲解景点",
                session_id="cancel-completion-effects",
                text_only=False,
            )):
                pass

        consumer = asyncio.create_task(consume())
        await asyncio.wait_for(tts_started.wait(), timeout=1)
        await asyncio.wait_for(completion_started.wait(), timeout=1)
        consumer.cancel()
        try:
            await consumer
        except asyncio.CancelledError:
            pass

        assert tts_cancelled.is_set()
        assert cache_repository.set_keys == []
        assert chat_logs.created == []

    asyncio.run(run())


def test_first_http_tts_audio_is_emitted_while_llm_waits_for_next_sentence() -> None:
    async def run():
        release_llm = asyncio.Event()

        class PausedLLM:
            async def stream_generate(self, *args, **kwargs):
                yield "第一句话。"
                await release_llm.wait()
                yield "第二句话。"

        pipeline = QAPipeline(
            query_rewriter=QueryRewriter(), faq_matcher=FAQMatcher(),
            qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60), rag_service=RecordingRAGService(),
            llm_service=PausedLLM(), tts_service=StubTTSService(), avatar_service=StubAvatarService(),
            chat_log_repository=DummyChatLogRepo(), guided_selector=DummyGuidedSelector(),
            followup_suggestions=FollowUpSuggestionService(),
        )
        async def first_audio():
            async for event in pipeline.stream_chat(ChatRequest(query="讲解景点", session_id="early-audio", text_only=False)):
                if event.type == "audio":
                    release_llm.set()
                    return event.data["text"]

        assert await asyncio.wait_for(first_audio(), timeout=0.2) == "第一句话。"

    asyncio.run(run())


def test_direct_answer_preserves_text_when_sources_exist() -> None:
    answer = QAPipeline._ensure_inline_citations(
        "灵山大佛高88米。",
        [{"evidence_id": "证据1", "title": "灵山大佛"}],
    )

    assert answer == "灵山大佛高88米。"
    assert QAPipeline._ensure_inline_citations(answer, [{"evidence_id": "证据1"}]) == answer


def test_audio_event_contains_fallback_text_and_viseme_timeline() -> None:
    event = QAPipeline._build_audio_event(
        "灵山大佛。",
        "base64-audio",
        1200,
    )

    assert event.type == "audio"
    assert event.data["text"] == "灵山大佛。"
    assert event.data["base64"] == "base64-audio"
    assert event.data["duration_ms"] == 1200
    assert event.data["viseme_timeline"][0]["start"] == 0
    assert event.data["viseme_timeline"][-1]["end"] == 1200
    assert event.data["viseme_timeline"][-1]["value"] == 0.0


def test_pipeline_uses_backend_preset_route() -> None:
    pipeline = QAPipeline(
        query_rewriter=QueryRewriter(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(DummyCacheRepo(), ttl_seconds=60),
        rag_service=DummyRAGService(),
        llm_service=DummyLLMService(),
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=DummyChatLogRepo(),
        guided_selector=DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
        intent_router=IntentRouter(),
        knowledge_repository=DummyKnowledgeRepository(),
        route_repository=DummyRouteRepository(),
    )

    async def run():
        return [
            event
            async for event in pipeline.stream_chat(
                ChatRequest(
                    query="请根据天气和客流推荐一条亲子路线",
                    session_id="preset-route",
                    text_only=True,
                    selection=SelectionContext(mode="route", route_id="route_001", available_hours=2),
                )
            )
        ]

    events = asyncio.run(run())

    intent_event = next(event for event in events if event.type == "intent")
    text_event = next(event for event in events if event.type == "text")
    assert intent_event.data["intent"] == "static_route"
    assert "亲子轻松线" in text_event.data["text"]
    assert "客流" in text_event.data["text"]
    assert "现场" in text_event.data["text"]
    assert events[-1].type == "done"


def test_chat_route_respects_explicit_budget_before_keyword_preference():
    from types import SimpleNamespace
    class Routes:
        async def list_all(self):
            return [
                SimpleNamespace(id="route_001", title="亲子长线", tags="亲子", duration_label="6小时", route_plan="入口→大佛", source="模板", guide_points_json="[]", experiences_json="[]"),
                SimpleNamespace(id="route_002", title="短线", tags="", duration_label="2小时", route_plan="入口→梵宫", source="模板", guide_points_json="[]", experiences_json="[]"),
            ]
    async def scenario():
        pipeline = _build_test_pipeline(route_repository=Routes())
        answer, _ = await pipeline._build_static_route_answer(ChatRequest(
            query="亲子路线", session_id="route-budget", selection=SelectionContext(mode="route", available_hours=2)))
        assert "短线" in answer
        assert "亲子长线" not in answer
        natural, _ = await pipeline._build_static_route_answer(ChatRequest(
            query="两个小时的亲子路线", session_id="route-natural"))
        assert "短线" in natural
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="两个小时的亲子路线", session_id="route-natural-stream", text_only=True))]
        assert next(event for event in events if event.type == "intent").data["intent"] == "static_route"
        answer = next(event.data["text"] for event in events if event.type == "text")
        assert "短线" in answer and "亲子长线" not in answer
        assert events[-1].data["hit_level"] == "static_route"
    asyncio.run(scenario())


def test_chat_route_discloses_when_no_known_template_fits_budget():
    async def scenario():
        pipeline = _build_test_pipeline(route_repository=DummyRouteRepository())
        answer, _ = await pipeline._build_static_route_answer(ChatRequest(
            query="亲子路线", session_id="route-no-fit", selection=SelectionContext(mode="route", available_hours=1)))
        assert "暂无" in answer and "符合" in answer
        assert "1小时" in answer
    asyncio.run(scenario())


def test_chat_route_uses_clear_natural_language_time_budget():
    from app.services.qa.pipeline import _explicit_route_hours
    assert _explicit_route_hours("我只有两个小时，推荐亲子路线") == 2
    assert _explicit_route_hours("3小时的路线") == 3
    assert _explicit_route_hours("2小时或4小时路线") is None
    assert _explicit_route_hours("1.5小时路线") is None
    assert _explicit_route_hours("两三小时路线") is None
    assert _explicit_route_hours("2到4小时路线") is None
    assert _explicit_route_hours("半天路线") is None
    assert _explicit_route_hours("至少三小时的路线") is None
    assert _explicit_route_hours("三小时后到景区，推荐路线") is None
    assert _explicit_route_hours("一小时30分钟路线") is None
    assert _explicit_route_hours("3小时以上的路线") is None


def test_confirmed_vision_context_retrieves_only_from_the_confirmed_published_entry():
    class Catalog:
        async def list_for_site(self, site_id):
            assert site_id == "lingshan"
            return SimpleNamespace(entries=[SimpleNamespace(
                site_id="lingshan", spot_code="LS-01", published_revision_id="revision-1",
                entry_id="42", title="灵山梵宫",
            )])

    async def scenario():
        rag = RecordingRAGService()
        llm = DummyLLMService()
        pipeline = _build_test_pipeline(
            rag_service=rag, llm_service=llm,
            vision_catalog=Catalog(), vision_site_id="lingshan",
        )
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="请介绍这张照片里的建筑", session_id="vision-confirmed", text_only=True,
            vision_context={"confirmation": {
                "site_id": "lingshan", "spot_code": "LS-01",
                "published_revision_id": "revision-1",
            }},
        ))]

        assert rag.scopes == [RetrievalScope(source_entry_id=42)]
        assert "灵山梵宫" in llm.received[0]["query"]
        assert events[-1].type == "done"

    asyncio.run(scenario())


def test_unconfirmed_vision_context_does_not_keep_a_prior_attraction_scope():
    async def scenario():
        rag = RecordingRAGService()
        pipeline = _build_test_pipeline(
            rag_service=rag,
            guided_selector=DummyGuidedSelector(),
        )
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="请介绍这张照片里的建筑", session_id="vision-unconfirmed", text_only=True,
            selection=SelectionContext(mode="attraction", attraction_id=13),
            vision_context={"candidate_attractions": ["灵山梵宫"], "retrieval_query": "梵宫"},
        ))]

        assert rag.scopes == [None]
        context = next(event for event in events if event.type == "context")
        assert "vision_scope_unconfirmed" in context.data["warnings"]

    asyncio.run(scenario())


def test_stale_vision_confirmation_stops_before_rag_retrieval():
    class Catalog:
        async def list_for_site(self, site_id):
            assert site_id == "lingshan"
            return SimpleNamespace(entries=[SimpleNamespace(
                site_id="lingshan", spot_code="LS-01", published_revision_id="revision-current",
                entry_id="42", title="灵山梵宫",
            )])

    async def scenario():
        rag = RecordingRAGService()
        pipeline = _build_test_pipeline(
            rag_service=rag, vision_catalog=Catalog(), vision_site_id="lingshan",
        )
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="请介绍这张照片里的建筑", session_id="vision-stale", text_only=True,
            vision_context={"confirmation": {
                "site_id": "lingshan", "spot_code": "LS-01",
                "published_revision_id": "revision-old",
            }},
        ))]

        error = next(event for event in events if event.type == "error")
        assert error.data["code"] == "vision_confirmation_stale"
        assert rag.scopes == []

    asyncio.run(scenario())


def test_ambiguous_route_time_is_disclosed():
    async def scenario():
        pipeline = _build_test_pipeline(route_repository=DummyRouteRepository())
        answer, _ = await pipeline._build_static_route_answer(ChatRequest(
            query="1.5小时的亲子路线", session_id="route-unclear"))
        assert "未能确定" in answer
        assert "时间预算" in answer
    asyncio.run(scenario())


def test_conflicting_route_budgets_request_clarification():
    async def scenario():
        pipeline = _build_test_pipeline(route_repository=DummyRouteRepository())
        answer, sources = await pipeline._build_static_route_answer(ChatRequest(
            query="我有三个小时，推荐路线", session_id="route-conflict",
            selection=SelectionContext(mode="route", available_hours=2)))
        assert "2小时" in answer and "3小时" in answer
        assert "确认" in answer
        assert "重新选择" in answer
        assert sources == []
        events = [event async for event in pipeline.stream_chat(ChatRequest(
            query="我有三个小时，推荐路线", session_id="route-conflict-stream", text_only=True,
            selection=SelectionContext(mode="route", available_hours=2)))]
        assert events[-1].data["hit_level"] == "route_clarification"
        assert events[-1].data["provider"] == "local"
        updated, _ = await pipeline._build_static_route_answer(ChatRequest(
            query="推荐三小时路线", session_id="route-conflict",
            selection=SelectionContext(mode="route", available_hours=3)))
        assert "请确认" not in updated
    asyncio.run(scenario())


def _faq_matcher():
    matcher = FAQMatcher()
    matcher.add(
        [
            FAQEntry(
                id="faq-location",
                category="practical",
                aliases=["景区在哪里"],
                answer="灵山胜境位于无锡马山。",
                sources=["景区官方公告"],
            )
        ]
    )
    return matcher


def test_stale_bound_faq_stops_before_faq_or_shared_cache():
    class CurrentVisibility:
        async def read_epoch(self):
            return 2

    class ForbiddenCache:
        async def get(self, *_args, **_kwargs):
            raise AssertionError("stale FAQ request must not read shared cache")

    matcher = _faq_matcher()
    matcher.knowledge_epoch = 1
    pipeline = _build_test_pipeline(faq_matcher=matcher, visibility_service=CurrentVisibility(), qa_cache=ForbiddenCache())
    events = _run_turn(pipeline, query="景区在哪里", selection=None, audience="child")
    assert any(event.type == "error" for event in events)
    assert not any(event.type in ("text", "text_chunk", "done") for event in events)


def test_faq_fast_path_stays_llm_free_for_default_audience() -> None:
    llm_service = DummyLLMService()
    rag_service = RecordingRAGService()
    pipeline = _build_test_pipeline(
        faq_matcher=_faq_matcher(),
        llm_service=llm_service,
        rag_service=rag_service,
    )

    events = _run_turn(pipeline, query="景区在哪里", selection=None)

    assert llm_service.received == [], "默认受众下 FAQ 快路径不应调用 LLM"
    assert rag_service.scopes == [], "FAQ 命中不应触发 RAG 检索"
    text_event = next(event for event in events if event.type == "text")
    assert "无锡马山" in text_event.data["text"]
    assert events[-1].data["hit_level"] == "faq_exact"


def test_faq_path_restyles_through_llm_for_child_audience() -> None:
    llm_service = DummyLLMService()
    rag_service = RecordingRAGService()
    pipeline = _build_test_pipeline(
        faq_matcher=_faq_matcher(),
        llm_service=llm_service,
        rag_service=rag_service,
    )

    events = _run_turn(pipeline, query="景区在哪里", audience="child", selection=None)

    assert len(llm_service.received) == 1, "非默认受众下 FAQ 必须走 LLM 改写"
    assert llm_service.received[-1]["audience"] == "child"
    assert rag_service.scopes == [], "FAQ 命中仍不应触发 RAG 检索"

    documents = llm_service.received[-1]["documents"]
    assert len(documents) == 1, "FAQ 原文应作为唯一证据交给 LLM"
    assert "无锡马山" in documents[0].content

    assert events[-1].data["hit_level"] == "faq_exact_styled"


def test_faq_path_keeps_adult_on_fast_path_when_audience_is_adult() -> None:
    llm_service = DummyLLMService()
    pipeline = _build_test_pipeline(faq_matcher=_faq_matcher(), llm_service=llm_service)

    events = _run_turn(pipeline, query="景区在哪里", audience="adult", selection=None)

    assert llm_service.received == [], "adult 与未指定等价，不应触发 LLM"
    assert events[-1].data["hit_level"] == "faq_exact"


def test_faq_styled_answer_is_cached_under_audience_specific_key() -> None:
    cache_repository = DummyCacheRepo()
    pipeline = _build_test_pipeline(
        faq_matcher=_faq_matcher(),
        qa_cache=QACache(cache_repository, ttl_seconds=60),
        llm_service=DummyLLMService(),
    )

    _run_turn(pipeline, query="景区在哪里", audience="child", selection=None)

    assert len(cache_repository.set_keys) == 1
    assert cache_repository.set_keys[0].startswith("qa:v9:")


def test_faq_answer_survives_llm_outage_for_non_default_audience() -> None:
    """LLM 降级时不能把"服务暂不可用"甩给游客——FAQ 原文本身权威且完整，应回落原文。"""
    cache_repository = DummyCacheRepo()
    pipeline = _build_test_pipeline(
        faq_matcher=_faq_matcher(),
        qa_cache=QACache(cache_repository, ttl_seconds=60),
        llm_service=FallbackLLMService(),
    )

    events = _run_turn(pipeline, query="景区在哪里", audience="child", selection=None)

    text_event = next(event for event in events if event.type == "text")
    assert "无锡马山" in text_event.data["text"], "应回落 FAQ 原文"
    assert "证据降级回答" not in text_event.data["text"]

    assert events[-1].data["degraded"] is True
    assert events[-1].data["hit_level"] == "faq_exact_styled_llm_fallback"
    assert cache_repository.set_keys == [], "未按受众改写的答案不得写入受众专属缓存"


def test_interrupted_faq_restyle_never_speaks_discarded_partial_answer() -> None:
    from app.services.llm.types import LLMStreamEvent

    class InterruptedFAQ:
        async def stream_generate(self, *args, **kwargs):
            yield LLMStreamEvent(type="content", text="景区位于虚构地点。")
            await asyncio.sleep(0.01)
            yield LLMStreamEvent(type="finish", finish_reason="interrupted_network")

    pipeline = _build_test_pipeline(
        faq_matcher=_faq_matcher(), llm_service=InterruptedFAQ(),
        streaming_tts_service=FakeStreamingTTSService(),
    )
    events = _run_turn(pipeline, query="景区在哪里", audience="child", text_only=False, selection=None)
    final_text = next(event.data["text"] for event in events if event.type == "text")
    spoken = [event.data["text"] for event in events if event.type == "audio"]
    assert "无锡马山" in final_text
    assert spoken == [final_text]
    assert not any(event.type == "text_chunk" and "虚构地点" in event.data.get("token", "") for event in events)
    assert not any(event.type == "audio_chunk" for event in events)
    assert next(i for i, event in enumerate(events) if event.type == "text") < next(i for i, event in enumerate(events) if event.type == "audio")
    assert events[-1].data["completion"] == "complete"
