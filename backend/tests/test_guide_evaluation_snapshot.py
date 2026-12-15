import asyncio
import hashlib
from datetime import datetime, timezone

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.services.qa.guide_evaluation_snapshot import EvidenceReference, snapshot_published_evidence


def test_snapshot_rejects_stale_withdrawn_and_missing_evidence():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__):
                await conn.run_sync(table.create)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                session.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="合成资料", source="来源", aliases="", published_revision_id="r1"),
                    KnowledgeRevision(id="r1", knowledge_entry_id=1, title="示例", category="景点信息", content="合成资料", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="c1", source_entry_id=1, revision_id="r1", chunk_index=0, title="示例", category="景点信息", content="合成资料", source="来源"),
                ])
                await session.flush()
                now = datetime(2026, 12, 15, tzinfo=timezone.utc)
                ref = EvidenceReference(entry_id=1, revision_id="r1", chunk_id="c1")
                snapshot = (await snapshot_published_evidence(session, [ref], captured_at=now))[0]
                assert snapshot.content == "合成资料"
                assert snapshot.content_sha256 == hashlib.sha256("合成资料".encode()).hexdigest()
                assert snapshot.reference == ref
                session.add(KnowledgeChunk(chunk_id="c2", source_entry_id=1, revision_id="r1", chunk_index=1, title="示例", category="景点信息", content="第二条合成资料", source="来源"))
                await session.flush()
                statements = []
                def capture(_conn, _cursor, statement, _params, _context, _many):
                    statements.append(statement)
                event.listen(engine.sync_engine, "before_cursor_execute", capture)
                try:
                    pair = await snapshot_published_evidence(session, [ref, ref.model_copy(update={"chunk_id": "c2"})], captured_at=now)
                finally:
                    event.remove(engine.sync_engine, "before_cursor_execute", capture)
                assert [item.reference.chunk_id for item in pair] == ["c1", "c2"]
                assert len(statements) == 1
                with pytest.raises(ValueError):
                    await snapshot_published_evidence(session, [ref, ref], captured_at=now)
                with pytest.raises(ValueError):
                    await snapshot_published_evidence(session, [ref, ref.model_copy(update={"chunk_id": "missing"})], captured_at=now)
                entry = await session.get(KnowledgeEntry, 1)
                entry.published_revision_id = "r2"
                await session.flush()
                with pytest.raises(ValueError):
                    await snapshot_published_evidence(session, [ref], captured_at=now)
                entry.published_revision_id = "r1"
                entry.withdrawn_at = now
                await session.flush()
                with pytest.raises(ValueError):
                    await snapshot_published_evidence(session, [ref], captured_at=now)
        finally:
            await engine.dispose()
    asyncio.run(run())
