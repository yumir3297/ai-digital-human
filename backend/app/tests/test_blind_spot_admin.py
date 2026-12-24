import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api import admin
from app.api import knowledge
from app.api.auth import create_admin_token
from app.core.config import get_settings
from app.core.deps import get_db_session
from app.core.exceptions import register_exception_handlers
from app.models.faq import FAQEntryRecord
from app.models.knowledge_blind_spot import KnowledgeBlindSpot
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.services.qa.blind_spot_tracker import BlindSpotTracker
from app.services.qa.faq_matcher import FAQMatcher
from app.repositories.chat_log import ChatLogRepository
from app.tests.async_db import open_test_session


@pytest.mark.parametrize("fail", [False, True])
def test_resolve_faq_and_epoch_commit_together(tmp_path, monkeypatch, fail):
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models.knowledge_workspace import KnowledgeState
    from app.repositories.faq import FAQRepository
    from app.schemas.blind_spot import ResolveBlindSpotWithFAQRequest
    from app.services.qa.blind_spot_resolution import BlindSpotResolutionService

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / "faq-epoch.db"))
        try:
            await BlindSpotTracker(KnowledgeBlindSpotRepository(session)).record(raw_query="测试", normalized_query="测试")
            blind_id = (await session.scalars(select(KnowledgeBlindSpot))).first().id
            session.add(KnowledgeState(id=1, epoch=10))
            await session.commit()
            service = BlindSpotResolutionService(KnowledgeBlindSpotRepository(session), FAQRepository(session))
            if fail:
                async def reject(*args, **kwargs):
                    raise RuntimeError("injected failure")
                monkeypatch.setattr(service.blind_spot_repository, "mark_resolved_with_faq", reject)
            payload = ResolveBlindSpotWithFAQRequest(faq_id="epoch-test", category="测试", aliases=["测试"], answer="回答", sources=["资料"])
            if fail:
                with pytest.raises(RuntimeError, match="injected failure"):
                    await service.resolve_with_faq(blind_id, payload)
                await session.rollback()
            else:
                await service.resolve_with_faq(blind_id, payload)
            async with async_sessionmaker(engine, expire_on_commit=False)() as observer:
                assert (await observer.get(KnowledgeState, 1)).epoch == (10 if fail else 11)
                assert (await observer.get(FAQEntryRecord, "epoch-test") is not None) is (not fail)
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def build_client(db_path, monkeypatch):
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(admin.router, prefix="/api/admin")
    app.include_router(knowledge.router, prefix="/api/knowledge")

    async def override_db_session():
        engine, session = await open_test_session(str(db_path))
        try:
            yield session
        finally:
            await session.close()
            await engine.dispose()

    app.dependency_overrides[get_db_session] = override_db_session

    async def fake_reload_runtime_faq_matcher(session):
        return 7.5

    monkeypatch.setattr(admin, "reload_runtime_faq_matcher", fake_reload_runtime_faq_matcher)
    monkeypatch.setattr(
        admin,
        "get_runtime_faq_stats",
        lambda: {"entry_count": 89, "semantic_alias_count": 205},
    )
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {create_admin_token(get_settings().admin_token_secret)}"})
    return client


def test_faq_save_reports_committed_state_when_reload_fails(tmp_path, monkeypatch):
    db_path = tmp_path / "reload-failure.db"
    client = build_client(db_path, monkeypatch)

    async def seed():
        engine, session = await open_test_session(str(db_path))
        try:
            await BlindSpotTracker(KnowledgeBlindSpotRepository(session)).record(raw_query="测试问题", normalized_query="测试问题")
            return (await session.scalars(select(KnowledgeBlindSpot))).first().id
        finally:
            await session.close()
            await engine.dispose()

    blind_id = asyncio.run(seed())
    async def fail_reload(_session):
        raise RuntimeError("private failure details")
    monkeypatch.setattr(admin, "reload_runtime_faq_matcher", fail_reload)
    response = client.post(f"/api/admin/blind-spots/{blind_id}/resolve-with-faq", json={
        "faq_id": "test_faq", "category": "测试", "aliases": ["测试问题"],
        "answer": "测试答案", "sources": ["测试来源"],
    })
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "faq_saved_reload_failed"
    assert "private failure details" not in response.text

    async def check():
        engine, session = await open_test_session(str(db_path))
        try:
            assert await session.get(FAQEntryRecord, "test_faq") is not None
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(check())


