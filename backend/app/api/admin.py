from __future__ import annotations

import asyncio
import logging
from typing import Literal

from fastapi import APIRouter, Body, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import require_admin_token
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.core.exceptions import AppError
from app.models.avatar_config import AvatarConfig
from app.models.chat_log import ChatLog
from app.models.visitor import VisitorProfile
from app.repositories.behavior_summary import BehaviorSummaryRepository
from app.repositories.faq import FAQRepository
from app.repositories.knowledge_chunk import KnowledgeChunkRepository
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.repositories.qa_cache import QACacheRepository
from app.repositories.route import RouteRepository
from app.schemas.admin import (
    AdminOverview,
    AnalyticsItem,
    AvatarConfigActivateResponse,
    AvatarConfigResponse,
    AvatarVoicePreviewRequest,
    AvatarVoicePreviewResponse,
    DataSyncReport,
    DataSyncResponse,
    KnowledgeIndexStatus,
    DisplayAssetsResponse,
    DisplayAssetUploadResponse,
    RAGIndexBuildResponse,
    RAGIndexReport,
    TouristDisplaySettingsUpdateResponse,
    WelcomeTextUpdateRequest,
    WelcomeTextUpdateResponse,
)
from app.schemas.blind_spot import (
    BlindSpotRead,
    BlindSpotResolutionResponse,
    BlindSpotVerificationResponse,
    ConfirmBlindSpotVerification,
    ResolveBlindSpotWithFAQRequest,
)
from app.services.data_import.importer import ProcessedDataImporter
from app.services.operations import as_utc, operations_session_scope
from app.services.qa.runtime import get_runtime_faq_stats, reload_runtime_faq_matcher
from app.services.qa.blind_spot_resolution import BlindSpotResolutionService
from app.services.qa.blind_spot_verification import BlindSpotVerificationService
from app.services.rag.index_publication import rebuild_managed_index
from app.services.rag.vector_store import ChromaVectorStore
from app.services.display_assets import DisplayAssetService
from app.schemas.display_assets import TouristDisplaySettings
from app.schemas.runtime_limits import AdminRuntimeLimits, DisplayAssetLimits, KnowledgeImportLimits
from app.services.tts.factory import build_tts_service, resolve_voice_for_provider
from app.services.tts.welcome_cache import _derive_model_key, generate_and_cache


router = APIRouter(dependencies=[Depends(require_admin_token)])


async def _reload_faq_after_commit(session: AsyncSession) -> float:
    try:
        return await reload_runtime_faq_matcher(session)
    except Exception as error:
        logging.getLogger(__name__).exception("FAQ reload failed after data commit")
        raise HTTPException(status_code=503, detail={
            "code": "faq_saved_reload_failed",
            "message": "资料已保存，但 FAQ 刷新失败；请先核对已保存内容并联系管理员恢复索引，不要重复提交。",
        }) from error

VALID_VOICE_TYPES = {"gentle-female", "calm-female", "deep-male", "lively-female"}


@router.get("/runtime-limits", response_model=AdminRuntimeLimits)
async def admin_runtime_limits(settings: Settings = Depends(get_app_settings)) -> AdminRuntimeLimits:
    return AdminRuntimeLimits(
        knowledge_import=KnowledgeImportLimits(
            max_files=settings.knowledge_import_max_files,
            max_file_bytes=settings.knowledge_import_max_file_bytes,
        ),
        display_assets=DisplayAssetLimits(max_image_bytes=settings.ui_asset_max_image_bytes),
    )

LEGACY_AVATAR_VOICE_MAP = {
    "female_warm": "gentle-female",
    "female_calm": "calm-female",
    "male_calm": "deep-male",
    "male_enthusiastic": "deep-male",
}


def _normalize_avatar_voice_type(value: str) -> str:
    return LEGACY_AVATAR_VOICE_MAP.get(value, value)


