from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.api.chat import close_cached_llm_service
from app.api.vision import SUPPORTED_VISION_PROVIDERS, close_cached_vision_service
from app.api.voice import SUPPORTED_ASR_PROVIDERS
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.db.bootstrap import bootstrap_avatar_configs, bootstrap_experience_demo_feedback, bootstrap_quick_topics, bootstrap_sample_data
from app.db.deployment import legacy_frontend_dist, migrate_database, prepare_startup_database
from app.db.session import AsyncSessionLocal
from app.services.knowledge.jobs import run_import_worker, run_publication_worker
from app.services.provider_budget import ProviderBudget
from app.models import (  # noqa: F401
    AvatarConfig,
    BehaviorSummary,
    ChatLog,
    FAQEntryRecord,
    KnowledgeChunk,
    KnowledgeEntry,
    KnowledgeBlindSpot,
    QACacheEntry,
    QuickTopic,
    RouteTemplate,
    VisitorProfile,
    VisitorFeedback,
)
from app.schemas.common import HealthResponse


def configuration_failures(settings) -> list[str]:
    """Return local provider configuration failures without probing providers."""
    failures: list[str] = []
    llm_provider = settings.llm_provider.strip().lower()
    asr_provider = settings.asr_provider.strip().lower()
    tts_provider = settings.tts_provider.strip().lower()
    vision_provider = settings.vision_provider.strip().lower()

    if llm_provider == "":
        failures.append("llm_provider_unknown")
    elif llm_provider != "stub" and not settings.llm_api_key.strip():
        failures.append(
            f"{llm_provider}_api_key_missing" if llm_provider == "deepseek" else "llm_api_key_missing"
        )

    if asr_provider != "stub":
        if asr_provider not in SUPPORTED_ASR_PROVIDERS:
            failures.append("asr_provider_unknown")
        elif asr_provider == "volcengine":
            if not settings.volcengine_asr_ready:
                failures.append("volcengine_asr_api_key_missing")
        elif asr_provider == "bailian":
            if not settings.asr_api_key.strip():
                failures.append("asr_api_key_missing")
            elif not settings.bailian_asr_ready:
                failures.append("bailian_asr_configuration_incomplete")
            elif not settings.bailian_asr_app_ready:
                failures.append("bailian_asr_public_audio_base_url_missing")

    if tts_provider != "stub":
        if tts_provider not in {"bailian", "volcengine"}:
            failures.append("tts_provider_unknown")
        elif not settings.tts_ready:
            failures.append("tts_credential_missing")

    if vision_provider != "stub":
        if vision_provider not in SUPPORTED_VISION_PROVIDERS:
            failures.append("vision_provider_unknown")
        elif not all(
            value.strip()
            for value in (
                settings.vision_api_key,
                settings.vision_base_url,
                settings.vision_model,
            )
        ):
            failures.append("vision_configuration_incomplete")
    return failures


class SPAStaticFiles(StaticFiles):
    """Serve a built single-page app without swallowing missing API routes."""

    async def get_response(self, path: str, scope):
        normalized_path = path.replace("\\", "/").lstrip("/")
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or normalized_path.startswith("api/"):
                raise
            return await super().get_response("index.html", scope)
        if response.status_code == 404 and not normalized_path.startswith("api/"):
            return await super().get_response("index.html", scope)
        return response


def _run_migrations() -> None:
    """使用 Alembic 执行数据库迁移，替代 create_all。"""
    migrate_database(get_settings())


async def _bootstrap_on_startup(settings, *, include_demo: bool = False) -> None:
    await bootstrap_quick_topics()
    await bootstrap_avatar_configs()
    if include_demo:
        await bootstrap_sample_data()
        await bootstrap_experience_demo_feedback()


