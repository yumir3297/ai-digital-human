from __future__ import annotations

import asyncio

import logging
from hashlib import sha256
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.responses import ClientDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.api.capacity import acquire_capacity
from app.core.deps import (
    SessionFactory,
    get_app_settings,
    get_db_session,
    get_stream_db_session_factory,
)
from app.models.avatar_config import AvatarConfig
from app.repositories.chat_log import ChatLogRepository
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.repositories.qa_cache import QACacheRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.repositories.visitor import VisitorRepository
from app.repositories.visitor_memory import VisitorMemoryRepository
from app.schemas.chat import ChatReplayRequest, ChatReplayResponse, ChatRequest
from app.services.operations import synthetic_session
from app.services.llm.prompt_builder import SYSTEM_PROMPT_VERSION
from app.services.avatar.stub import StubAvatarService
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.cache import QACache
from app.services.knowledge.visibility import VisibilityService
from app.services.qa.blind_spot_tracker import BlindSpotTracker
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.services.qa.intent_router import IntentRouter
from app.services.qa.pipeline import QAPipeline
from app.services.itinerary.catalog import K01PublishedAttractionSource, PublishedAttractionCatalog
from app.services.qa.stream_events import (
    StreamEvent,
    SSECleanupContext,
    SSEClosing,
    cancel_and_wait_tasks,
    run_protected_cleanup,
    sse_producer_cleanup,
    with_sse_heartbeat,
)
from app.services.qa.runtime import get_runtime_faq_matcher
from app.services.rag.bm25_reranker import BM25Reranker
from app.services.rag.cross_encoder_reranker import CrossEncoderReranker
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.chroma_retriever import VectorBackedRAGService
from app.services.rag.embedder import BaseEmbedder, get_cached_embedder
from app.services.rag.reranker import Reranker
from app.services.rag.resilient_reranker import ResilientReranker
from app.services.rag.retriever import RepositoryBackedRAGService
from app.services.rag.vector_store import ChromaVectorStore
from app.services.tts.factory import build_streaming_tts_service, build_tts_service
from app.services.tts.replay_cache import ReplayAudioCache
from app.services.tts.speech_profile import build_speech_cache_key, build_speech_profile
from app.services.tts.stub import StubTTSService
from app.services.tts.welcome_cache import (
    _derive_model_key,
    generate_and_cache,
    get_cached,
    get_welcome_text,
)
from app.services.provider_budget import provider_budget_scope
from app.services.evolution.policy import EvolutionPolicyService, EvolutionRuntimePolicy
from app.services.evolution.recorder import EvolutionSampleRecorder


