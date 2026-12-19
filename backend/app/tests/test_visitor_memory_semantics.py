"""与游客记忆语义相关的回归测试。

这些测试只覆盖四类约束：
- 普通询问/否定/第三人称/假设不能写成正向兴趣，导航目标也不算兴趣；
- 检索对象不能被写成“已到访”；
- 旧的、不可信的记录注入 prompt 时不能声称真实到访或到访次数；
- 保留现有仓储与持久化 API 兼容，不抹去已有数据。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.visitor_memory import VisitorMemory
from app.repositories.visitor_memory import VisitorMemoryRepository
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.emotion import EmotionLabel, FusedEmotion, response_policy_for
from app.services.memory.profile import build_memory_prompt
from app.services.qa.chat_interaction_persister import ChatInteractionPersister
from app.services.qa.request_context_resolver import RequestContextResolver
from app.services.qa.request_profile import extract_interests


def _request(query: str, *, selection: SelectionContext | None = None) -> ChatRequest:
    return ChatRequest(
        query=query,
        session_id="session-1",
        visitor_id="visitor-1",
        selection=selection,
    )


# ── 兴趣提取 ───────────────────────────────────────────────


def test_ordinary_question_about_attraction_is_not_an_interest():
    assert extract_interests(_request("灵山大佛在哪里？")) == []
    assert extract_interests(_request("大佛值得去吗？")) == []
    assert extract_interests(_request("从大佛到梵宫怎么走？")) == []
    assert extract_interests(_request("帮我搜索一下灵山大佛")) == []
    assert extract_interests(_request("介绍一下灵山梵宫")) == []


def test_negated_preferences_are_not_positive_interests():
    assert extract_interests(_request("我不喜欢大佛，有安静一点的地方吗？")) == []
    assert extract_interests(_request("别推荐梵宫，我反感人多")) == []
    assert extract_interests(_request("我对灵山大佛不太感兴趣")) == []
    assert extract_interests(_request("除了大佛我都喜欢")) == []
    # 常见程度/情态变体也不能穿透成“喜欢/想去”。
    assert extract_interests(_request("我不怎么喜欢大佛")) == []
    assert extract_interests(_request("我不太想去大佛")) == []
    assert extract_interests(_request("我不大想去梵宫")) == []
    assert extract_interests(_request("我不是很感兴趣九龙灌浴")) == []
    assert extract_interests(_request("我没那么喜欢五明桥")) == []
    assert extract_interests(_request("我不是特别喜欢灵山大佛")) == []
    assert extract_interests(_request("我不咋喜欢大佛")) == []
    assert extract_interests(_request("我算不上喜欢大佛")) == []
    assert extract_interests(_request("我谈不上喜欢梵宫")) == []
    # 否定词只修饰后面的形容词时，不能连带否决前面的偏好。
    assert extract_interests(_request("我喜欢大佛，不是很贵")) == ["大佛"]
    # 同一句里既有否定又有肯定时，只保留被肯定的部分。
    assert extract_interests(_request("我不喜欢大佛，但喜欢梵宫")) == ["梵宫"]
    # 否定后的并列枚举不能继承成游客的偏好。
    assert extract_interests(_request("我不喜欢大佛、梵宫和九龙灌浴")) == []


def test_asking_whether_one_likes_something_is_not_a_preference():
    assert extract_interests(_request("我喜不喜欢大佛？")) == []
    assert extract_interests(_request("对梵宫感不感兴趣？")) == []
    assert extract_interests(_request("我是否喜欢灵山大佛")) == []
    assert extract_interests(_request("我喜欢灵山大佛还是梵宫")) == []
    assert extract_interests(_request("难道我喜欢梵宫")) == []


def test_third_person_preferences_are_not_mixed_into_visitor_profile():
    assert extract_interests(_request("我朋友喜欢灵山大佛")) == []
    assert extract_interests(_request("我的朋友特别喜欢梵宫")) == []
    assert extract_interests(_request("孩子喜欢九龙灌浴")) == []
    assert extract_interests(_request("我妈喜欢灵山大佛")) == []
    assert extract_interests(_request("他说我喜欢灵山大佛")) == []
    assert extract_interests(_request("朋友说我喜欢灵山大佛")) == []
    assert extract_interests(_request("听说我喜欢灵山大佛")) == []
    # 只有明确属于“我”的那半句保留。
    assert extract_interests(_request("我朋友喜欢灵山大佛，我喜欢梵宫")) == ["梵宫"]
    assert extract_interests(_request("我喜欢灵山大佛，我朋友喜欢梵宫")) == ["灵山大佛"]


def test_hypothetical_preferences_are_not_recorded_as_actual_preference():
    assert extract_interests(
        _request("如果喜欢灵山大佛，可以去五明桥吗")
    ) == []
    assert extract_interests(_request("要是喜欢梵宫，可以怎么走")) == []
    assert extract_interests(_request("喜欢灵山大佛的话，推荐去哪里")) == []
    assert extract_interests(_request("假如我喜欢灵山大佛")) == []
    assert extract_interests(_request("比如我喜欢梵宫")) == []
    assert extract_interests(_request("如果我喜欢大佛，也喜欢梵宫")) == []


def test_only_explicit_first_person_preferences_are_extracted():
    assert extract_interests(_request("我喜欢大佛，也喜欢梵宫")) == ["大佛", "梵宫"]
    assert extract_interests(_request("我们喜欢灵山大佛")) == ["灵山大佛"]
    assert extract_interests(_request("大佛很吸引我")) == ["大佛"]
    # 没有明确主语时按歧义处理，不写进游客画像。
    assert extract_interests(_request("喜欢灵山大佛")) == []
    assert extract_interests(_request("想去看梵宫")) == []


def test_preference_object_does_not_include_context_or_navigation_target():
    assert extract_interests(_request("我从梵宫出来后喜欢上了灵山大佛")) == ["灵山大佛"]
    assert extract_interests(_request("如果要推荐的话，我喜欢梵宫会怎样")) == []
    assert extract_interests(_request("我想去梵宫问路")) == []
    assert extract_interests(_request("导航去灵山大佛")) == []
    assert extract_interests(_request("灵山大佛怎么去？")) == []
    assert extract_interests(_request("我想去梵宫怎么走")) == []


def test_explicit_selection_preferences_are_preserved():
    request = _request(
        "大佛在哪里？",
        selection=SelectionContext(interests=["佛教文化", "亲子"]),
    )
    assert extract_interests(request) == ["佛教文化", "亲子"]

    # 自由文本里是第三人称/假设时，也不影响显式选择。
    assert extract_interests(
        _request(
            "我朋友喜欢灵山大佛，如果喜欢可以去哪里",
            selection=SelectionContext(interests=["佛教文化"]),
        )
    ) == ["佛教文化"]


def test_explicit_selection_is_dropped_only_when_same_turn_negates_it():
    request = _request(
        "我不喜欢大佛",
        selection=SelectionContext(interests=["大佛", "佛教文化"]),
    )
    assert extract_interests(request) == ["佛教文化"]

    # 第三人称否定、假设否定都不是游客本人对显式选择的否定。
    assert extract_interests(
        _request(
            "我朋友不喜欢大佛",
            selection=SelectionContext(interests=["大佛"]),
        )
    ) == ["大佛"]
    assert extract_interests(
        _request(
            "我朋友不太喜欢大佛",
            selection=SelectionContext(interests=["大佛"]),
        )
    ) == ["大佛"]
    assert extract_interests(
        _request(
            "如果我不喜欢大佛",
            selection=SelectionContext(interests=["大佛"]),
        )
    ) == ["大佛"]
    assert extract_interests(
        _request(
            "我不怎么喜欢大佛",
            selection=SelectionContext(interests=["大佛"]),
        )
    ) == []


def test_enumeration_after_self_preference_keeps_all_attractions():
    assert extract_interests(
        _request("我喜欢大佛、梵宫和九龙灌浴")
    ) == ["大佛", "梵宫", "九龙灌浴"]
    assert extract_interests(
        _request("我喜欢大佛、梵宫、九龙灌浴和五明桥")
    ) == ["大佛", "梵宫", "九龙灌浴", "五明桥"]
    # 并列句里带述谓或换成他人时，不把后续景点算成游客偏好。
    assert extract_interests(
        _request("我喜欢大佛、梵宫很壮观")
    ) == ["大佛"]
    assert extract_interests(
        _request("我朋友喜欢大佛、梵宫和九龙灌浴")
    ) == []


def test_explicit_positive_statement_keeps_attraction_without_alias_duplicates():
    assert extract_interests(_request("我喜欢灵山大佛的建筑")) == ["灵山大佛"]
    assert extract_interests(_request("我想去看看梵宫和九龙灌浴")) == ["梵宫", "九龙灌浴"]


# ── 持久化 ─────────────────────────────────────────────────


class _FakeChatLogs:
    def __init__(self) -> None:
        self.created: dict | None = None

    async def create(self, **kwargs):
        self.created = kwargs
        return SimpleNamespace(id=7)


class _FakeVisitorRepository:
    def __init__(self) -> None:
        self.kwargs: dict | None = None

    async def upsert(self, **kwargs):
        self.kwargs = kwargs


class _FakeVisitorMemoryRepository:
    """旧式替身：只有 record_visit，验证兼容回退路径。"""

    def __init__(self, *, fail: bool = False) -> None:
        self.kwargs: dict | None = None
        self.fail = fail

    async def record_visit(self, **kwargs):
        if self.fail:
            raise RuntimeError("memory store unavailable")
        self.kwargs = kwargs


class _ModernVisitorMemoryRepository:
    def __init__(self) -> None:
        self.interactions: list[dict] = []
        self.visits: list[dict] = []

    async def record_interaction(self, **kwargs):
        self.interactions.append(kwargs)
        return SimpleNamespace(id=1)

    async def record_visit(self, **kwargs):
        self.visits.append(kwargs)
        return SimpleNamespace(id=1)


class _BrokenVisitorRepository:
    async def upsert(self, **kwargs):
        raise RuntimeError("visitor store unavailable")


def _persist(persister: ChatInteractionPersister, request: ChatRequest, *, subject: str | None):
    fused = FusedEmotion(EmotionLabel.NEUTRAL, 0.5, 0.5, ("text",))
    return asyncio.run(
        persister.persist(
            session_id=request.session_id,
            raw_query=request.query,
            normalized_query=request.query,
            answer="这是一条测试回答。",
            sources=[],
            hit_level="llm",
            latency_ms=12,
            request=request,
            active_subject=subject,
            text_emotion=None,
            audio_emotion=None,
            fused_emotion=fused,
            response_policy=response_policy_for(fused),
        )
    )


def test_persister_does_not_turn_subject_or_question_into_visit_or_interest():
    logs = _FakeChatLogs()
    visitor = _FakeVisitorRepository()
    memory = _FakeVisitorMemoryRepository()
    persister = ChatInteractionPersister(
        chat_log_repository=logs,
        visitor_repository=visitor,
        visitor_memory_repository=memory,
        speech_profile=None,
    )

    chat_log_id = _persist(
        persister,
        _request("我不想看大佛，安静一点的地方有哪些？"),
        subject="灵山大佛",
    )

    assert chat_log_id == 7
    assert logs.created is not None
    assert memory.kwargs is not None
    assert memory.kwargs["attraction_title"] is None
    assert memory.kwargs["count_as_visit"] is False
    assert memory.kwargs["interests"] == []
    assert visitor.kwargs is not None
    assert visitor.kwargs["interests"] == []


def test_persister_uses_record_interaction_and_keeps_explicit_selection():
    visitor = _FakeVisitorRepository()
    memory = _ModernVisitorMemoryRepository()
    persister = ChatInteractionPersister(
        chat_log_repository=_FakeChatLogs(),
        visitor_repository=visitor,
        visitor_memory_repository=memory,
        speech_profile=None,
    )

    _persist(
        persister,
        _request(
            "大佛在哪里？",
            selection=SelectionContext(interests=["佛教文化"]),
        ),
        subject="灵山大佛",
    )

    assert memory.visits == []
    assert len(memory.interactions) == 1
    assert memory.interactions[0]["interests"] == ["佛教文化"]
    assert "attraction_title" not in memory.interactions[0]
    assert visitor.kwargs is not None
    assert visitor.kwargs["interests"] == ["佛教文化"]


async def _open_memory_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)

    @event.listens_for(engine.sync_engine, "connect")
    def _register_now(dbapi_connection, _record):
        dbapi_connection.create_function(
            "now", 0, lambda: datetime.now(UTC).isoformat(sep=" ", timespec="seconds")
        )

    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: VisitorMemory.__table__.create(sync_conn))
    maker = async_sessionmaker(bind=engine, expire_on_commit=False)
    return engine, maker()


def test_ordinary_chat_updates_profile_without_incrementing_visit_count():
    async def scenario():
        engine, session = await _open_memory_session()
        try:
            repository = VisitorMemoryRepository(session)
            first = await repository.record_interaction(
                visitor_id="visitor-1",
                session_id="session-a",
                interests=["梵宫"],
            )
            second = await repository.record_interaction(
                visitor_id="visitor-1",
                session_id="session-b",
                interests=[],
            )
            assert first.visit_count == 0
            assert second.visit_count == 0
            assert "梵宫" in (second.preference_tags or "")
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_record_interaction_preserves_existing_legacy_visitor_data():
    async def scenario():
        engine, session = await _open_memory_session()
        try:
            repository = VisitorMemoryRepository(session)
            await repository.record_visit(
                visitor_id="visitor-legacy",
                session_id="session-old",
                attraction_title="灵山大佛",
                interests=["佛教文化"],
                narration_audience="child",
            )
            updated = await repository.record_interaction(
                visitor_id="visitor-legacy",
                session_id="session-new",
                interests=["梵宫"],
                narration_audience="child",
            )
            decoded = VisitorMemoryRepository.decode(updated)
            assert decoded["visit_count"] == 1
            assert decoded["visited_attractions"] == ["灵山大佛"]
            assert decoded["preference_tags"] == ["佛教文化", "梵宫"]
            assert decoded["narration_audience"] == "child"
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_persister_degrades_when_profile_and_memory_writes_fail():
    persister = ChatInteractionPersister(
        chat_log_repository=_FakeChatLogs(),
        visitor_repository=_BrokenVisitorRepository(),
        visitor_memory_repository=_FakeVisitorMemoryRepository(fail=True),
        speech_profile=None,
    )

    assert _persist(persister, _request("灵山大佛在哪里？"), subject="灵山大佛") == 7


# ── 旧记录注入 ─────────────────────────────────────────────


def test_legacy_memory_prompt_never_claims_real_visits_or_visit_count():
    prompt = build_memory_prompt(
        {
            "visit_count": 3,
            "visited_attractions": ["灵山大佛", "梵宫"],
            "preference_tags": ["灵山大佛", "梵宫"],
            "narration_audience": "adult",
        }
    )

    assert "第 3 次" not in prompt
    assert "已经游览过" not in prompt
    assert "欢迎回来" not in prompt
    assert "到访" not in prompt
    assert "不代表游客实际来过" in prompt
    assert "灵山大佛" in prompt


def test_legacy_memory_prompt_keeps_explicit_audience_preference():
    prompt = build_memory_prompt(
        {
            "visit_count": 1,
            "visited_attractions": [],
            "preference_tags": ["佛教文化"],
            "narration_audience": "child",
        }
    )

    assert "佛教文化" in prompt
    assert "孩子能听懂" in prompt
    assert "游客本轮明确表达或否定优先于旧记录" in prompt


def test_memory_prompt_is_empty_without_usable_signals():
    assert build_memory_prompt(None) == ""
    assert build_memory_prompt({}) == ""
    assert (
        build_memory_prompt(
            {"visit_count": 9, "visited_attractions": [], "preference_tags": []}
        )
        == ""
    )
    # 损坏的字段不应被拆成单字注入，也不应让调用方报错。
    assert build_memory_prompt(
        {
            "visited_attractions": "灵山大佛",
            "preference_tags": 42,
            "narration_audience": None,
        }
    ) == ""


def test_memory_read_failure_degrades_to_no_prompt():
    class _BrokenMemoryRead:
        async def get(self, visitor_id, *, site_id="default"):
            raise RuntimeError("memory read unavailable")

    resolver = object.__new__(RequestContextResolver)
    resolver.visitor_memory_repository = _BrokenMemoryRead()

    assert asyncio.run(resolver._visitor_memory_prompt(_request("灵山大佛在哪里？"))) is None


# ── 计数、兼容与删除 ───────────────────────────────────────


def test_memory_count_and_delete_still_work():
    async def scenario():
        engine, session = await _open_memory_session()
        try:
            repository = VisitorMemoryRepository(session)
            first = await repository.record_visit(
                visitor_id="visitor-1",
                session_id="session-1",
                interests=[],
            )
            assert first.visit_count == 1

            # 同一会话多轮不应重复计数。
            second = await repository.record_visit(
                visitor_id="visitor-1",
                session_id="session-1",
                interests=[],
            )
            assert second.visit_count == 1

            third = await repository.record_visit(
                visitor_id="visitor-1",
                session_id="session-2",
                interests=[],
            )
            assert third.visit_count == 2

            # 现有 decode 字段保持兼容。
            decoded = VisitorMemoryRepository.decode(third)
            assert set(decoded) >= {
                "visitor_id",
                "site_id",
                "visit_count",
                "visited_attractions",
                "preference_tags",
                "narration_audience",
                "first_seen_at",
                "last_seen_at",
            }

            assert await repository.delete("visitor-1") == 1
            assert await repository.get("visitor-1") is None
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_record_visit_accepts_count_as_visit_compat_parameter():
    async def scenario():
        engine, session = await _open_memory_session()
        try:
            repository = VisitorMemoryRepository(session)
            memory = await repository.record_visit(
                visitor_id="visitor-compat",
                session_id="session-1",
                attraction_title=None,
                interests=["佛教文化"],
                narration_audience="adult",
                count_as_visit=False,
            )
            assert memory.visit_count == 0
            decoded = VisitorMemoryRepository.decode(memory)
            assert decoded["visited_attractions"] == []
            assert decoded["preference_tags"] == ["佛教文化"]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
