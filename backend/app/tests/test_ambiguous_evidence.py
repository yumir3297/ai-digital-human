"""Unscoped homonyms across published subject relations need clarification before SSE sources."""

import asyncio
from datetime import datetime, timezone

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision, RevisionSubjectLink
from app.services.qa.ambiguous_subject import AmbiguousSubjectResolver
from app.services.rag.base import RetrievalScope
from app.tests.async_db import open_test_session


def test_published_cross_subject_homonyms_clarify_but_comparisons_and_scopes_do_not(tmp_path):
    async def scenario():
        engine, session = await open_test_session(str(tmp_path / "ambiguous.db"))
        try:
            docs = [
                (1, "甲山入口步行牌", "甲山", None),
                (2, "乙谷入口步行牌", "乙谷", None),
                (3, "观云台灯光安排", "甲山", 1),
                (4, "观云台夜场安排", "乙谷", 2),
                (5, "观云台台阶通行", "乙谷", 2),
                (6, "工艺坊｜木刻活动", "甲山", 1),
                (7, "工艺坊｜纸艺活动", "乙谷", 2),
            ]
            for id_, title, subject, anchor in docs:
                entry = KnowledgeEntry(id=id_, title=title, category="景点信息", content=subject + title,
                                       source="synthetic")
                session.add(entry)
                await session.flush()
                revision = KnowledgeRevision(id=f"revision-{id_}", knowledge_entry_id=id_, title=title,
                                             category=entry.category, content=entry.content, source=entry.source)
                session.add(revision)
                await session.flush()
                entry.published_revision_id = revision.id
                if anchor:
                    session.add(RevisionSubjectLink(id=f"link-{id_}", revision_id=revision.id,
                                                    subject_entry_id=anchor))
            await session.commit()
            resolver = AmbiguousSubjectResolver(session)
            assert "观云台" in (await resolver.clarification("观云台的夜场到几点？", scope=None))
            assert "工艺坊" in (await resolver.clarification("工艺坊什么时候开课？", scope=None))
            assert await resolver.clarification("甲山观云台的夜场到几点？", scope=None) is None
            assert await resolver.clarification("甲山和乙谷的观云台各有什么节目？", scope=None) is None
            assert await resolver.clarification("两个景区的工艺坊预约要身份证吗？", scope=None) is None
            assert await resolver.clarification("观云台夜场安排是否受雨影响？", scope=None) is None
            assert await resolver.clarification("观云台的夜场到几点？", scope=RetrievalScope(subject_entry_id=1)) is None
            assert await resolver.clarification("入口在哪里？", scope=None) is None
            # Withdrawal must not leave a stale second candidate.
            second = await session.get(KnowledgeEntry, 4)
            third = await session.get(KnowledgeEntry, 5)
            second.withdrawn_at = third.withdrawn_at = datetime.now(timezone.utc)
            await session.commit()
            assert await resolver.clarification("观云台的夜场到几点？", scope=None) is None
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
