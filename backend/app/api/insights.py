from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.api.auth import require_admin_token
from app.models.chat_log import ChatLog
from app.models.knowledge_blind_spot import KnowledgeBlindSpot
from app.models.visitor import VisitorProfile
from app.models.visitor_feedback import VisitorFeedback
from app.services.evolution.recorder import EvolutionSampleRecorder
from app.schemas.experience import FeedbackCreate, FeedbackResponse, ExperienceReport
from app.schemas.insights import (
    BlindSpotTopItem,
    EmotionInsights,
    QATrend,
    SpotAttentionItem,
    VisitorGroups,
)
from app.services.experience_report import ExperienceReportService
from app.services.insights.emotion import query_emotion_insights
from app.services.operations import OperationsReport, operations_session_scope, synthetic_session

logger = logging.getLogger(__name__)


router = APIRouter()

HIT_LEVEL_LABELS = {
    "faq_exact": "FAQ 精确匹配",
    "faq_fuzzy": "FAQ 模糊匹配",
    "faq_semantic": "FAQ 语义匹配",
    "cache": "缓存命中",
    "rag": "RAG 检索回答",
    "rag_insufficient": "RAG 证据不足",
    "rag_llm_fallback": "RAG 大模型补全",
    "blind": "知识盲区",
}

FAQ_LEVEL_LABELS = {
    "exact": "精确匹配",
    "fuzzy": "模糊匹配",
    "semantic": "语义匹配",
}



def _load_json_list(payload: str | list[Any] | None) -> list[Any]:
    if isinstance(payload, list):
        return payload
    if not payload:
        return []
    try:
        items = json.loads(payload)
    except (TypeError, json.JSONDecodeError):
        return []
    return items if isinstance(items, list) else []


def _source_titles(payload: str | list[Any] | None) -> list[str]:
    titles: list[str] = []
    for item in _load_json_list(payload):
        if isinstance(item, dict):
            title = item.get("title") or item.get("name") or item.get("source")
            if title:
                titles.append(str(title).strip())
            continue
        text = str(item).strip()
        if text:
            titles.append(text)
    return titles


def _tags(payload: str | list[Any] | None) -> list[str]:
    return [text for text in (str(item).strip() for item in _load_json_list(payload)) if text]


def _hit_level_label(level: str | None) -> str:
    if not level:
        return "未分类"
    if level in HIT_LEVEL_LABELS:
        return HIT_LEVEL_LABELS[level]
    if level.startswith("faq_"):
        base = level.removeprefix("faq_")
        degraded = base.endswith("_llm_fallback")
        if degraded:
            base = base.removesuffix("_llm_fallback")
        styled = base.endswith("_styled")
        if styled:
            base = base.removesuffix("_styled")
        if not styled and not degraded:
            return f"FAQ {base.replace('_', ' ')}"
        label = f"FAQ {FAQ_LEVEL_LABELS.get(base, base.replace('_', ' '))}"
        if styled:
            label = f"{label}（按受众改写）"
        if degraded:
            label = f"{label}·降级"
        return label
    if level.startswith("rag_"):
        return f"RAG {level.removeprefix('rag_').replace('_', ' ')}"
    return level