router = APIRouter()
logger = logging.getLogger(__name__)
_cached_llm_service: OpenAICompatibleLLMService | None = None
_cached_llm_signature: tuple | None = None
_replay_audio_cache = ReplayAudioCache()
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
            "answer:v2" if settings.llm_provider.strip().lower() == "deepseek" else "answer:v1",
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
    generation_state = (
        await KnowledgeGenerationRepository(session).get()
        if hasattr(session, "get")
        else type("GenerationState", (), {"generation": 1, "indexed_generation": 0})()
    )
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

    embedder: BaseEmbedder | None = None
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
        faq_matcher = await get_runtime_faq_matcher(session)

    try:
        if embedder is None:
            raise RuntimeError("Local embedding model is unavailable.")
        if generation_state.generation != generation_state.indexed_generation:
            logger.info(
                "Vector index generation %s is behind knowledge generation %s; using live database retrieval.",
                generation_state.indexed_generation,
                generation_state.generation,
            )
            raise RuntimeError("vector index generation is stale")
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
        rag_service = fallback_rag

    # A few embedders/tests construct the pipeline with a lightweight session
    # double.  DynEvo is optional at this boundary; do not turn an otherwise
    # usable repository-backed chat pipeline into an AttributeError when the
    # double does not expose SQLAlchemy's scalar/get methods.
    if callable(getattr(session, "scalar", None)) and callable(getattr(session, "get", None)):
        evolution_policy = await EvolutionPolicyService(session).get_runtime_policy()
    else:
        evolution_policy = EvolutionRuntimePolicy()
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

    guidematch_gate = None
    if settings.guidematch_enabled and settings.app_env.strip().lower() in {"development", "test"}:
        from app.services.qa.guidematch_gate import load_gate
        guidematch_gate = await asyncio.to_thread(load_gate, settings.guidematch_model_dir, settings.guidematch_device, settings.guidematch_reuse_threshold, settings.guidematch_min_confidence)

    return QAPipeline(
        query_rewriter=query_rewriter,
        faq_matcher=faq_matcher,
        qa_cache=QACache(cache_repository, ttl_seconds=settings.cache_ttl_seconds),
        rag_service=rag_service,
        llm_service=get_cached_llm_service(settings),
        tts_service=tts_service,
        speech_profile=build_speech_profile(settings, tts_voice_preset),
        avatar_service=StubAvatarService(),
        streaming_tts_service=streaming_tts,
        chat_log_repository=chat_log_repository,
        visitor_repository=VisitorRepository(session),
        visitor_memory_repository=VisitorMemoryRepository(session),
        guided_selector=GuidedSelectionResolver(
            knowledge_repository,
            QuickTopicRepository(session),
            route_repository,
            reviewed_locker_entry_ids=settings.reviewed_locker_location_entry_ids,
            reviewed_activity_entry_ids=tuple(
                entry_id for entry_ids in settings.reviewed_activity_fact_entry_ids.values() for entry_id in entry_ids
            ),
        ),
        followup_suggestions=FollowUpSuggestionService(),
        blind_spot_tracker=BlindSpotTracker(KnowledgeBlindSpotRepository(session)),
        answer_cache_namespace=(
            f"{build_answer_cache_namespace(settings)}|knowledge_generation={generation_state.generation}"
        ),
        llm_provider_name=settings.llm_provider,
        intent_router=IntentRouter(),
        knowledge_repository=knowledge_repository,
        route_repository=route_repository,
        visibility_service=visibility_service,
        vision_catalog=PublishedAttractionCatalog(K01PublishedAttractionSource(session, site_id=settings.site_id)),
        vision_site_id=settings.site_id,
        guide_loop_session=session if (settings.guide_loop_pilot_enabled or settings.guide_loop_visitor_enabled) and settings.app_env.strip().lower() in {"development", "test"} else None,
        guide_loop_visitor_enabled=settings.guide_loop_visitor_enabled and settings.app_env.strip().lower() in {"development", "test"},
        guidematch_gate=guidematch_gate,
        reviewed_locker_location_entry_ids=settings.reviewed_locker_location_entry_ids,
        reviewed_activity_fact_entry_ids=settings.reviewed_activity_fact_entry_ids,
        evolution_policy=evolution_policy,
        evolution_recorder=None if settings.admin_demo_mode else EvolutionSampleRecorder(session),
        llm_prompt_cost_micros_per_million=settings.llm_prompt_cost_micros_per_million,
        llm_completion_cost_micros_per_million=settings.llm_completion_cost_micros_per_million,
    )


class _ChatStreamCleanup:
    """Idempotently close an owned session and release capacity."""

    def __init__(
        self,
        session: AsyncSession,
        lease,
        *,
        close_request_session: bool = True,
    ) -> None:
        self._session = session
        self._lease = lease
        self._close_request_session = close_request_session
        self._closed = False
        self._lock = asyncio.Lock()

    async def close_session(self) -> None:
        async with self._lock:
            if self._closed:
                return
            try:
                if self._close_request_session:
                    await run_protected_cleanup(self._session.close())
            finally:
                if self._lease is not None:
                    self._lease.release()
            self._closed = True


