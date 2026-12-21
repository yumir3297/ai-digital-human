from __future__ import annotations

import asyncio
import logging

from app.core.config import Settings
from app.db.session import AsyncSessionLocal
from app.services.knowledge.publication import KnowledgePublicationService
from app.services.knowledge.imports import KnowledgeImportService

logger = logging.getLogger(__name__)


async def recover_pending_vector_intents(vector_store, *, session_factory=None, batch_size: int = 20, after_id: str = "") -> tuple[int, str]:
    """Try each pending intent once per scan; failures remain pending for retry."""
    factory = session_factory or AsyncSessionLocal
    batch_size = max(1, min(batch_size, 100))
    recovered = 0
    async with factory() as session:
        ids = await KnowledgePublicationService(session).pending_vector_intent_ids(
            after_id=after_id, limit=batch_size
        )
    for intent_id in ids:
        try:
            async with factory() as session:
                if await KnowledgePublicationService(session, vector_store=vector_store).recover_vector_intent(intent_id):
                    recovered += 1
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.error("Vector publication intent %s remains pending", intent_id)
    return recovered, ids[-1] if len(ids) == batch_size else ""


async def run_publication_worker(settings: Settings) -> None:
    """Poll persisted jobs so queued/expired work resumes after process restart."""
    from app.api.chat import get_cached_embedder, get_cached_vector_store

    recovery_cursor = ""
    while True:
        try:
            vector_store = get_cached_vector_store(
                str(settings.chroma_persist_root), settings.rag_collection_name
            )
            _, recovery_cursor = await recover_pending_vector_intents(vector_store, after_id=recovery_cursor)
            async with AsyncSessionLocal() as session:
                queue = KnowledgePublicationService(session)
                job_ids = await queue.pending_job_ids()

            if job_ids:
                embedder = await asyncio.to_thread(
                    get_cached_embedder,
                    settings.embedding_model_name,
                    str(settings.model_cache_root),
                )
                progressed = False
                for job_id in job_ids:
                    async with AsyncSessionLocal() as session:
                        service = KnowledgePublicationService(session, embedder, vector_store)
                        if await service.run_publication(job_id):
                            progressed = True
                if not progressed:
                    await asyncio.sleep(1)
            else:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Knowledge publication worker iteration failed exception_type=%s", type(exc).__name__)
            await asyncio.sleep(2)


async def run_import_worker(settings: Settings) -> None:
    while True:
        job_id = None
        stage = "polling"
        try:
            async with AsyncSessionLocal() as session:
                queue = KnowledgeImportService(session, settings)
                job_ids = await queue.pending_job_ids()
            if job_ids:
                for job_id in job_ids:
                    stage = "processing"
                    async with AsyncSessionLocal() as session:
                        await KnowledgeImportService(session, settings).run_import(job_id)
            else:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Knowledge import worker iteration failed stage=%s job_id=%s exception_type=%s",
                         stage, job_id, type(exc).__name__)
            await asyncio.sleep(2)