def test_data_sync_reports_saved_when_post_commit_reload_fails(monkeypatch):
    committed = []
    class Importer:
        def __init__(self, *_args): pass
        async def sync(self):
            committed.append(True)
            return object()
    async def fail_reload(_session):
        raise RuntimeError("index unavailable")
    monkeypatch.setattr(admin, "ProcessedDataImporter", Importer)
    monkeypatch.setattr(admin, "reload_runtime_faq_matcher", fail_reload)
    with pytest.raises(HTTPException) as error:
        asyncio.run(admin.sync_processed_data(session=object(), settings=get_settings()))
    assert committed == [True]
    assert error.value.status_code == 503
    assert error.value.detail["code"] == "faq_saved_reload_failed"


def test_admin_can_refresh_faq_without_reimporting_data(tmp_path, monkeypatch):
    client = build_client(tmp_path / "faq-refresh.db", monkeypatch)
    calls = []
    async def reload_faq(_session):
        calls.append("reload")
        return 3.5
    monkeypatch.setattr(admin, "reload_runtime_faq_matcher", reload_faq)
    response = client.post("/api/admin/refresh-faq")
    assert response.status_code == 200
    assert response.json()["faq_reload_ms"] == 3.5
    assert response.json()["scope"] == "current_process"
    assert calls == ["reload"]
    client.headers.pop("Authorization")
    assert client.post("/api/admin/refresh-faq").status_code == 401
    assert calls == ["reload"]