class _ChatStreamingResponse(StreamingResponse):
    """Streaming response whose ASGI boundary deterministically owns cleanup.

    Starlette does not automatically close the body iterator when the response
    task is cancelled (ASGI 2.3 disconnect), when sending headers/body fails
    (for example BrokenPipeError on ASGI 2.4), or when the first header send
    fails before the iterator starts. The finally block closes the heartbeat
    producer, the inner generator/session, the request dependency session and
    the capacity lease in a protected task even under cancellation.
    """

    def __init__(self, content, *, cleanup: _ChatStreamCleanup, capacity_request=None, settings=None, **kwargs) -> None:
        super().__init__(content, **kwargs)
        self._stream_cleanup = cleanup
        self._capacity_request = capacity_request
        self._capacity_settings = settings
        self._cleanup_task: asyncio.Task[None] | None = None

    async def _cleanup_once(self) -> None:
        try:
            close = getattr(self.body_iterator, "aclose", None)
            if close is not None:
                try:
                    await close()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.error("Chat SSE body iterator cleanup failed exception_type=%s", type(exc).__name__)
        finally:
            try:
                await self._stream_cleanup.close_session()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("Chat SSE response cleanup failed exception_type=%s", type(exc).__name__)

    async def _ensure_cleanup(self) -> None:
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup_once())
        await run_protected_cleanup(self._cleanup_task)

    async def _stream_with_disconnect(self, receive, send) -> None:
        send_task = asyncio.create_task(self.stream_response(send))
        disconnect_task = asyncio.create_task(self.listen_for_disconnect(receive))
        try:
            done, _ = await asyncio.wait(
                {send_task, disconnect_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if send_task in done:
                if not disconnect_task.done():
                    disconnect_task.cancel()
                # Do not swallow a concurrent receive failure.
                if disconnect_task.done() and not disconnect_task.cancelled():
                    disconnect_task.result()
                await cancel_and_wait_tasks(disconnect_task)
                send_task.result()
            else:
                try:
                    disconnect_task.result()
                finally:
                    send_task.cancel()
                    await cancel_and_wait_tasks(send_task)
        finally:
            await cancel_and_wait_tasks(send_task, disconnect_task)

    async def __call__(self, scope, receive, send) -> None:
        if self._capacity_request is not None:
            try:
                self._stream_cleanup._lease = acquire_capacity(self._capacity_request, self._capacity_settings, "chat")
            except HTTPException as exc:
                await JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)(scope, receive, send)
                return
        spec_version = tuple(
            map(int, scope.get("asgi", {}).get("spec_version", "2.0").split("."))
        )
        try:
            if spec_version >= (2, 4):
                try:
                    await self.stream_response(send)
                except OSError as exc:
                    raise ClientDisconnect() from exc
            else:
                await self._stream_with_disconnect(receive, send)
        finally:
            await self._ensure_cleanup()
        if self.background is not None:
            await self.background()


@router.post("/stream")
async def stream_chat(
    payload: ChatRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
    session_factory: SessionFactory = Depends(get_stream_db_session_factory),
) -> StreamingResponse:
    if payload.guide_loop is not None:
        raise HTTPException(status_code=403, detail="GuideLoop replay requires administrator access")
    if synthetic_session(payload.session_id):
        raise HTTPException(status_code=422, detail="无效的游客会话编号，请重新打开游客端。")
    # Through FastAPI's router the yield dependency get_db_session is already
    # finalized by the framework before the SSE body is consumed; do not close
    # that request session a second time. Direct unit calls have no route in
    # the Request scope and retain explicit single cleanup.
    return await _stream_chat(
        payload,
        request,
        session,
        settings,
        session_factory=session_factory,
        close_request_session=request.scope.get("route") is None,
    )


async def _stream_chat(
    payload: ChatRequest,
    request: Request,
    session: AsyncSession,
    settings: Settings,
    session_factory: SessionFactory,
    *,
    close_request_session: bool = True,
) -> StreamingResponse:
    # Direct unit callers consume body_iterator without invoking ASGI. Real
    # requests acquire only after all FastAPI yield dependencies have exited.
    direct_call = request.scope.get("route") is None
    lease = acquire_capacity(request, settings, "chat") if direct_call else None
    cleanup = _ChatStreamCleanup(
        session,
        lease,
        close_request_session=close_request_session,
    )
    logger.info("Chat stream accepted: input_mode=%s text_only=%s", payload.input_mode, payload.text_only)
    async def event_generator():
        # Send a first event before local model initialization. This keeps the
        # UI responsive during a cold start and proves that the SSE link works.
        try:
            yield StreamEvent(type="status", data={"text": "正在准备导览知识..."}).to_sse()
            # FastAPI closes yield-dependencies before the response body is
            # consumed. The streaming response owns its session for the whole
            # SSE lifecycle; the context manager rolls back and checks the
            # connection back in on completion, errors, and disconnects.
            try:
                async with SSECleanupContext(session_factory()) as stream_session:
                    pipeline = await build_pipeline(
                        stream_session,
                        settings,
                        tts_voice_preset=payload.tts_voice,
                    )
                    with provider_budget_scope(getattr(request.app.state, "provider_budget", None)):
                        async with SSEClosing(pipeline.stream_chat(payload)) as events:
                            async for event in events:
                                yield event.to_sse()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.error("Chat stream failed before completion stage=event_generation exception_type=%s", type(exc).__name__)
                yield StreamEvent(
                    type="error",
                    data={"message": "导览服务处理回答时发生错误，请稍后重试。"},
                ).to_sse()
        finally:
            with sse_producer_cleanup():
                await cleanup.close_session()

    return _ChatStreamingResponse(
        with_sse_heartbeat(event_generator()),
        cleanup=cleanup,
        capacity_request=None if direct_call else request,
        settings=settings,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/replay", response_model=ChatReplayResponse)
async def replay_chat_answer(
    payload: ChatReplayRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> ChatReplayResponse:
    """Re-synthesize a saved answer for its owning anonymous chat session."""
    if synthetic_session(payload.session_id):
        raise HTTPException(status_code=404, detail="未找到这条会话讲解记录。")
    lease = acquire_capacity(request, settings, "chat")
    try:
        log = await ChatLogRepository(session).get_for_session(
            payload.chat_log_id,
            payload.session_id,
        )
        if log is None:
            raise HTTPException(status_code=404, detail="未找到这条会话讲解记录。")
        if not settings.tts_ready:
            return ChatReplayResponse(
                base64_audio="",
                duration_ms=0,
                provider="tts_not_configured",
                available=False,
            )
        speech_metadata = ChatLogRepository.decode_speech_metadata(log)
        preset = speech_metadata.get("voice_preset") or payload.tts_voice
        profile = build_speech_profile(settings, preset)
        stored_voice_id = speech_metadata.get("voice_id")
        same_engine = (
            speech_metadata.get("provider") == profile.get("provider")
            and speech_metadata.get("model") == profile.get("model")
        )
        voice_override = stored_voice_id if same_engine and isinstance(stored_voice_id, str) else None
        if voice_override:
            profile = build_speech_profile(settings, preset, voice_override=voice_override)
        cache_key = build_speech_cache_key(log.answer, profile)
        audio = _replay_audio_cache.get(cache_key)
        if audio is None:
            try:
                with provider_budget_scope(getattr(request.app.state, "provider_budget", None)):
                    audio = await build_tts_service(
                        settings,
                        preset=preset,
                        voice_override=voice_override,
                    ).synthesize(log.answer)
                _replay_audio_cache.put(cache_key, audio)
            except Exception as exc:
                logger.error("Chat answer replay TTS failed stage=replay_synthesis exception_type=%s", type(exc).__name__)
                raise HTTPException(status_code=503, detail="语音合成暂时不可用，请稍后重试。") from None
        return ChatReplayResponse(
            base64_audio=audio.base64_audio,
            duration_ms=max(int(audio.duration_ms), 0),
            provider=audio.provider,
            available=bool(audio.base64_audio),
        )
    finally:
        lease.release()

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
        if settings.provider_budget_enabled:
            return {"base64_audio": "", "duration_ms": 0, "provider": "budget_generation_disabled"}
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
