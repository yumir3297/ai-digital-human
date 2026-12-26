import asyncio

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision
from app.models.quick_topic import QuickTopic
from app.models.route import RouteTemplate
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.schemas.chat import ConversationContext
from app.schemas.selection import SelectionContext
from app.services.qa.guided_selector import GuidedSelectionResolver, build_selection_cache_key
from app.services.qa.reviewed_fact_evidence import ReviewedFactNeed, resolve_reviewed_fact
from app.services.rag.base import RetrievalScope
from app.tests.async_db import open_test_session


async def build_resolver():
    engine, session = await open_test_session()
    entries = [
            KnowledgeEntry(
                id=13,
                title="灵山大佛",
                category="景点信息",
                content="大佛官方资料",
                source="official.docx",
                aliases="大佛|那个大佛",
            ),
            KnowledgeEntry(
                id=16,
                title="五印坛城",
                category="景点信息",
                content="坛城官方资料",
                source="official.docx",
                aliases="坛城",
            ),
            KnowledgeEntry(
                id=34,
                title="历史文化爱好者路线（6小时深度游）",
                category="游览路线",
                content="路线官方资料",
                source="official.docx",
                aliases="历史路线",
            ),
            QuickTopic(
                key="history",
                label="历史文化",
                category="knowledge",
                icon="scroll-text",
                sort_order=10,
                is_enabled=True,
            ),
            QuickTopic(
                key="architecture",
                label="建筑艺术",
                category="knowledge",
                icon="building",
                sort_order=20,
                is_enabled=True,
            ),
            QuickTopic(
                key="disabled",
                label="已停用",
                category="knowledge",
                icon="x",
                sort_order=30,
                is_enabled=False,
            ),
            RouteTemplate(
                id="route_001",
                title="历史文化爱好者路线",
                duration_label="6小时深度游",
                route_plan="入口 -> 灵山大佛",
                source="official.docx",
                tags="历史|文化",
            ),
        ]
    session.add_all(entries)
    await session.flush()
    for entry in entries:
        if not isinstance(entry, KnowledgeEntry):
            continue
        revision = KnowledgeRevision(
            id=f"test-revision-{entry.id}",
            knowledge_entry_id=entry.id,
            title=entry.title,
            category=entry.category,
            content=entry.content,
            source=entry.source,
            aliases=entry.aliases,
        )
        session.add(revision)
        await session.flush()
        entry.published_revision_id = revision.id
    await session.commit()
    resolver = GuidedSelectionResolver(
        KnowledgeRepository(session),
        QuickTopicRepository(session),
        RouteRepository(session),
    )
    return engine, session, resolver