def test_admin_lists_and_resolves_blind_spot_with_faq(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "blind-spot-admin.db"
    client = build_client(db_path, monkeypatch)

    async def scenario():
        engine, session = await open_test_session(str(db_path))
        try:
            tracker = BlindSpotTracker(KnowledgeBlindSpotRepository(session))
            primary = await tracker.record(raw_query="卫生间在哪里", normalized_query="卫生间在哪里")
            await tracker.record(raw_query="景区厕所在哪", normalized_query="卫生间在哪里")
            await tracker.record(raw_query="哪里可以租充电宝", normalized_query="哪里可以租充电宝")
            return primary.id
        finally:
            await session.close()
            await engine.dispose()

    primary_id = asyncio.run(scenario())

    list_response = client.get("/api/admin/blind-spots", params={"status": "open", "limit": 10})
    assert list_response.status_code == 200
    assert [item["hit_count"] for item in list_response.json()] == [2, 1]
    assert list_response.json()[0]["raw_query_samples"] == ["卫生间在哪里", "景区厕所在哪"]
    for key in ("first_seen_at", "last_seen_at"):
        assert list_response.json()[0][key].endswith("Z")

    payload = {
        "faq_id": "faq_admin_restroom_001",
        "category": "实用信息",
        "aliases": ["景区卫生间位置"],
        "answer": "卫生间位置信息请以景区现场导览标识为准。",
        "sources": ["景区运营后台人工核验"],
    }
    resolve_response = client.post(
        f"/api/admin/blind-spots/{primary_id}/resolve-with-faq",
        json=payload,
    )

    assert resolve_response.status_code == 200
    body = resolve_response.json()
    assert body["blind_spot"]["status"] == "open"
    assert body["blind_spot"]["resolution_type"] == "faq"
    assert body["blind_spot"]["resolved_at"] is None
    assert body["blind_spot"]["verification_after"].endswith("Z")
    assert body["faq_id"] == "faq_admin_restroom_001"
    assert body["faq_reload_ms"] == 7.5
    assert body["faq_index_count"] == 89
    assert body["semantic_alias_count"] == 205

    async def verify():
        engine, session = await open_test_session(str(db_path))
        try:
            blind_spot = await session.get(KnowledgeBlindSpot, primary_id)
            faq = await session.get(FAQEntryRecord, "faq_admin_restroom_001")
            assert blind_spot is not None
            assert blind_spot.resolved_faq_id == "faq_admin_restroom_001"
            assert blind_spot.category == "实用信息"
            assert blind_spot.resolved_at is None
            assert faq is not None
            assert json.loads(faq.aliases_json) == [
                "景区卫生间位置",
                "卫生间在哪里",
                "景区厕所在哪",
            ]
            assert json.loads(faq.sources_json) == ["景区运营后台人工核验"]
            matcher = FAQMatcher()
            await matcher.load_from_db(session)
            assert matcher.match("卫生间在哪里").entry.id == "faq_admin_restroom_001"
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(verify())

    resolved_response = client.get("/api/admin/blind-spots", params={"status": "resolved"})
    assert resolved_response.status_code == 200
    assert resolved_response.json() == []

    from datetime import UTC, datetime

    async def log_answer():
        from app.services.qa.answer_fast_paths import resolve_faq_path

        engine, session = await open_test_session(str(db_path))
        try:
            matcher = FAQMatcher()
            await matcher.load_from_db(session)
            decision = resolve_faq_path(matcher.match("卫生间在哪里"), audience=None, persona="")
            log = await ChatLogRepository(session).create(
                session_id="real-local-visitor", raw_query="卫生间在哪里", normalized_query="卫生间在哪里",
                answer=decision.answer, sources=decision.sources, hit_level=decision.hit_level, latency_ms=1,
                answer_completion="complete", answer_started_at=datetime.now(UTC),
            )
            return log.id
        finally:
            await session.close()
            await engine.dispose()

    path = f"/api/admin/blind-spots/{primary_id}/verify"
    assert client.post(path).json()["result"] is None
    log_id = asyncio.run(log_answer())
    preview = client.post(path).json()
    assert preview["result"] == "passed" and preview["blind_spot"]["status"] == "open"
    confirm = {"log_id": log_id, "version": preview["blind_spot"]["verification_version"]}
    assert client.post(path, json={**confirm, "version": "old"}).status_code == 409
    confirmed = client.post(path, json=confirm).json()["blind_spot"]
    assert confirmed["status"] == "resolved" and confirmed["verification_log_id"] == log_id
    assert confirmed["resolved_at"].endswith("Z")
    assert client.post(path, json=confirm).json()["blind_spot"] == confirmed
    assert client.post(f"/api/admin/blind-spots/{primary_id}/resolve-with-faq", json=payload).json()["blind_spot"] == confirmed
    other = list_response.json()[1]
    shared = client.post(f"/api/admin/blind-spots/{other['id']}/resolve-with-faq", json={
        **payload, "answer": "已调整位置，请看现场新标识。", "aliases": [other["normalized_query"]],
    }).json()["blind_spot"]
    reset = client.get("/api/admin/blind-spots", params={"spot_id": primary_id}).json()[0]
    assert reset["status"] == "open" and reset["verification_log_id"] is None
    assert reset["verification_version"] == shared["verification_version"] != confirmed["verification_version"]
    assert client.post(path, json=confirm).status_code == 409
    client.headers.pop("Authorization")
    assert client.post(path).status_code == 401


def test_resolve_with_faq_updates_existing_faq_and_validates_input(tmp_path, monkeypatch) -> None:
    db_path = tmp_path / "blind-spot-admin.db"
    client = build_client(db_path, monkeypatch)

    async def scenario():
        engine, session = await open_test_session(str(db_path))
        try:
            tracker = BlindSpotTracker(KnowledgeBlindSpotRepository(session))
            blind_spot = await tracker.record(raw_query="母婴室在哪里", normalized_query="母婴室在哪里")
            blind_spot_id = blind_spot.id
            session.add(
                FAQEntryRecord(
                    id="faq_admin_service_001",
                    category="旧分类",
                    aliases_json='["旧问法"]',
                    answer="旧答案",
                    sources_json='["旧来源"]',
                )
            )
            await session.commit()
            return blind_spot_id
        finally:
            await session.close()
            await engine.dispose()

    blind_spot_id = asyncio.run(scenario())

    invalid_response = client.post(
        f"/api/admin/blind-spots/{blind_spot_id}/resolve-with-faq",
        json={
            "faq_id": "faq_admin_service_001",
            "category": "实用信息",
            "aliases": ["母婴室位置"],
            "answer": "请查看现场标识。",
            "sources": ["   "],
        },
    )
    assert invalid_response.status_code == 422

    update_response = client.post(
        f"/api/admin/blind-spots/{blind_spot_id}/resolve-with-faq",
        json={
            "faq_id": "faq_admin_service_001",
            "category": "实用信息",
            "aliases": ["母婴室位置"],
            "answer": "母婴室位置请以现场服务台说明为准。",
            "sources": ["景区服务台人工核验"],
        },
    )
    assert update_response.status_code == 200

    async def verify():
        engine, session = await open_test_session(str(db_path))
        try:
            faq = await session.scalar(select(FAQEntryRecord).where(FAQEntryRecord.id == "faq_admin_service_001"))
            assert faq is not None
            assert faq.category == "实用信息"
            assert faq.answer == "母婴室位置请以现场服务台说明为准。"
            assert json.loads(faq.aliases_json) == ["母婴室位置", "母婴室在哪里"]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(verify())

    missing_response = client.post(
        "/api/admin/blind-spots/99999/resolve-with-faq",
        json={
            "faq_id": "faq_missing",
            "category": "实用信息",
            "aliases": ["不存在"],
            "answer": "不存在",
            "sources": ["人工核验"],
        },
    )
    assert missing_response.status_code == 404


def test_concurrent_faq_publish_and_confirmation_are_idempotent(tmp_path):
    from datetime import UTC, datetime
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from app.models.knowledge_workspace import KnowledgeState
    from app.repositories.faq import FAQRepository
    from app.schemas.blind_spot import ConfirmBlindSpotVerification, ResolveBlindSpotWithFAQRequest
    from app.services.qa.blind_spot_resolution import BlindSpotResolutionService
    from app.services.qa.blind_spot_verification import BlindSpotVerificationService
    from app.services.qa.answer_fast_paths import resolve_faq_path
    from app.services.operations import as_utc

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / "concurrent.sqlite"))
        async with session:
            try:
                query = "合成并发复验问题"
                spot = await BlindSpotTracker(KnowledgeBlindSpotRepository(session)).record(raw_query=query, normalized_query=query)
                spot_id = spot.id
                make_session = async_sessionmaker(engine, expire_on_commit=False)
                payload = ResolveBlindSpotWithFAQRequest(faq_id="concurrent-faq", category="测试", aliases=[query], answer="固定答案", sources=["合成来源"])

                async def publish():
                    async with make_session() as writer:
                        entry = await BlindSpotResolutionService(KnowledgeBlindSpotRepository(writer), FAQRepository(writer)).resolve_with_faq(spot_id, payload)
                        return entry.verification_version, entry.verification_after

                first, second = await asyncio.gather(publish(), publish())
                assert first == second
                assert (await session.get(KnowledgeState, 1)).epoch == 2
                matcher = FAQMatcher()
                await matcher.load_from_db(session)
                faq = resolve_faq_path(matcher.match(query), audience=None, persona="")
                log = await ChatLogRepository(session).create(
                    session_id="visitor-concurrency", raw_query=query, normalized_query=query, answer=faq.answer,
                    sources=faq.sources, hit_level=faq.hit_level, latency_ms=1, answer_completion="complete",
                    answer_started_at=datetime.now(UTC),
                )
                confirmation = ConfirmBlindSpotVerification(log_id=log.id, version=first[0])

                async def confirm():
                    async with make_session() as writer:
                        item, *_ = await BlindSpotVerificationService(writer).recheck(spot_id, confirmation=confirmation)
                        return item.status, as_utc(item.resolved_at)

                first, second = await asyncio.gather(confirm(), confirm())
                assert first == second and first[0] == "resolved" and first[1] is not None
            finally:
                await engine.dispose()

    asyncio.run(scenario())


