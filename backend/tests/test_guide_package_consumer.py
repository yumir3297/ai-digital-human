import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.guide_package import GuidePackageReviewRecord
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.services.knowledge.guide_package_consumer import ReviewedGuidePackageConsumer
from app.services.knowledge.guide_package_gate import (
    EvidenceConflict, FactBinding, GuidePackage, Review, ReviewedFact, append_review_record, binding_digest, check_guide_package_for_use,
)
from app.services.rag.base import RetrievedDocument, RetrievalScope
from app.services.llm.types import LLMStreamEvent
from app.services.knowledge.guide_package_attestation import ReviewerKey, package_digest, sign_package
from test_guide_control_isolation import _pipeline, _RecordingLLM
from app.schemas.chat import ChatRequest
import pytest

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
SECRET = b"s" * 32


def make_consumer(session, package, upstream):
    return ReviewedGuidePackageConsumer(
        session=session, package=package, upstream=upstream,
        attestation=sign_package(package, reviewer_id="审校员", key_id="key", secret=SECRET),
        trusted_keys={"key": ReviewerKey("审校员", SECRET, True, frozenset({package.package_id}))},
        current_packages={package.package_id: package_digest(package)},
    )


class Upstream:
    def __init__(self):
        self.calls = 0
        self.content = "可用片段"
        self.snippet = "可用片段"

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        self.calls += 1
        return [
            RetrievedDocument(title="不可信索引标题", content=self.content, snippet=self.snippet, source="来源",
                              entry_id=1, revision_id="rev1", chunk_id="chunk1"),
            RetrievedDocument(title="错误版本", content="旧片段", snippet="旧片段", source="来源",
                              entry_id=1, revision_id="old", chunk_id="chunk1"),
            RetrievedDocument(title="未绑定", content="其他片段", snippet="其他片段", source="其他",
                              entry_id=2, revision_id="rev2", chunk_id="chunk2"),
        ]