@router.get("/spot-attention", response_model=list[SpotAttentionItem])
async def get_spot_attention(
    _: None = Depends(require_admin_token), db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> list[SpotAttentionItem]:
    spot_counts: Counter[str] = Counter()
    scope = operations_session_scope(ChatLog.session_id, settings.admin_demo_mode)
    # Avoid a full-payload sort when historical citations contain unique snippets.
    # The request-local cache amortizes decoding when the same payload repeats.
    titles = lru_cache(maxsize=512)(_source_titles)
    rows = await db.stream_scalars(select(ChatLog.sources).where(scope, ChatLog.sources != "[]").order_by(ChatLog.id))
    try:
        async for batch in rows.partitions(512):
            for payload in batch:
                spot_counts.update(titles(payload))
    finally:
        await rows.close()

    total = sum(spot_counts.values()) or 1
    return [
        SpotAttentionItem(name=name, count=count, ratio=round(count / total, 2))
        for name, count in spot_counts.most_common(10)
    ]


@router.get("/visitor-groups", response_model=VisitorGroups)
async def get_visitor_groups(
    _: None = Depends(require_admin_token), db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> VisitorGroups:
    profiles = (await db.execute(
        select(VisitorProfile.audience_type, VisitorProfile.preference_tags)
        .where(operations_session_scope(VisitorProfile.session_id, settings.admin_demo_mode))
    )).all()

    audience_counts: Counter[str] = Counter()
    tag_counts: Counter[str] = Counter()

    for audience_type, preference_tags in profiles:
        if audience_type:
            audience_counts[audience_type] += 1
        for tag in _tags(preference_tags):
            tag_counts[tag] += 1

    total_audience = sum(audience_counts.values()) or 1

    return VisitorGroups(
        audience_distribution=[
            {
                "group_label": label,
                "count": count,
                "ratio": round(count / total_audience, 2),
            }
            for label, count in audience_counts.most_common()
        ],
        top_tags=[
            {"tag": tag, "count": count}
            for tag, count in tag_counts.most_common(10)
        ],
    )


@router.get("/qa-trend", response_model=QATrend)
async def get_qa_trend(
    _: None = Depends(require_admin_token), db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> QATrend:
    return QATrend(**await OperationsReport(db, settings.admin_demo_mode).qa_trend(_hit_level_label))


@router.get("/blind-spot-top", response_model=list[BlindSpotTopItem])
async def get_blind_spot_top(_: None = Depends(require_admin_token), db: AsyncSession = Depends(get_db_session)) -> list[BlindSpotTopItem]:
    spots = (await db.execute(
        select(KnowledgeBlindSpot.normalized_query, KnowledgeBlindSpot.hit_count)
        .where(KnowledgeBlindSpot.status == "open")
        .order_by(KnowledgeBlindSpot.hit_count.desc())
        .limit(10)
    )).all()

    return [
        BlindSpotTopItem(rank=index + 1, query=query, hit_count=hit_count)
        for index, (query, hit_count) in enumerate(spots)
    ]


@router.get("/emotion-summary", response_model=EmotionInsights)
async def get_emotion_summary(
    _: None = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> EmotionInsights:
    return await query_emotion_insights(db, operations_session_scope(ChatLog.session_id, settings.admin_demo_mode))


@router.post("/feedback", response_model=FeedbackResponse)
async def submit_feedback(
    payload: FeedbackCreate,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> FeedbackResponse:
    if db.get_bind().dialect.name == "sqlite":
        await db.execute(text("BEGIN IMMEDIATE"))
    log = await db.get(ChatLog, payload.chat_log_id, with_for_update=True)
    if log is None or log.session_id != payload.session_id or synthetic_session(log.session_id):
        raise HTTPException(status_code=404, detail="未找到可评价的问答记录")
    feedback = (await db.execute(
        select(VisitorFeedback).where(VisitorFeedback.chat_log_id == payload.chat_log_id,
                                      VisitorFeedback.session_id == payload.session_id, VisitorFeedback.is_demo.is_(False))
        .order_by(VisitorFeedback.created_at.desc(), VisitorFeedback.id.desc()).limit(1)
    )).scalar_one_or_none()
    updated = feedback is not None
    if feedback is None:
        feedback = VisitorFeedback(**payload.model_dump(), is_demo=False, created_at=datetime.now(UTC))
        db.add(feedback)
    else:
        feedback.rating = payload.rating
        feedback.reason_code = payload.reason_code
        feedback.comment = payload.comment
        feedback.created_at = datetime.now(UTC)
    await db.flush()
    if not settings.admin_demo_mode:
        try:
            async with db.begin_nested():
                await EvolutionSampleRecorder.attach_feedback(
                    db,
                    chat_log_id=payload.chat_log_id,
                    rating=payload.rating,
                    reason=payload.reason_code,
                    comment=payload.comment,
                    commit=False,
                )
        except Exception:
            logger.exception("Evolution feedback recording failed; preserving visitor feedback.")
    result = FeedbackResponse(id=feedback.id, rating=feedback.rating, message="评价已更新" if updated else "感谢您的反馈")
    await db.commit()
    return result


@router.get("/experience-report", response_model=ExperienceReport)
async def get_experience_report(
    range: str = Query(default="week", pattern="^(today|week|month)$"),
    _: None = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db_session),
) -> ExperienceReport:
    return await ExperienceReportService(db, get_app_settings().admin_demo_mode).build(range, _hit_level_label)


@router.get("/operations/health")
async def get_operations_health(
    _: None = Depends(require_admin_token), settings: Settings = Depends(get_app_settings),
    db: AsyncSession = Depends(get_db_session),
) -> dict:
    await db.execute(select(1))
    return {"status": "ok", "demo_mode": settings.admin_demo_mode}


@router.get("/operations")
async def get_operations(
    range: Literal["today", "week", "month"] = "week",
    view: Literal["overview", "analysis"] | None = None,
    _: None = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    return await OperationsReport(db, settings.admin_demo_mode).build(range, _hit_level_label, view=view)


@router.get("/operations/questions")
async def get_operations_questions(
    range: Literal["today", "week", "month"] = "week",
    path: str | None = Query(default=None, max_length=50),
    rating: Literal["positive", "negative"] | None = None,
    before_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=25, ge=1, le=50),
    _: None = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    return await OperationsReport(db, settings.admin_demo_mode).questions(range, path, rating, before_id, limit)


@router.get("/operations/questions/{log_id}")
async def get_operations_question(
    log_id: int,
    _: None = Depends(require_admin_token),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    detail = await OperationsReport(db, settings.admin_demo_mode).detail(log_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="未找到问答记录")
    return detail
