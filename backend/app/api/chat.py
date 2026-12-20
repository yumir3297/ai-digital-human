from __future__ import annotations

import asyncio
from time import perf_counter

import logging
from hashlib import sha256
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.db.session import AsyncSessionLocal
from app.models.avatar_config import AvatarConfig
from app.repositories.chat_log import ChatLogRepository
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.repositories.qa_cache import QACacheRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.repositories.visitor import VisitorRepository
from app.repositories.visitor_memory import VisitorMemoryRepository
from app.schemas.chat import ChatRequest
from app.services.llm.prompt_builder import SYSTEM_PROMPT_VERSION
from app.services.avatar.stub import StubAvatarService
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.cache import QACache
from app.services.knowledge.visibility import VisibilityService
from app.services.qa.blind_spot_tracker import BlindSpotTracker
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guideloop import GuideLoop
from app.services.qa.guidematch import GuideMatch
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.services.qa.intent_router import IntentRouter
from app.services.qa.pipeline import QAPipeline
from app.services.qa.stream_events import StreamEvent
from app.services.qa.runtime import get_runtime_faq_matcher
from app.services.evolution.policy import EvolutionPolicyService
from app.services.evolution.recorder import EvolutionSampleRecorder
from app.services.rag.bm25_reranker import BM25Reranker
from app.services.rag.cross_encoder_reranker import CrossEncoderReranker
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.embedder import SentenceTransformerEmbedder
from app.services.rag.reranker import Reranker
from app.services.rag.resilient_reranker import ResilientReranker
from app.services.rag.retriever import RepositoryBackedRAGService
from app.services.rag.vector_store import ChromaVectorStore
from app.services.tts.factory import build_streaming_tts_service, build_tts_service
from app.services.tts.stub import StubTTSService
from app.services.tts.welcome_cache import (
    _derive_model_key,
    generate_and_cache,
    get_cached,
    get_welcome_text,
)


router = APIRouter()
logger = logging.getLogger(__name__)
_cached_llm_service: OpenAICompatibleLLMService | None = None
_cached_llm_signature: tuple | None = None
@lru_cache(maxsize=2)
def get_cached_embedder(model_name: str, cache_dir: str) -> SentenceTransformerEmbedder:
    return SentenceTransformerEmbedder(
        model_name,
        cache_dir=Path(cache_dir),
        local_files_only=True,
    )


@lru_cache(maxsize=2)
def get_cached_vector_store(persist_dir: str, collection_name: str) -> ChromaVectorStore:
    return ChromaVectorStore(Path(persist_dir), collection_name)


@lru_cache(maxsize=2)
def get_cached_reranker(
    model_name: str,
    cache_dir: str,
    batch_size: int,
    max_length: int,
) -> ResilientReranker:
    try:
        fallback: Reranker | None = BM25Reranker()
    except Exception:
        logger.exception("BM25 reranker initialization failed; stable vector order is the final fallback.")
        fallback = None

    try:
        primary: Reranker | None = CrossEncoderReranker(
            model_name=model_name,
            cache_dir=Path(cache_dir),
            batch_size=batch_size,
            max_length=max_length,
            local_files_only=True,
        )
    except Exception:
        logger.exception(
            "CrossEncoder reranker is unavailable in the local D-drive cache; using explicit fallback."
        )
        primary = None

    return ResilientReranker(primary=primary, fallback=fallback)


def get_cached_llm_service(settings: Settings) -> OpenAICompatibleLLMService:
    global _cached_llm_service, _cached_llm_signature
    signature = (
        settings.llm_provider,
        settings.llm_base_url,
        settings.llm_model,
        sha256(settings.llm_api_key.encode("utf-8")).hexdigest() if settings.llm_api_key else "",
        settings.llm_temperature,
        settings.llm_max_tokens,
        settings.llm_connect_timeout_seconds,
        settings.llm_first_token_timeout_seconds,
        settings.llm_read_timeout_seconds,
        settings.llm_total_timeout_seconds,
        settings.llm_max_concurrency,
        settings.llm_max_evidence_documents,
        settings.llm_max_evidence_chars_per_document,
    )
    if _cached_llm_service is None or signature != _cached_llm_signature:
        _cached_llm_service = OpenAICompatibleLLMService(settings)
        _cached_llm_signature = signature
    return _cached_llm_service


async def close_cached_llm_service() -> None:
    global _cached_llm_service, _cached_llm_signature
    if _cached_llm_service is not None:
        await _cached_llm_service.aclose()
    _cached_llm_service = None
    _cached_llm_signature = None