def test_consumer_is_the_pipeline_boundary_and_fails_closed():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                session.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="可用片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="可用片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="可用片段", source="来源"),
                ])
                await session.flush()
                binding = FactBinding(fact_id="F1", claim="可用事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="可用片段")
                review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
                fact = ReviewedFact(binding=binding, review=review)
                package = GuidePackage(package_id="guide-demo", facts=[fact])
                await append_review_record(session, package_id=package.package_id, fact=fact)
                await session.flush()
                assert "attestation unavailable" in (await check_guide_package_for_use(session, package, now=NOW))[0]
                upstream = Upstream()
                consumer = make_consumer(session, package, upstream)
                docs = await consumer.retrieve("介绍示例")
                assert [doc.chunk_id for doc in docs] == ["chunk1"]
                assert upstream.calls == 1

                second_binding = binding.model_copy(update={"fact_id": "F2", "evidence_quote": "片段"})
                second_review = review.model_copy(update={"binding_sha256": binding_digest(second_binding)})
                second_fact = ReviewedFact(binding=second_binding, review=second_review)
                await append_review_record(session, package_id=package.package_id, fact=second_fact)
                multi = GuidePackage(package_id=package.package_id, facts=[fact, second_fact])
                multi_consumer = make_consumer(session, multi, upstream)
                excerpts = await multi_consumer.retrieve("介绍示例")
                assert [doc.content for doc in excerpts] == ["可用片段", "片段"]
                assert await multi_consumer.retrieve("介绍其他景点", scope=RetrievalScope(source_entry_id=2)) == []

                # Exercise the actual pipeline's evidence choice, rather than
                # only testing the adapter in isolation.
                pipeline, _ = _pipeline(rag=upstream)
                pipeline.guide_package_consumer = consumer
                events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="package-integration", text_only=True))]
                sources = next(event.data["docs"] for event in events if event.type == "sources")
                assert [source["chunk_id"] for source in sources] == ["chunk1"]
                assert sources[0]["title"] == "示例"

                consumer.trusted_keys["key"] = ReviewerKey("审校员", SECRET, False, frozenset({package.package_id}))
                events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="revoked-key", text_only=True))]
                assert not any(e.type == "sources" and e.data.get("docs") for e in events)
                assert next(e.data for e in events if e.type == "done")["hit_level"] == "rag_insufficient"
                consumer.trusted_keys["key"] = ReviewerKey("审校员", SECRET, True, frozenset({package.package_id}))

                current_with_conflict = package.model_copy(update={"unresolved_conflicts": [
                    EvidenceConflict(fact_id="F1", description="新登记冲突")
                ]})
                consumer.current_packages[package.package_id] = package_digest(current_with_conflict)
                events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="old-package", text_only=True))]
                assert not any(e.type == "sources" and e.data.get("docs") for e in events)
                assert next(e.data for e in events if e.type == "done")["hit_level"] == "rag_insufficient"
                consumer.current_packages[package.package_id] = package_digest(package)

                # A second identity sharing the same secret can forge this
                # signature, even if its own registry entry is inactive.
                consumer.trusted_keys["other"] = ReviewerKey("其他审核员", SECRET, False)
                events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="shared-key", text_only=True))]
                assert not any(e.type == "sources" and e.data.get("docs") for e in events)
                assert next(e.data for e in events if e.type == "done")["hit_level"] == "rag_insufficient"
                del consumer.trusted_keys["other"]

                # Removing a package grant is distinct from disabling the key.
                consumer.trusted_keys["key"] = ReviewerKey("审校员", SECRET, True)
                events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="revoked-grant", text_only=True))]
                assert not any(e.type == "sources" and e.data.get("docs") for e in events)
                assert next(e.data for e in events if e.type == "done")["hit_level"] == "rag_insufficient"
                consumer.trusted_keys["key"] = ReviewerKey("审校员", SECRET, True, frozenset({package.package_id}))

                for content, snippet in [("可用片段 附加伪造事实", "可用片段"), ("可用片段", "伪造摘要"), ("", "可用片段")]:
                    upstream.content, upstream.snippet = content, snippet
                    events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="tamper", text_only=True))]
                    assert not any(event.type == "sources" and event.data.get("docs") for event in events)
                    assert next(event.data for event in events if event.type == "done")["hit_level"] == "rag_insufficient"
                upstream.content = upstream.snippet = "可用片段"

                conflict = package.model_copy(update={"unresolved_conflicts": [EvidenceConflict(fact_id="F1", description="资料存在矛盾")]})
                consumer.package = conflict
                assert await consumer.retrieve("介绍示例") == []
                consumer.package = package

                records = (await session.execute(select(GuidePackageReviewRecord))).scalars().all()
                record = next(record for record in records if record.fact_id == "F1")
                original_hash = record.record_hash
                record.record_hash = "tampered"
                await session.flush()
                assert await consumer.retrieve("介绍示例") == []
                record.record_hash = original_hash
                await session.flush()

                entry = await session.get(KnowledgeEntry, 1)
                entry.published_revision_id = "rev2"
                await session.flush()
                assert await consumer.retrieve("介绍示例") == []
                events = [event async for event in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="stale", text_only=True))]
                assert not any(event.type == "sources" and event.data.get("docs") for event in events)
                assert next(event.data for event in events if event.type == "done")["hit_level"] == "rag_insufficient"
                entry.published_revision_id = "rev1"
                entry.withdrawn_at = NOW
                await session.flush()
                assert await consumer.retrieve("介绍示例") == []
                assert upstream.calls == 7  # Gate blocks before upstream retrieval.
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["withdraw", "republish", "revoke"])
def test_publication_change_between_generated_chunks_stops_output(tmp_path, change):
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'stream.db'}")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as setup:
                setup.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="可用片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="可用片段", source="来源", aliases=""),
                    KnowledgeRevision(id="rev2", knowledge_entry_id=1, title="示例", category="景点信息", content="新版片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="可用片段", source="来源"),
                ])
                binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="可用片段")
                review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
                fact = ReviewedFact(binding=binding, review=review)
                package = GuidePackage(package_id="stream", facts=[fact])
                record = await append_review_record(setup, package_id="stream", fact=fact)
                record_id = record.record_id
                await setup.commit()

            class ChangingLLM:
                async def stream_generate(self, query, documents, **kwargs):
                    yield LLMStreamEvent(type="content", text="第一句。")
                    async with factory() as writer:
                        if change == "revoke":
                            (await writer.get(GuidePackageReviewRecord, record_id)).revoked_at = NOW
                        else:
                            entry = await writer.get(KnowledgeEntry, 1)
                            if change == "withdraw":
                                entry.withdrawn_at = NOW
                            else:
                                entry.published_revision_id = "rev2"
                        await writer.commit()
                    yield LLMStreamEvent(type="content", text="不应输出的第二句。")
                    yield LLMStreamEvent(type="finish", finish_reason="stop")

            async with factory() as reader:
                retained_record = await reader.get(GuidePackageReviewRecord, record_id)
                upstream = Upstream()
                pipeline, _ = _pipeline(rag=upstream, llm=ChangingLLM())
                pipeline.guide_package_consumer = make_consumer(reader, package, upstream)
                events = [e async for e in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="stream-race", text_only=True))]
                assert any(e.type == "error" for e in events)
                assert not any("不应输出的第二句" in str(e.data) for e in events)
                assert not any(e.type == "done" for e in events)
                if change == "revoke":
                    assert retained_record.revoked_at is not None
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["withdraw", "republish"])
def test_publication_changes_during_retrieval_block_pipeline(tmp_path, change):
    """A second committed session changes publication while retrieval awaits."""
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'race.db'}")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as setup:
                setup.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="可用片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="可用片段", source="来源", aliases=""),
                    KnowledgeRevision(id="rev2", knowledge_entry_id=1, title="示例", category="景点信息", content="新版片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="可用片段", source="来源"),
                ])
                binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="可用片段")
                review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
                fact = ReviewedFact(binding=binding, review=review)
                package = GuidePackage(package_id="race", facts=[fact])
                await append_review_record(setup, package_id="race", fact=fact)
                await setup.commit()

            class ChangingUpstream(Upstream):
                async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
                    async with factory() as writer:
                        entry = await writer.get(KnowledgeEntry, 1)
                        if change == "withdraw":
                            entry.withdrawn_at = NOW
                        else:
                            entry.published_revision_id = "rev2"
                        await writer.commit()
                    return await super().retrieve(query, normalized_query, top_k, scope)

            async with factory() as reader:
                upstream = ChangingUpstream()
                llm = _RecordingLLM()
                pipeline, _ = _pipeline(rag=upstream, llm=llm)
                pipeline.guide_package_consumer = make_consumer(reader, package, upstream)
                events = [e async for e in pipeline.stream_chat(ChatRequest(query="介绍示例", session_id="race", text_only=True))]
                assert upstream.calls == 1
                assert not llm.documents
                assert not any(e.type == "sources" and e.data.get("docs") for e in events)
                assert next(e.data for e in events if e.type == "done")["hit_level"] == "rag_insufficient"
        finally:
            await engine.dispose()
    asyncio.run(scenario())
