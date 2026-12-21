"""Disposable PostgreSQL + local BGE acceptance; run from backend after migration."""

import asyncio
import json
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url

from app.api.chat import build_pipeline, close_cached_llm_service
from app.core.config import get_settings
from app.db.session import AsyncSessionLocal, engine
from app.models.knowledge_workspace import KnowledgeState
from app.services.evolution.policy import EvolutionPolicyService, normalize_runtime_rules
from app.services.knowledge.jobs import run_publication_worker
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.retriever import RepositoryBackedRAGService
from main import app


async def main() -> None:
    settings = get_settings()
    url = make_url(settings.database_url)
    assert url.drivername == "postgresql+asyncpg" and not url.host
    assert (url.database or "").startswith("guide_test_")
    assert url.query.get("host", "").startswith("/private/tmp/")
    assert settings.chroma_persist_root.is_dir() and not any(settings.chroma_persist_root.iterdir())
    assert settings.llm_provider == settings.vision_provider == settings.asr_provider == settings.tts_provider == "stub"

    title = "合成测试蓝石园"
    # An exact title works in both arms; this is a lifecycle check, not a recall benchmark.
    query = title
    worker = asyncio.create_task(run_publication_worker(settings))
    try:
        async with AsyncSessionLocal() as session:
            policies = EvolutionPolicyService(session)
            default_row = await policies.get_policy_row()
            # The original evolution migration seeds this neutral row on an empty database.
            assert default_row is not None and default_row.version == 1
            assert default_row.candidate_id is None and json.loads(default_row.rules_json) == {}
            pipeline = await build_pipeline(session, settings)
            policy = pipeline.evolution_policy
            assert policy.version == 1 and policy.candidate_id is None
            assert policy.rules == normalize_runtime_rules(None)
            assert (policy.knowledge_epoch, policy.index_generation) == (1, 1)
            assert (policy.top_k(), policy.candidate_k(), policy.chunk_profile()) == (5, 20, "current")
            assert await policies.get_policy_row() is default_row
            print(json.dumps({"phase": "default runtime baseline", "policy": policy.to_dict(),
                              "seeded_default_row": default_row is not None},
                             ensure_ascii=False), flush=True)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            async def api(method, path, status, **kwargs):
                response = await client.request(method, path, **kwargs)
                assert response.status_code == status, (path, response.status_code, response.text)
                return response.json()

            auth = await api("POST", "/api/auth/login", 200, json={"password": settings.admin_password})
            client.headers["Authorization"] = f"Bearer {auth['token']}"

            async def index_status():
                return await api("GET", "/api/admin/knowledge-index-status", 200)

            async def publish(draft):
                job = await api("POST", "/api/knowledge-publications/", 202, json={
                    "idempotency_key": uuid4().hex,
                    "items": [{"entry_id": draft["id"], "revision_id": draft["draft_revision_id"],
                               "expected_version": draft["lock_version"]}],
                })
                for _ in range(300):
                    status = await api("GET", f"/api/knowledge-publications/{job['id']}", 200)
                    if status["state"] == "succeeded":
                        return
                    assert status["state"] != "failed", status
                    await asyncio.sleep(0.2)
                raise AssertionError("Publication worker did not finish")

            async def retrieve(phase, revision, *, vector, content=None):
                async with AsyncSessionLocal() as session:
                    rag = (await build_pipeline(session, settings)).rag_service
                    assert isinstance(rag, VectorBackedRAGService if vector else RepositoryBackedRAGService)
                    documents = await rag.retrieve(query, top_k=3)
                    mode = getattr(rag, "last_mode", "repository")
                    revisions = [doc.revision_id for doc in documents]
                    chunks = [doc.chunk_id for doc in documents]
                    assert revisions == ([revision] if revision else []), (phase, mode, revisions)
                    state = await index_status()
                    epoch = (await session.get(KnowledgeState, 1)).epoch
                    raw = []
                    active_index = None
                    if vector:
                        assert not rag.vector_store.pending_path.exists()
                        assert rag.vector_store.is_current(state["indexed_generation"])
                        active_index = json.loads(rag.vector_store.pointer_path.read_text(encoding="utf-8"))
                        assert active_index["generation"] == state["indexed_generation"]
                        hits = rag.vector_store.query(rag.embedder.embed(query), top_k=3,
                                                      generation=state["knowledge_generation"])
                        raw = [(hit.metadata["revision_id"], hit.metadata["chunk_id"]) for hit in hits]
                        if revision:
                            assert mode == "vector" and rag.last_vector_query_ms > 0
                            # Retired vectors may be present but must not appear in final evidence.
                            assert set(zip(revisions, chunks)).issubset(raw), (phase, raw)
                    if content is not None:
                        assert content in documents[0].content
                    print(json.dumps({"phase": phase, "index": state, "mode": mode,
                                      "active_index": active_index, "epoch": epoch,
                                      "revisions": revisions, "chunks": chunks,
                                      "raw_chroma": raw},
                                     ensure_ascii=False), flush=True)
                    return state, epoch

            assert not (await index_status())["current"]
            draft = await api("POST", "/api/knowledge/", 201, json={
                "title": title, "content": f"{title}虚构开放时间为上午八点。", "source": "合成验收资料",
            })
            await retrieve("draft hidden", None, vector=False)
            await publish(draft)
            first, _ = await retrieve("first publication uses fallback", draft["draft_revision_id"],
                                      vector=False, content="上午八点")
            assert not first["current"]

            report = (await api("POST", "/api/admin/build-rag-index", 200))["report"]
            assert report["indexed_chunks"] == 1
            indexed, indexed_epoch = await retrieve("managed rebuild", draft["draft_revision_id"],
                                                    vector=True, content="上午八点")
            assert indexed["current"] and indexed["knowledge_generation"] == indexed["indexed_generation"]

            revised = await api("PUT", f"/api/knowledge/{draft['id']}", 200,
                                json={"content": f"{title}虚构开放时间改为上午九点。"})
            await retrieve("old revision stays visible while editing", draft["draft_revision_id"],
                           vector=True, content="上午八点")
            await publish(revised)

            updated, updated_epoch = await retrieve("incremental publication", revised["draft_revision_id"],
                                                     vector=True, content="上午九点")
            assert updated == indexed and updated_epoch > indexed_epoch

            await api("DELETE", f"/api/knowledge/{draft['id']}", 200)
            _, withdrawn_epoch = await retrieve("withdrawn revision hidden", None, vector=True)
            assert withdrawn_epoch > updated_epoch
            report = (await api("POST", "/api/admin/build-rag-index", 200))["report"]
            assert report["indexed_chunks"] == 0
            await retrieve("empty rebuilt index", None, vector=True)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await close_cached_llm_service()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