def build_answer_cache_namespace(settings: Settings) -> str:
    return "|".join(
        (
            "answer:v1",
            f"provider={settings.llm_provider}",
            f"model={settings.llm_model or 'stub'}",
            f"prompt={SYSTEM_PROMPT_VERSION}",
            f"temperature={settings.llm_temperature}",
            f"max_tokens={settings.llm_max_tokens}",
            f"max_docs={settings.llm_max_evidence_documents}",
            f"max_doc_chars={settings.llm_max_evidence_chars_per_document}",
            f"guide_mode={settings.guide_loop_mode if settings.guide_loop_enabled else 'off'}",
            f"guide_policy={settings.guide_match_reuse_threshold}:{settings.guide_match_clarify_threshold}",
        )
    )


async def build_pipeline(
    session: AsyncSession,
    settings: Settings,
    *,
    tts_voice_preset: str | None = None,
) -> QAPipeline:
    knowledge_repository = KnowledgeRepository(session)
    cache_repository = QACacheRepository(session)
    visibility_service = VisibilityService(session)
    chat_log_repository = ChatLogRepository(session)
    route_repository = RouteRepository(session)

    query_rewriter = QueryRewriter()
    faq_matcher = await get_runtime_faq_matcher(session)
    fallback_rag = RepositoryBackedRAGService(
        knowledge_repository=knowledge_repository,
        query_rewriter=query_rewriter,
        reranker=Reranker(),
    )

    embedder: SentenceTransformerEmbedder | None = None
    try:
        embedder = await asyncio.to_thread(
            get_cached_embedder,
            settings.embedding_model_name,
            str(settings.model_cache_root),
        )
        faq_matcher = await get_runtime_faq_matcher(
            session,
            embedder=embedder,
            semantic_threshold=settings.faq_semantic_threshold,
        )
    except Exception:
        logger.exception(
            "FAQ semantic index initialization failed; exact and fuzzy FAQ matching remain available."
        )

    try:
        if embedder is None:
            raise RuntimeError("Local embedding model is unavailable.")
        rag_service = VectorBackedRAGService(
            vector_store=get_cached_vector_store(
                str(settings.chroma_persist_root),
                settings.rag_collection_name,
            ),
            embedder=embedder,
            query_rewriter=query_rewriter,
            reranker=await asyncio.to_thread(
                get_cached_reranker,
                settings.reranker_model_name,
                str(settings.model_cache_root),
                settings.reranker_batch_size,
                settings.reranker_max_length,
            ),
            fallback=fallback_rag,
            candidate_k=settings.rag_candidate_k,
            visibility=visibility_service,
        )
    except Exception:
        logger.exception("Vector RAG initialization failed; using repository-backed fallback.")
        fallback_rag.fallback_mode = True
        fallback_rag.fallback_reason = "vector_initialization_error"
        rag_service = fallback_rag

    evolution_policy = await EvolutionPolicyService(session).get_runtime_policy()
    for service in {id(rag_service): rag_service, id(fallback_rag): fallback_rag}.values():
        if hasattr(service, "candidate_k"):
            service.candidate_k = evolution_policy.candidate_k()
        if hasattr(service, "reranker_mode"):
            service.reranker_mode = evolution_policy.reranker_mode()

    tts_service = StubTTSService()
    streaming_tts = None
    if settings.tts_ready:
        try:
            tts_service = build_tts_service(settings, preset=tts_voice_preset)
            # 同时创建流式 TTS 服务（工厂按 provider 分发；不支持流式时返回 None）
            streaming_tts = build_streaming_tts_service(settings, preset=tts_voice_preset)
        except Exception:
            logger.exception("TTS initialization failed; using stub.")

    return QAPipeline(
        query_rewriter=query_rewriter,
        faq_matcher=faq_matcher,
        qa_cache=QACache(cache_repository, ttl_seconds=settings.cache_ttl_seconds),
        rag_service=rag_service,
        llm_service=get_cached_llm_service(settings),
        tts_service=tts_service,
        avatar_service=StubAvatarService(),
        streaming_tts_service=streaming_tts,
        chat_log_repository=chat_log_repository,
        visitor_repository=VisitorRepository(session),
        visitor_memory_repository=VisitorMemoryRepository(session),
        guided_selector=GuidedSelectionResolver(
            knowledge_repository,
            QuickTopicRepository(session),
            route_repository,
        ),
        followup_suggestions=FollowUpSuggestionService(),
        blind_spot_tracker=BlindSpotTracker(KnowledgeBlindSpotRepository(session)),
        answer_cache_namespace=build_answer_cache_namespace(settings),
        intent_router=IntentRouter(),
        knowledge_repository=knowledge_repository,
        route_repository=route_repository,
        visibility_service=visibility_service,
        guide_loop=(
            GuideLoop(
                GuideMatch(
                    reuse_threshold=settings.guide_match_reuse_threshold,
                    clarify_threshold=settings.guide_match_clarify_threshold,
                )
            )
            if settings.guide_loop_enabled and settings.guide_loop_mode != "off"
            else None
        ),
        guide_loop_mode=settings.guide_loop_mode,
        guide_loop_enabled=settings.guide_loop_enabled and settings.guide_loop_mode != "off",
        evolution_policy=evolution_policy,
        evolution_recorder=EvolutionSampleRecorder(session),
        llm_prompt_cost_micros_per_million=settings.llm_prompt_cost_micros_per_million,
        llm_completion_cost_micros_per_million=settings.llm_completion_cost_micros_per_million,
    )