def _to_blind_spot_read(entry) -> BlindSpotRead:
    return BlindSpotRead(
        id=entry.id,
        normalized_query=entry.normalized_query,
        raw_query_samples=KnowledgeBlindSpotRepository.load_samples(entry.raw_query_samples_json),
        hit_count=entry.hit_count,
        status=entry.status,
        category=entry.category,
        resolution_type=entry.resolution_type,
        resolved_faq_id=entry.resolved_faq_id,
        resolved_knowledge_id=entry.resolved_knowledge_id,
        first_seen_at=as_utc(entry.first_seen_at),
        last_seen_at=as_utc(entry.last_seen_at),
        resolved_at=as_utc(entry.resolved_at) if entry.resolved_at is not None else None,
        verification_version=entry.verification_version,
        verification_after=as_utc(entry.verification_after) if entry.verification_after is not None else None,
        verification_log_id=entry.verification_log_id,
        verification_result=entry.verification_result,
    )


@router.get("/overview", response_model=AdminOverview)
async def admin_overview(
    session: AsyncSession = Depends(get_db_session), settings: Settings = Depends(get_app_settings),
) -> AdminOverview:
    logs, avg_latency = (await session.execute(
        select(func.count(ChatLog.id), func.avg(ChatLog.latency_ms).filter(ChatLog.latency_ms > 0))
        .where(operations_session_scope(ChatLog.session_id, settings.admin_demo_mode))
    )).one()
    visitors = await session.scalar(select(func.count(VisitorProfile.id)).where(
        operations_session_scope(VisitorProfile.session_id, settings.admin_demo_mode)
    ))

    return AdminOverview(
        knowledge_count=await KnowledgeRepository(session).count(),
        chunk_count=await KnowledgeChunkRepository(session).count(),
        chat_log_count=logs,
        visitor_count=visitors,
        cache_count=await QACacheRepository(session).count(),
        faq_count=await FAQRepository(session).count(),
        route_count=await RouteRepository(session).count(),
        behavior_summary_count=await BehaviorSummaryRepository(session).count(),
        avg_latency_ms=round(float(avg_latency or 0), 1),
    )


@router.get("/analytics", response_model=list[AnalyticsItem])
async def admin_analytics(
    session: AsyncSession = Depends(get_db_session), settings: Settings = Depends(get_app_settings),
) -> list[AnalyticsItem]:
    behavior_summary = await BehaviorSummaryRepository(session).get_latest()
    log_count = await session.scalar(select(func.count(ChatLog.id)).where(
        operations_session_scope(ChatLog.session_id, settings.admin_demo_mode)
    ))
    visitor_count = await session.scalar(select(func.count(VisitorProfile.id)).where(
        operations_session_scope(VisitorProfile.session_id, settings.admin_demo_mode)
    ))
    return [
        AnalyticsItem(label="知识条目数", value=await KnowledgeRepository(session).count()),
        AnalyticsItem(label="知识切块数", value=await KnowledgeChunkRepository(session).count()),
        AnalyticsItem(label="FAQ条目数", value=await FAQRepository(session).count()),
        AnalyticsItem(label="路线模板数", value=await RouteRepository(session).count()),
        AnalyticsItem(label="问答日志数", value=log_count),
        AnalyticsItem(label="游客画像数", value=visitor_count),
        AnalyticsItem(label="行为样本行数", value=behavior_summary.row_count if behavior_summary else 0),
    ]


@router.get("/blind-spots", response_model=list[BlindSpotRead])
async def list_blind_spots(
    status: Literal["open", "resolved"] | None = "open",
    limit: int = Query(default=50, ge=1, le=200),
    spot_id: int | None = Query(default=None, ge=1),
    normalized_query: str | None = Query(default=None, min_length=1, max_length=500),
    session: AsyncSession = Depends(get_db_session),
) -> list[BlindSpotRead]:
    repository = KnowledgeBlindSpotRepository(session)
    if spot_id is not None:
        entry = await repository.get(spot_id)
        return [_to_blind_spot_read(entry)] if entry is not None else []
    entries = await repository.list(status=None if normalized_query else status, limit=limit,
                                    normalized_query=normalized_query)
    return [_to_blind_spot_read(entry) for entry in entries]