def test_document_verification_rejects_uncited_candidates_cache_fallback_and_old_revision(tmp_path):
    from datetime import UTC, datetime, timedelta
    from app.models.knowledge_chunk import KnowledgeChunk
    from app.schemas.knowledge import KnowledgeCreate
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.knowledge.workspace import KnowledgeWorkspaceService
    from app.services.qa.blind_spot_verification import BlindSpotVerificationService
    from app.tests.test_knowledge_publication import FakeEmbedder, FakeVectorStore
    from app.models.knowledge_workspace import KnowledgeState

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / "document.sqlite"))
        try:
            query = "合成文档复验问题"
            spot = await BlindSpotTracker(KnowledgeBlindSpotRepository(session)).record(raw_query=query, normalized_query=query)
            spot_id = spot.id
            session.add(KnowledgeState(id=1, epoch=1))
            await session.commit()
            entry, draft = await KnowledgeWorkspaceService(session).save_draft(None, KnowledgeCreate(
                title=query, content="本地合成写明 19:30 开门。", source="合成公告", aliases=[query],
            ))
            spot.resolution_type = "document"
            spot.resolved_knowledge_id = entry.id
            await session.commit()
            publish = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            job = await publish.create_publication([{"entry_id": entry.id, "revision_id": draft.id,
                "expected_version": entry.lock_version}], idempotency_key="document-verification")
            entry_id, draft_id = entry.id, draft.id
            await publish.run_publication(job.id)
            chunk = await session.scalar(select(KnowledgeChunk).where(KnowledgeChunk.revision_id == draft_id))
            assert chunk is not None
            good = {"evidence_id": "证据1", "entry_id": entry_id, "revision_id": draft_id,
                    "chunk_id": chunk.chunk_id, "source": chunk.source}
            check = BlindSpotVerificationService(session)

            async def answer(text, *, sources=None, hit="rag", completion="complete", provider="test", **overrides):
                fields = dict(session_id="local-browser-visitor", raw_query=query, normalized_query=query,
                              answer=text, sources=[good] if sources is None else sources, hit_level=hit,
                              latency_ms=1, answer_completion=completion, answer_provider=provider,
                              answer_started_at=datetime.now(UTC))
                return await ChatLogRepository(session).create(**(fields | overrides))

            for text, kwargs, expected in (
                ("无证据标记", {}, "missing_evidence"),
                ("用了不同出处[证据2]", {}, "missing_evidence"),
                ("引用对象不存在[证据1]", {"sources": [good | {"chunk_id": "unknown"}]}, "missing_evidence"),
                ("引用旧版[证据1]", {"sources": [good | {"revision_id": "old"}]}, "missing_evidence"),
                ("同版本但内容不匹配[证据1]", {"sources": [good | {"chunk_id": None, "snippet": "另一个片段"}]}, "missing_evidence"),
                ("服务失败[证据1]", {"hit": "rag_llm_fallback"}, "answer_failed"),
                ("回答中断[证据1]", {"completion": "incomplete"}, "incomplete"),
            ):
                log = await answer(text, **kwargs)
                current, chosen, result, origins = await check.recheck(spot_id)
                assert (current.status, chosen.id, result, origins) == ("open", log.id, expected, [])

            log = await answer("19:30 开门[证据1]")
            await answer("缓存不是复验[证据1]", hit="cache")
            await answer("演示历史数据[证据1]", session_id="ops-demo:history")
            await answer("发布前已开始[证据1]", answer_started_at=datetime.now(UTC) - timedelta(days=1))
            current, chosen, result, origins = await check.recheck(spot_id)
            assert (current.status, chosen.id, result, origins) == ("open", log.id, "passed", ["合成公告"])
            full_revision = await answer("19:30 开门[证据1]", sources=[good | {
                "chunk_id": None, "snippet": "本地合成写明 19:30 开门。",
            }])
            current, chosen, result, origins = await check.recheck(spot_id)
            assert (current.status, chosen.id, result, origins) == ("open", full_revision.id, "passed", ["合成公告"])
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_synthetic_visitor_to_blind_spot_faq_and_knowledge_publication_lifecycle(tmp_path):
    """Exercise the actual chat pipeline and publish/replace/withdraw boundaries in isolated SQLite."""
    from uuid import uuid4
    from app.models.knowledge_blind_spot import KnowledgeBlindSpot
    from app.models.knowledge import KnowledgeEntry
    from app.models.knowledge_workspace import KnowledgeState
    from app.models.qa_cache import QACacheEntry
    from app.repositories.chat_log import ChatLogRepository
    from app.repositories.knowledge import KnowledgeRepository
    from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
    from app.repositories.qa_cache import QACacheRepository
    from app.repositories.route import RouteRepository
    from app.repositories.visitor import VisitorRepository
    from app.repositories.visitor_memory import VisitorMemoryRepository
    from app.repositories.quick_topic import QuickTopicRepository
    from app.repositories.faq import FAQRepository
    from app.schemas.chat import ChatRequest
    from app.schemas.knowledge import KnowledgeCreate, KnowledgeUpdate
    from app.schemas.blind_spot import ResolveBlindSpotWithFAQRequest
    from app.services.knowledge.publication import KnowledgePublicationService
    from app.services.knowledge.workspace import KnowledgeWorkspaceService
    from app.services.qa.cache import QACache
    from app.services.rag.query_rewriter import QueryRewriter
    from app.services.qa.pipeline import QAPipeline
    from app.services.rag.retriever import RepositoryBackedRAGService
    from app.services.rag.reranker import Reranker
    from app.services.qa.faq_matcher import FAQMatcher
    from app.services.qa.blind_spot_tracker import BlindSpotTracker
    from app.services.qa.followup_suggestions import FollowUpSuggestionService
    from app.services.qa.guided_selector import GuidedSelectionResolver
    from app.services.qa.blind_spot_resolution import BlindSpotResolutionService
    from app.services.knowledge.visibility import VisibilityService
    from app.tests.test_knowledge_publication import FakeEmbedder, FakeVectorStore

    async def scenario():
        engine, session = await open_test_session(str(tmp_path / "visitor-blindspot-lifecycle.sqlite"))
        try:
            session.add(KnowledgeState(id=1, epoch=1))
            await session.commit()
            faq_matcher = FAQMatcher()
            await faq_matcher.load_from_db(session)
            rag = RepositoryBackedRAGService(KnowledgeRepository(session), QueryRewriter(), Reranker())
            class StubLLM:
                async def stream_chat(self, *_args, **_kwargs):
                    yield "合成回答"
            pipeline = QAPipeline(
                query_rewriter=QueryRewriter(), faq_matcher=faq_matcher,
                qa_cache=QACache(QACacheRepository(session), ttl_seconds=3600),
                rag_service=rag, llm_service=StubLLM(), tts_service=type("TTS", (), {"synthesize": lambda *_: None})(),
                speech_profile=None, avatar_service=None, chat_log_repository=ChatLogRepository(session),
                visitor_repository=VisitorRepository(session), visitor_memory_repository=VisitorMemoryRepository(session),
                guided_selector=GuidedSelectionResolver(KnowledgeRepository(session), QuickTopicRepository(session), RouteRepository(session)),
                followup_suggestions=FollowUpSuggestionService(),
                blind_spot_tracker=BlindSpotTracker(KnowledgeBlindSpotRepository(session)),
                answer_cache_namespace="blind-spot-lifecycle-test", visibility_service=VisibilityService(session),
            )
            query = f"合成专属未命中问题{uuid4().hex[:10]}是什么"
            request = ChatRequest(query=query, session_id=f"guest-{uuid4().hex[:8]}", text_only=True)
            first_events = [event async for event in pipeline.stream_chat(request)]
            assert any(event.type == "text" for event in first_events)
            assert not any(event.type == "sources" and event.data.get("sources") for event in first_events)
            blind = await session.scalar(select(KnowledgeBlindSpot).where(KnowledgeBlindSpot.normalized_query == QueryRewriter().rewrite(query)))
            assert blind is not None and blind.status == "open" and blind.hit_count == 1

            # Distinct FAQ case: invalid human review input must not mark the spot resolved.
            faq_query = f"合成FAQ单独问题{uuid4().hex[:8]}在哪里"
            faq_spot = await BlindSpotTracker(KnowledgeBlindSpotRepository(session)).record(raw_query=faq_query, normalized_query=faq_query)
            faq_service = BlindSpotResolutionService(KnowledgeBlindSpotRepository(session), FAQRepository(session))
            valid_faq = ResolveBlindSpotWithFAQRequest(faq_id=f"faq-test-{uuid4().hex[:8]}", category="实用信息", aliases=[faq_query], answer="合成 FAQ 已人工审核答案", sources=["隔离验收合成来源"])
            with pytest.raises(Exception):
                ResolveBlindSpotWithFAQRequest(faq_id=valid_faq.faq_id, category="测试", aliases=[faq_query], answer="答案", sources=[])
            assert (await session.get(KnowledgeBlindSpot, faq_spot.id)).status == "open"
            await faq_service.resolve_with_faq(faq_spot.id, valid_faq)
            await faq_matcher.load_from_db(session)
            assert faq_matcher.match(faq_query).entry.id == valid_faq.faq_id

            # Cache is populated before resolution; the resolution service must clear DB cache.
            cache = QACache(QACacheRepository(session), ttl_seconds=3600)
            await cache.set("cache-probe", "stale synthetic answer", [], epoch=1)
            cache_probe = await session.scalar(select(QACacheEntry).where(QACacheEntry.normalized_query == "e1:cache-probe"))
            assert cache_probe is not None
            another = await BlindSpotTracker(KnowledgeBlindSpotRepository(session)).record(raw_query="cache-probe-question", normalized_query="cache-probe-question")
            await BlindSpotResolutionService(KnowledgeBlindSpotRepository(session), FAQRepository(session)).resolve_with_faq(another.id, ResolveBlindSpotWithFAQRequest(faq_id=f"faq-cache-{uuid4().hex[:8]}", category="测试", aliases=["cache-probe-question"], answer="fresh", sources=["synthetic"]))
            assert await session.scalar(select(QACacheEntry.id).where(QACacheEntry.normalized_query == "e1:cache-probe")) is None

            workspace = KnowledgeWorkspaceService(session)
            entry, draft = await workspace.save_draft(None, KnowledgeCreate(title="隔离盲区验收", category="实用信息", content="版本一草稿", source="人工合成核验", aliases=[query]))
            entry_id, draft_id = entry.id, draft.id
            assert await KnowledgeRepository(session).search(query) == []
            service = KnowledgePublicationService(session, FakeEmbedder(), FakeVectorStore())
            job = await service.create_publication([{"entry_id": entry_id, "revision_id": draft_id, "expected_version": entry.lock_version}], idempotency_key=f"blindspot-publish-{uuid4()}")
            await service.run_publication(job.id)
            assert (await service.get_publication(job.id)).state == "succeeded"
            assert await KnowledgeRepository(session).search(query)
            old_revision = (await session.get(KnowledgeEntry, entry_id)).published_revision_id
            entry, replacement = await workspace.save_draft(entry_id, KnowledgeUpdate(content="版本二已人工复核", expected_version=entry.lock_version), expected_version=entry.lock_version)
            assert await KnowledgeRepository(session).search(query)
            assert (await session.get(KnowledgeEntry, entry_id)).published_revision_id == old_revision
            replace_job = await service.create_publication([{"entry_id": entry_id, "revision_id": replacement.id, "expected_version": entry.lock_version}], idempotency_key=f"blindspot-replace-{uuid4()}")
            await service.run_publication(replace_job.id)
            refreshed = await session.get(KnowledgeEntry, entry_id)
            assert refreshed.published_revision_id == replacement.id and replacement.content == "版本二已人工复核"
            assert (await session.get(KnowledgeState, 1)).epoch >= 3
            withdrawn_cache = QACache(QACacheRepository(session), ttl_seconds=3600)
            await withdrawn_cache.set("withdraw-probe", "stale pre-withdrawal synthetic answer", [], epoch=(await session.get(KnowledgeState, 1)).epoch)
            assert await session.scalar(select(QACacheEntry.id).where(QACacheEntry.normalized_query.like("%withdraw-probe%"))) is not None
            await workspace.withdraw(entry_id, expected_version=refreshed.lock_version)
            withdrawn = await session.get(KnowledgeEntry, entry_id)
            assert withdrawn.withdrawn_at is not None and withdrawn.published_revision_id is None
            assert await KnowledgeRepository(session).search(query) == []
            assert await session.scalar(select(QACacheEntry.id).where(QACacheEntry.normalized_query.like("%withdraw-probe%"))) is None
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())