async def _verify_operations_demo_database(instance_id: str) -> None:
    if not instance_id:
        raise RuntimeError("Operations demo requires an isolated database identity.")
    try:
        async with AsyncSessionLocal() as session:
            rows = (await session.execute(text("SELECT id, instance_id FROM ops_demo_identity"))).all()
    except SQLAlchemyError:
        raise RuntimeError("Operations demo database has no readable identity.") from None
    if rows != [(1, instance_id)]:
        raise RuntimeError("Operations demo database identity does not match.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # The experimental in-process budget and SQLite ledger cannot protect an
    # acceptance run against rollback, multiple workers, or account charges.
    # Do not let their configuration be mistaken for a deployable guard.
    if settings.provider_budget_enabled:
        raise RuntimeError("Provider budget acceptance mode is not safe to start: durable budget control is not available.")
    app.state.provider_budget = ProviderBudget.from_settings(settings)
    security_failures = settings.production_security_failures
    if security_failures:
        raise RuntimeError(
            "Unsafe production security configuration: " + ", ".join(security_failures)
        )
    if settings.admin_demo_mode:
        await _verify_operations_demo_database(settings.admin_demo_instance_id)
    settings.ui_asset_upload_root.mkdir(parents=True, exist_ok=True)
    settings.knowledge_upload_root.mkdir(parents=True, exist_ok=True)
    settings.ui_asset_manifest_file.parent.mkdir(parents=True, exist_ok=True)
    await prepare_startup_database(
        settings,
        migrate=lambda _settings: _run_migrations(),
        initialize=_bootstrap_on_startup,
    )

    # 预加载模型，避免首次请求冷启动
    from app.api.chat import get_cached_embedder, get_cached_reranker
    from app.services.qa.runtime import get_runtime_faq_matcher, set_faq_semantic_index_failed
    set_faq_semantic_index_failed(False)
    # 预加载 embedder（~512MB）
    embedder = None
    try:
        embedder = get_cached_embedder(settings.embedding_model_name, str(settings.model_cache_root))
        app.state.embedding_model_available = True
    except Exception:
        app.state.embedding_model_available = False
        logging.getLogger(__name__).exception("Embedding model unavailable; starting with repository-backed retrieval.")

    # 预加载 reranker（~1GB）
    get_cached_reranker(
        settings.reranker_model_name,
        str(settings.model_cache_root),
        settings.reranker_batch_size,
        settings.reranker_max_length,
    )

    # Load exact/fuzzy FAQ first; a semantic-index failure must not prevent startup.
    async with AsyncSessionLocal() as session:
        await get_runtime_faq_matcher(session)
        if embedder is not None:
            try:
                await get_runtime_faq_matcher(session, embedder=embedder,
                                              semantic_threshold=settings.faq_semantic_threshold)
                app.state.faq_semantic_index_available = True
            except Exception:
                app.state.faq_semantic_index_available = False
                set_faq_semantic_index_failed(True)
                logging.getLogger(__name__).exception("FAQ semantic index unavailable; using exact and fuzzy matching.")

    publication_worker = asyncio.create_task(run_publication_worker(settings))
    import_worker = asyncio.create_task(run_import_worker(settings))

    yield
    publication_worker.cancel()
    import_worker.cancel()
    await asyncio.gather(publication_worker, import_worker, return_exceptions=True)
    await close_cached_llm_service()
    await close_cached_vision_service()


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(title=settings.app_name, lifespan=lifespan)
    app.state.provider_budget = ProviderBudget.from_settings(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(api_router)
    app.mount("/ui-assets", StaticFiles(directory=settings.ui_asset_upload_root, check_dir=False), name="ui-assets")

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(status="ok", service=settings.app_name)

    @app.get("/ready")
    async def ready() -> JSONResponse:
        failures: list[str] = []
        if getattr(app.state, "embedding_model_available", None) is False:
            failures.append("embedding_model_unavailable")
        from app.services.qa.runtime import faq_reload_failed, faq_semantic_index_failed
        if faq_reload_failed():
            failures.append("faq_reload_failed")
        if faq_semantic_index_failed():
            failures.append("faq_semantic_index_unavailable")
        async with AsyncSessionLocal() as session:
            try:
                result = await session.execute(select(func.count(KnowledgeChunk.chunk_id)))
                knowledge_count = result.scalar_one() or 0
                if knowledge_count == 0:
                    failures.append("knowledge_chunks_empty")
            except Exception:
                failures.append("database_unavailable")

        failures.extend(configuration_failures(settings))
        if settings.competition_mode and settings.llm_provider.strip().lower() == "stub":
            failures.append("llm_stub_not_competition_ready")
        if settings.competition_mode and settings.admin_password == "admin123" and "default_admin_password" not in failures:
            failures.append("default_admin_password")
        failures.extend(settings.production_security_failures)

        status_code = 200 if not failures else 503
        return JSONResponse(status_code=status_code, content={"status": "ready" if not failures else "not_ready", "failures": failures})

    # In the reviewer bundle the prebuilt Vue app lives next to the backend.
    # Mount it last so API routes, health checks, and uploaded UI assets retain
    # their normal paths; Vite development remains unaffected.
    frontend_dist = legacy_frontend_dist(settings)
    if settings.serve_frontend and (frontend_dist / "index.html").is_file():
        app.mount("/", SPAStaticFiles(directory=frontend_dist, html=True), name="frontend")

    return app


app = create_app()