@router.post("/stream")
async def stream_chat(
    payload: ChatRequest,
    settings: Settings = Depends(get_app_settings),
) -> StreamingResponse:
    async def event_generator():
        started_at = perf_counter()
        pipeline = None
        # Send a first event before local model initialization. This keeps the
        # UI responsive during a cold start and proves that the SSE link works.
        yield StreamEvent(type="status", data={"text": "正在准备导览知识..."}).to_sse()
        # FastAPI closes yield-dependencies before the response body is consumed,
        # so the streaming response owns its session for the whole SSE lifecycle.
        # The async context manager rolls back and checks the connection back in
        # on normal completion, errors, and client disconnects/cancellation.
        async with AsyncSessionLocal() as session:
            try:
                pipeline = await build_pipeline(
                    session,
                    settings,
                    tts_voice_preset=payload.tts_voice,
                )
                async for event in pipeline.stream_chat(payload):
                    yield event.to_sse()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Chat stream failed before completion")
                try:
                    await EvolutionSampleRecorder(session).record_failure(
                        session_id=payload.session_id,
                        raw_query=payload.query,
                        latency_ms=int((perf_counter() - started_at) * 1000),
                        retrieval_runtime=(
                            {
                                **pipeline._retrieval_runtime(),
                                "path": "pipeline_error",
                            }
                            if pipeline is not None
                            else None
                        ),
                        knowledge_epoch=(pipeline.evolution_policy.knowledge_epoch if pipeline is not None else None),
                    )
                except Exception:
                    logger.exception("Dynamic evolution failure sample recording failed.")
                yield StreamEvent(
                    type="error",
                    data={"message": "导览服务处理回答时发生错误，请稍后重试。"},
                ).to_sse()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

@router.get("/welcome-audio")
async def get_welcome_audio(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Return pre-generated welcome TTS audio for the active avatar config."""
    result = await session.execute(
        select(AvatarConfig).where(AvatarConfig.is_active.is_(True))
    )
    config = result.scalar_one_or_none()
    if config is None:
        return {"base64_audio": "", "duration_ms": 0, "provider": "no_active_config"}

    model_key = _derive_model_key(config.model_path)
    voice_type = config.voice_type

    # Check cache
    cached = get_cached(model_key, voice_type)
    if cached and cached.base64_audio:
        return {
            "base64_audio": cached.base64_audio,
            "duration_ms": cached.duration_ms,
            "provider": cached.provider,
        }

    # Generate on-the-fly if TTS is available
    if settings.tts_ready:
        audio = await generate_and_cache(model_key=model_key, voice_type=voice_type)
        return {
            "base64_audio": audio.base64_audio,
            "duration_ms": audio.duration_ms,
            "provider": audio.provider,
        }

    return {"base64_audio": "", "duration_ms": 0, "provider": "tts_not_configured"}


@router.delete("/visitor-memory/{visitor_id}")
async def clear_visitor_memory(
    visitor_id: str,
    session: AsyncSession = Depends(get_db_session),
):
    """清除该游客的跨会话记忆（隐私要求：记忆可查看、可清除）。

    记忆只存行为偏好、不存身份信息；visitor_id 按匿名随机串处理，
    超长或空值直接视为无可删除记录，不暴露任何枚举能力。
    """
    if not visitor_id or len(visitor_id) > 64:
        return {"deleted": 0}
    deleted = await VisitorMemoryRepository(session).delete(visitor_id)
    return {"deleted": deleted}