@router.post("/blind-spots/{blind_spot_id}/resolve-with-faq", response_model=BlindSpotResolutionResponse)
async def resolve_blind_spot_with_faq(
    blind_spot_id: int,
    payload: ResolveBlindSpotWithFAQRequest,
    session: AsyncSession = Depends(get_db_session),
) -> BlindSpotResolutionResponse:
    blind_spot = await BlindSpotResolutionService(
        KnowledgeBlindSpotRepository(session),
        FAQRepository(session),
    ).resolve_with_faq(blind_spot_id, payload)
    faq_reload_ms = await _reload_faq_after_commit(session)
    faq_stats = get_runtime_faq_stats()
    return BlindSpotResolutionResponse(
        message="FAQ published; visitor verification is required.",
        blind_spot=_to_blind_spot_read(blind_spot),
        faq_id=payload.faq_id,
        faq_reload_ms=faq_reload_ms,
        faq_index_count=int(faq_stats["entry_count"]),
        semantic_alias_count=int(faq_stats["semantic_alias_count"]),
    )


@router.post("/blind-spots/{blind_spot_id}/verify", response_model=BlindSpotVerificationResponse)
async def verify_blind_spot(
    blind_spot_id: int,
    payload: ConfirmBlindSpotVerification | None = None,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> BlindSpotVerificationResponse:
    spot, log, result, cited_sources = await BlindSpotVerificationService(session).recheck(
        blind_spot_id, demo=settings.admin_demo_mode, confirmation=payload,
    )
    return BlindSpotVerificationResponse(
        blind_spot=_to_blind_spot_read(spot), answer=log.answer if log else None,
        hit_level=log.hit_level if log else None,
        log_id=log.id if log else None, result=result, cited_sources=cited_sources,
    )


@router.post("/sync-processed-data", response_model=DataSyncResponse)
async def sync_processed_data(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> DataSyncResponse:
    if settings.admin_demo_mode:
        raise HTTPException(status_code=409, detail="独立演示环境不导入正式景区数据。")
    report = await ProcessedDataImporter(session, settings).sync()
    faq_reload_ms = await _reload_faq_after_commit(session)
    faq_stats = get_runtime_faq_stats()

    return DataSyncResponse(
        message="Processed data synced successfully.",
        report=DataSyncReport(
            knowledge_imported=report.knowledge_imported,
            chunk_imported=report.chunk_imported,
            faq_imported=report.faq_imported,
            route_imported=report.route_imported,
            behavior_imported=report.behavior_imported,
            duration_ms=report.duration_ms,
            faq_reload_ms=faq_reload_ms,
            faq_index_count=int(faq_stats["entry_count"]),
        ),
    )


@router.post("/refresh-faq")
async def refresh_faq(session: AsyncSession = Depends(get_db_session)) -> dict:
    from app.services.qa.runtime import faq_semantic_index_failed
    try:
        elapsed = await reload_runtime_faq_matcher(session)
    except Exception as error:
        logging.getLogger(__name__).exception("FAQ refresh failed")
        raise HTTPException(status_code=503, detail="FAQ 刷新失败，请检查数据库与模型后重试。") from error
    return {"faq_reload_ms": elapsed, "scope": "current_process",
            "semantic_failure": faq_semantic_index_failed()}


@router.post("/build-rag-index", response_model=RAGIndexBuildResponse)
async def build_rag_index(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> RAGIndexBuildResponse:
    try:
        report = await rebuild_managed_index(session, settings)
    except AppError as error:
        if error.error_code == "rag_generation_conflict":
            raise HTTPException(status_code=409, detail=error.message) from error
        raise

    return RAGIndexBuildResponse(
        message="RAG index built successfully.",
        report=RAGIndexReport(
            total_chunks=report.total_chunks,
            indexed_chunks=report.indexed_chunks,
            collection_name=report.collection_name,
            embedding_model_name=report.embedding_model_name,
            duration_ms=report.duration_ms,
        ),
    )


@router.get("/knowledge-index-status", response_model=KnowledgeIndexStatus)
async def knowledge_index_status(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> KnowledgeIndexStatus:
    state = await KnowledgeGenerationRepository(session).get()
    current = False
    if state.generation == state.indexed_generation:
        try:
            store = ChromaVectorStore(settings.chroma_persist_root, settings.rag_collection_name)
            current = store.is_current(state.generation)
        except Exception:
            logging.getLogger(__name__).warning("Cannot verify RAG publication", exc_info=True)
    return KnowledgeIndexStatus(
        knowledge_generation=state.generation,
        indexed_generation=state.indexed_generation,
        current=current,
    )


def _to_avatar_config_response(config: AvatarConfig) -> AvatarConfigResponse:
    return AvatarConfigResponse(
        id=config.id,
        name=config.name,
        model_path=config.model_path,
        preview_url=config.preview_url,
        voice_type=_normalize_avatar_voice_type(config.voice_type),
        is_active=config.is_active,
    )


def _get_display_asset_service(settings: Settings) -> DisplayAssetService:
    return DisplayAssetService(settings)


def _to_display_assets_response(service: DisplayAssetService) -> DisplayAssetsResponse:
    assets = service.get_assets()
    return DisplayAssetsResponse(
        tourist_background=assets["tourist_background"],
        welcome_text=assets["welcome_text"],
        tourist_settings=assets["tourist_settings"],
    )


@router.get("/avatar-configs", response_model=list[AvatarConfigResponse])
async def list_avatar_configs(session: AsyncSession = Depends(get_db_session)) -> list[AvatarConfigResponse]:
    result = await session.execute(select(AvatarConfig).order_by(AvatarConfig.id))
    configs = result.scalars().all()
    return [_to_avatar_config_response(c) for c in configs]


@router.get("/avatar-configs/active", response_model=AvatarConfigResponse)
async def get_active_avatar_config(session: AsyncSession = Depends(get_db_session)) -> AvatarConfigResponse:
    result = await session.execute(select(AvatarConfig).where(AvatarConfig.is_active.is_(True)))
    config = result.scalar_one_or_none()
    if config is None:
        result = await session.execute(select(AvatarConfig).order_by(AvatarConfig.id))
        config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No avatar config found.")
    return _to_avatar_config_response(config)


@router.get("/display-assets", response_model=DisplayAssetsResponse)
async def get_display_assets(
    settings: Settings = Depends(get_app_settings),
) -> DisplayAssetsResponse:
    return _to_display_assets_response(_get_display_asset_service(settings))


@router.post("/display-assets/tourist-background", response_model=DisplayAssetUploadResponse)
async def upload_tourist_background(
    image: UploadFile = File(...),
    settings: Settings = Depends(get_app_settings),
) -> DisplayAssetUploadResponse:
    service = _get_display_asset_service(settings)
    asset = await service.save_tourist_background(image)
    return DisplayAssetUploadResponse(message="Tourist background updated.", asset=asset)


@router.delete("/display-assets/tourist-background", response_model=DisplayAssetUploadResponse)
async def clear_tourist_background(
    settings: Settings = Depends(get_app_settings),
) -> DisplayAssetUploadResponse:
    service = _get_display_asset_service(settings)
    asset = service.clear_tourist_background()
    return DisplayAssetUploadResponse(message="Tourist background cleared.", asset=asset)


@router.put("/display-assets/welcome-text", response_model=WelcomeTextUpdateResponse)
async def update_welcome_text(
    payload: WelcomeTextUpdateRequest,
    settings: Settings = Depends(get_app_settings),
) -> WelcomeTextUpdateResponse:
    service = _get_display_asset_service(settings)
    text = service.update_welcome_text(payload.text)
    return WelcomeTextUpdateResponse(message="Welcome text updated.", welcome_text=text)


@router.put("/display-assets/tourist-settings", response_model=TouristDisplaySettingsUpdateResponse)
async def update_tourist_display_settings(
    payload: TouristDisplaySettings,
    settings: Settings = Depends(get_app_settings),
) -> TouristDisplaySettingsUpdateResponse:
    saved = _get_display_asset_service(settings).update_tourist_settings(payload)
    return TouristDisplaySettingsUpdateResponse(
        message="Tourist display settings updated.",
        tourist_settings=TouristDisplaySettings.model_validate(saved),
    )


@router.put("/avatar-configs/{config_id}", response_model=AvatarConfigResponse)
async def update_avatar_config(
    config_id: int,
    voice_type: str = Body(..., embed=True),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> AvatarConfigResponse:
    if voice_type not in VALID_VOICE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"不支持的音色类型: {voice_type}。仅允许: {', '.join(sorted(VALID_VOICE_TYPES))}",
        )
    result = await session.execute(select(AvatarConfig).where(AvatarConfig.id == config_id))
    config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar config not found.")
    config.voice_type = voice_type
    await session.commit()
    await session.refresh(config)

    # 如果修改的是当前激活的角色，后台预生成欢迎语音频
    if config.is_active and settings.tts_ready and not settings.provider_budget_enabled:
        _schedule_welcome_audio_regeneration(config)

    return _to_avatar_config_response(config)


@router.post("/avatar-voice-preview", response_model=AvatarVoicePreviewResponse)
async def preview_avatar_voice(
    payload: AvatarVoicePreviewRequest,
    settings: Settings = Depends(get_app_settings),
) -> AvatarVoicePreviewResponse:
    if settings.provider_budget_enabled:
        raise HTTPException(status_code=503, detail="预算验收模式下暂不支持音色试听。")
    if payload.voice_type not in VALID_VOICE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"不支持的音色类型: {payload.voice_type}",
        )
    if not settings.tts_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TTS 尚未配置，当前无法进行真实音色试听。",
        )

    text = payload.text.strip()[:100]
    if not text:
        raise HTTPException(status_code=422, detail="试听文本不能为空。")
    provider_voice = resolve_voice_for_provider(settings, payload.voice_type)
    try:
        service = build_tts_service(settings, preset=payload.voice_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    audio = await service.synthesize(text)
    if not audio.base64_audio:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"音色 {provider_voice} 合成失败，请检查 TTS 音色权限或服务状态。",
        )
    return AvatarVoicePreviewResponse(
        voice_type=payload.voice_type,
        provider_voice=provider_voice,
        provider=audio.provider,
        base64_audio=audio.base64_audio,
        duration_ms=audio.duration_ms,
    )


@router.put("/avatar-configs/{config_id}/activate", response_model=AvatarConfigActivateResponse)
async def activate_avatar_config(
    config_id: int,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> AvatarConfigActivateResponse:
    result = await session.execute(select(AvatarConfig).where(AvatarConfig.id == config_id))
    config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Avatar config not found.")

    await session.execute(update(AvatarConfig).where(AvatarConfig.is_active.is_(True)).values(is_active=False))
    config.is_active = True
    await session.commit()
    await session.refresh(config)

    # 后台预生成欢迎语音频
    if settings.tts_ready and not settings.provider_budget_enabled:
        _schedule_welcome_audio_regeneration(config)

    return AvatarConfigActivateResponse(
        message=f"Avatar config '{config.name}' activated.",
        config=_to_avatar_config_response(config),
    )


def _schedule_welcome_audio_regeneration(config) -> None:
    """Fire-and-forget background task to pre-generate welcome TTS audio."""
    model_key = _derive_model_key(config.model_path)
    asyncio.create_task(
        generate_and_cache(model_key=model_key, voice_type=config.voice_type)
    )


@router.post("/avatar-configs/welcome-audio/regenerate")
async def regenerate_welcome_audio(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
):
    """Pre-generate welcome TTS audio for the currently active avatar config."""
    if settings.provider_budget_enabled:
        raise HTTPException(status_code=503, detail="预算验收模式下暂不支持生成欢迎语音。")
    result = await session.execute(
        select(AvatarConfig).where(AvatarConfig.is_active.is_(True))
    )
    config = result.scalar_one_or_none()
    if config is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active avatar config found.")

    if not settings.tts_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="TTS 尚未配置，无法预生成欢迎语音频。",
        )

    model_key = _derive_model_key(config.model_path)
    audio = await generate_and_cache(model_key=model_key, voice_type=config.voice_type)

    if not audio.base64_audio:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="欢迎语音频合成失败，请检查 TTS 服务状态。",
        )

    return {
        "message": "Welcome audio regenerated successfully.",
        "duration_ms": audio.duration_ms,
        "provider": audio.provider,
    }