def test_query_entity_overrides_selected_attraction() -> None:
    async def scenario():
        engine, session, resolver = await build_resolver()
        try:
            resolved = await resolver.resolve(
                "五印坛城有什么特色？",
                SelectionContext(mode="attraction", attraction_id=13, topic_key="history"),
            )

            assert resolved.selection.mode == "attraction"
            assert resolved.selection.attraction_id == 16
            assert resolved.selection.topic_key == "history"
            assert resolved.scope is not None
            assert resolved.scope.source_entry_id == 16
            assert resolved.resolution_source == "query"
            assert resolved.active_subject == "五印坛城"
            assert "query_entity_overrode_selection" in resolved.warnings
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_reviewed_locker_clause_requires_scope_and_an_unambiguous_title() -> None:
    async def scenario():
        engine, session, ordinary = await build_resolver()
        reviewed = GuidedSelectionResolver(
            ordinary.knowledge_repository, ordinary.quick_topic_repository, ordinary.route_repository,
            reviewed_locker_entry_ids=(13,),
        )
        try:
            query = "周一去灵山大佛，寄存柜在哪里？"
            baseline = await ordinary.resolve(query, None)
            assert baseline.clarification and "missing_attraction_target" in baseline.warnings
            resolved = await reviewed.resolve(query, None)
            assert resolved.scope == RetrievalScope(source_entry_id=13)
            managed = {"locker_location": frozenset({13})}
            assert isinstance(resolve_reviewed_fact(query, resolved, managed), ReviewedFactNeed)
            route_query = "灵山大佛哪条游线会经过寄存柜？"
            assert resolve_reviewed_fact(route_query, await reviewed.resolve(route_query, None), managed) is None
            unmanaged = "周一去五印坛城，寄存柜在哪里？"
            assert await reviewed.resolve(unmanaged, None) == await ordinary.resolve(unmanaged, None)

            duplicate = KnowledgeEntry(id=12, title="灵山大佛", category="景点信息",
                                       content="另一处景点", source="合成")
            session.add(duplicate)
            await session.flush()
            session.add(KnowledgeRevision(id="duplicate-v1", knowledge_entry_id=duplicate.id,
                                          title=duplicate.title, category=duplicate.category,
                                          content=duplicate.content, source=duplicate.source))
            await session.flush()
            duplicate.published_revision_id = "duplicate-v1"
            await session.commit()
            for ambiguous in (query, "灵山大佛周一寄存柜在哪里？"):
                resolved = await reviewed.resolve(ambiguous, None)
                assert resolved.clarification and resolved.scope is None
                assert resolved.warnings == ("ambiguous_attraction_name",)
            history = ConversationContext(last_subject="灵山大佛")
            followup = "周一寄存柜在哪里？"
            assert (await ordinary.resolve(followup, None, history)).selection.attraction_id == 12
            resolved = await reviewed.resolve(followup, None, history)
            assert resolved.clarification and resolved.scope is None
            assert resolved.warnings == ("ambiguous_attraction_name",)
            selected = SelectionContext(mode="attraction", attraction_id=13)
            resolved = await reviewed.resolve(followup, selected, history)
            assert resolve_reviewed_fact(followup, resolved, managed) == ReviewedFactNeed(
                13, "locker_location", (("day", "monday"),),
            )
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_reviewed_locker_context_keeps_every_additional_condition() -> None:
    async def scenario():
        engine, session, ordinary = await build_resolver()
        reviewed = GuidedSelectionResolver(
            ordinary.knowledge_repository, ordinary.quick_topic_repository, ordinary.route_repository,
            reviewed_locker_entry_ids=(13,),
        )
        managed = {"locker_location": frozenset({13})}
        try:
            for query in (
                "我打算寄存背包；周四在灵山大佛，我该往哪走？",
                "我打算寄存背包\n周四在灵山大佛，我该往哪走？",
                "想在灵山大佛存包，周四该去哪儿办？",
                "灵山大佛的寄存柜周四设在哪儿呀？",
            ):
                resolved = await reviewed.resolve(query, None)
                assert resolve_reviewed_fact(query, resolved, managed) == ReviewedFactNeed(
                    13, "locker_location", (("day", "thursday"),),
                ), query
            for query in (
                "我打算寄存背包；周四下午在灵山大佛，我该去哪儿？",
                "我打算寄存背包；周四下午在灵山大佛，我该往哪走？",
                "我想存包。周四，去灵山大佛，往哪儿走？",
                "我想存包。周四去灵山大佛往哪儿走？",
                "周四和周五在灵山大佛，去哪儿存包？",
                "灵山大佛周四，去哪儿寄存超过限重的行李？",
                "周四在灵山大佛，去哪儿存包？还需要多少钱？",
                "周四在灵山大佛和五印坛城，去哪儿存包？",
                "去灵山大佛前，周四在哪儿存包？",
            ):
                resolved = await reviewed.resolve(query, None)
                assert resolved.clarification or isinstance(resolve_reviewed_fact(query, resolved, managed), str), query

            for last_subject in ("灵山大佛和五印坛城", "五印坛城和灵山大佛"):
                history = ConversationContext(last_subject=last_subject)
                selected = SelectionContext(mode="attraction", attraction_id=13)
                for followup in ("周四寄存柜在哪里？", "周一要把行李送到哪里存放？"):
                    resolved = await reviewed.resolve(followup, None, history)
                    assert resolved.clarification and resolved.scope is None, followup
                    assert resolved.warnings == ("ambiguous_history_attraction",)
                    resolved = await reviewed.resolve(followup, selected, history)
                    assert isinstance(resolve_reviewed_fact(followup, resolved, managed), ReviewedFactNeed)
                assert await reviewed.resolve("再介绍一下", None, history) == await ordinary.resolve(
                    "再介绍一下", None, history,
                )
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_reviewed_locker_resolves_intent_before_subject_and_visit_after_question() -> None:
    async def scenario():
        engine, session, ordinary = await build_resolver()
        reviewed = GuidedSelectionResolver(
            ordinary.knowledge_repository, ordinary.quick_topic_repository, ordinary.route_repository,
            reviewed_locker_entry_ids=(13,),
        )
        managed = {"locker_location": frozenset({13})}
        try:
            intent_first = "想寄存一下行李，灵山大佛星期五得去哪儿办？"
            assert (await ordinary.resolve(intent_first, None)).warnings == ("missing_attraction_target",)
            resolved = await reviewed.resolve(intent_first, None)
            assert resolved.clarification is None
            assert resolved.scope == RetrievalScope(source_entry_id=13)
            assert resolve_reviewed_fact(intent_first, resolved, managed) == ReviewedFactNeed(
                13, "locker_location", (("day", "friday"),),
            )

            location_first = "行李该放到哪个寄存点？我周六去的是灵山大佛。"
            resolved = await reviewed.resolve(location_first, None)
            assert resolved.scope == RetrievalScope(source_entry_id=13)
            assert resolve_reviewed_fact(location_first, resolved, managed) == ReviewedFactNeed(
                13, "locker_location", (("day", "saturday"),),
            )
            same_party = "我们把行李放在哪儿？我们周六去的是灵山大佛。"
            resolved = await reviewed.resolve(same_party, None)
            assert resolve_reviewed_fact(same_party, resolved, managed) == ReviewedFactNeed(
                13, "locker_location", (("day", "saturday"),),
            )
            for query, day in (
                ("想先把背包放下再游览，灵山大佛周五到哪儿寄存？", "friday"),
                ("灵山大佛在哪儿寄存行李？我打算礼拜天去。", "sunday"),
                ("行李该放到哪个寄存点？我周六准备到灵山大佛。", "saturday"),
                ("想问下，去灵山大佛的话，周四寄存行李的地方在哪？", "thursday"),
                ("请问下，周六到灵山大佛，背包拿到哪儿存放？", "saturday"),
                ("我们周六去灵山大佛的话，我们该把行李放在哪儿？", "saturday"),
                ("周六到灵山大佛，行李搁哪儿寄存？", "saturday"),
                ("周五去灵山大佛，行李要拿到哪儿寄存？", "friday"),
                ("灵山大佛哪里可以寄存行李？我想问的是星期五。", "friday"),
                ("灵山大佛的寄存点在哪儿？指的是礼拜日。", "sunday"),
                ("周一去灵山大佛，行李该到哪儿寄存？", "monday"),
                ("在灵山大佛，周日要把行李送到哪里寄存？", "sunday"),
                ("我们周一去灵山大佛，我们要把行李送到哪里寄存？", "monday"),
                ("周一在灵山大佛，要把行李送到哪里存放？", "monday"),
            ):
                resolved = await reviewed.resolve(query, None)
                assert resolved.clarification is None and resolved.scope == RetrievalScope(source_entry_id=13), query
                assert resolve_reviewed_fact(query, resolved, managed) == ReviewedFactNeed(
                    13, "locker_location", (("day", day),),
                ), query

            route_question = "灵山大佛去哪里？我想问的是星期五。"
            resolved = await reviewed.resolve(route_question, None)
            assert resolve_reviewed_fact(route_question, resolved, managed) is None

            for query in (
                "我周一去灵山大佛，我们要把行李送到哪里寄存？",
                "我们周一去灵山大佛，我要把行李送到哪里存放？",
                "周一去灵山大佛，超大行李该到哪儿寄存？",
                "周一去灵山大佛和五印坛城，行李该到哪儿寄存？",
                "在灵山大佛，周日下午要把行李送到哪里寄存？",
                "在灵山大佛，周日要把行李送到哪里寄存、收费多少？",
                "灵山大佛哪里可以寄存行李？我想问的是下星期五。",
                "灵山大佛哪里可以寄存行李？我想问的是星期五下午。",
                "灵山大佛周四哪里可以寄存行李？我想问的是星期五。",
                "灵山大佛哪里可以寄存行李？我想问的是星期五或星期六。",
                "灵山大佛哪里可以寄存大件行李？我想问的是星期五。",
                "哪里可以寄存行李？我想问的是星期五。",
                "灵山大佛哪里可以寄存行李？我想问的是星期五，还要付多少钱？",
                "请问下周六到灵山大佛，背包拿到哪儿存放？",
                "想问下星期六到灵山大佛，背包拿到哪儿存放？",
                "我周六去灵山大佛的话，我们该把行李放在哪儿？",
                "我们周六去灵山大佛的话，我该把行李放在哪儿？",
                "想问下，周四下午去灵山大佛的话，寄存行李的地方在哪？",
                "想问下，不去灵山大佛的话，周四寄存行李的地方在哪？",
                "周六到灵山大佛，超大行李搁哪儿寄存？",
                "周六到灵山大佛或五印坛城，行李搁哪儿寄存？",
                "周六去灵山大佛之前，行李搁哪儿寄存？",
                "周六去灵山大佛的话，行李搁哪儿寄存，还要付多少钱？",
                "想把超尺寸行李放下再游览，灵山大佛周五去哪儿寄存？",
                "想先把背包放下再游览，灵山大佛周五往哪儿走？",
                "先游览五印坛城再寄存，灵山大佛周五去哪儿寄存？",
                "灵山大佛在哪儿寄存行李？我打算礼拜天下午去。",
                "灵山大佛在哪儿寄存行李？我打算礼拜天去五印坛城。",
                "在哪儿寄存行李？我打算礼拜天去。",
                "我们把行李放在哪儿？我周六去的是灵山大佛。",
                "我把行李放在哪儿？我们周六去的是灵山大佛。",
                "想寄存一下超尺寸行李，灵山大佛星期五得去哪儿办？",
                "行李该放到哪个寄存点？我周六下午去的是灵山大佛。",
                "行李该放到哪个寄存点？我周六去的是灵山大佛，但周日才到。",
                "行李该放到哪个寄存点？我周六去的不是灵山大佛。",
                "行李该放到哪个寄存点？我周六去的是灵山大佛和五印坛城。",
                "行李该放到哪个寄存点？收费多少？我周六去的是灵山大佛。",
                "我想存包。往哪儿走？我周六去的是灵山大佛。",
                "行李该放到哪个寄存点？我周六去的是灵山大佛？",
            ):
                resolved = await reviewed.resolve(query, None)
                assert resolved.clarification or isinstance(resolve_reviewed_fact(query, resolved, managed), str), query

            selected = SelectionContext(mode="attraction", attraction_id=13)
            for query in (
                "周一下午要把行李送到哪里存放？",
                "周一要把超大行李送到哪里存放？",
                "周一要把行李送到哪里存放，还要付多少钱？",
            ):
                resolved = await reviewed.resolve(query, selected)
                assert isinstance(resolve_reviewed_fact(query, resolved, managed), str), query
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_invalid_selection_is_cleared_without_creating_scope() -> None:
    async def scenario():
        engine, session, resolver = await build_resolver()
        try:
            resolved = await resolver.resolve(
                "介绍一下",
                SelectionContext(
                    mode="attraction",
                    attraction_id=999,
                    topic_key="disabled",
                    route_id="missing",
                ),
            )

            assert resolved.selection.mode == "free_chat"
            assert resolved.selection.attraction_id is None
            assert resolved.selection.topic_key is None
            assert resolved.selection.route_id is None
            assert resolved.scope is None
            assert set(resolved.warnings) == {
                "invalid_attraction_id",
                "invalid_topic_key",
                "invalid_route_id",
            }
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_topic_and_route_create_only_safe_scopes() -> None:
    async def scenario():
        engine, session, resolver = await build_resolver()
        try:
            history = await resolver.resolve(
                "我想了解这个主题",
                SelectionContext(mode="topic", topic_key="history"),
            )
            architecture = await resolver.resolve(
                "我想了解这个主题",
                SelectionContext(mode="topic", topic_key="architecture"),
            )
            route = await resolver.resolve(
                "这条路线怎么走？",
                SelectionContext(mode="route", route_id="route_001"),
            )

            assert history.scope is not None
            assert history.scope.category == "历史文化"
            assert architecture.scope is None
            assert architecture.selection.topic_key == "architecture"
            assert route.scope is not None
            assert route.scope.source_entry_id == 34
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_history_subject_is_used_only_without_valid_selection() -> None:
    async def scenario():
        engine, session, resolver = await build_resolver()
        try:
            resolved = await resolver.resolve(
                "它有什么特色？",
                None,
                ConversationContext(last_subject="灵山大佛"),
            )

            assert resolved.selection.attraction_id == 13
            assert resolved.resolution_source == "history"
            assert resolved.scope is not None
            assert resolved.scope.subject_entry_id == 13
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_validated_subject_is_retained_for_five_followup_turns() -> None:
    async def scenario():
        engine, session, resolver = await build_resolver()
        try:
            context = ConversationContext(last_subject="灵山大佛")
            for query in [
                "它有什么特色？",
                "参观时要注意什么？",
                "一般需要多久？",
                "适合带孩子吗？",
                "还有什么值得了解？",
            ]:
                resolved = await resolver.resolve(query, None, context)
                assert resolved.selection.attraction_id == 13
                assert resolved.scope == RetrievalScope(subject_entry_id=13)
                assert resolved.active_subject == "灵山大佛"
                context = ConversationContext(**resolved.to_event_data()["conversation_context"])
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_cache_key_changes_with_resolved_selection() -> None:
    query = "有什么特色"
    big_buddha = build_selection_cache_key(
        query,
        SelectionContext(mode="attraction", attraction_id=13),
    )
    mandala = build_selection_cache_key(
        query,
        SelectionContext(mode="attraction", attraction_id=16),
    )

    assert big_buddha != mandala
    assert len(big_buddha) < 255
    assert big_buddha == build_selection_cache_key(
        query,
        SelectionContext(mode="attraction", attraction_id=13),
    )
    assert big_buddha != build_selection_cache_key(
        query,
        SelectionContext(mode="attraction", attraction_id=13),
        answer_namespace="deepseek-v4-pro",
    )
