from __future__ import annotations

import json
from collections import Counter
from typing import Any

from sqlalchemy import func, literal, null, select, type_coerce, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_log import ChatLog
from app.schemas.insights import EmotionDistributionItem, EmotionInsights, RecentEmotionItem


EMOTION_LABELS = {
    "positive": "积极",
    "neutral": "中性",
    "confused": "困惑",
    "dissatisfied": "不满",
    "anxious": "焦虑",
    "urgent": "紧急",
}
ATTENTION_EMOTIONS = {"confused", "dissatisfied", "anxious", "urgent"}


def _modalities(payload: str | list[Any] | None) -> list[str]:
    if isinstance(payload, list):
        return [str(item) for item in payload]
    try:
        parsed = json.loads(payload or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return [str(item) for item in parsed] if isinstance(parsed, list) else []


def build_emotion_insights(logs: list[ChatLog]) -> EmotionInsights:
    total = len(logs)
    distribution = Counter((log.fused_emotion or "neutral") for log in logs)
    multimodal_count = sum(
        1
        for log in logs
        if "audio" in _modalities(log.emotion_modalities) or log.audio_emotion
    )
    return _summary(total, distribution, multimodal_count, sum(1 for log in logs if log.emotion_conflict), logs[:10])


async def query_emotion_insights(db: AsyncSession, scope) -> EmotionInsights:
    # Group exact stored modalities before decoding, so malformed legacy JSON
    # has the same semantics on both databases. Keep detail and totals in one
    # statement so that recent rows and counts share a snapshot.
    has_audio = (ChatLog.audio_emotion.is_not(None) & (ChatLog.audio_emotion != "")).label("has_audio")
    detail_columns = (
        ChatLog.id, ChatLog.raw_query, ChatLog.input_mode, ChatLog.text_emotion,
        ChatLog.audio_emotion, ChatLog.emotion_confidence, ChatLog.response_strategy, ChatLog.created_at,
    )
    emotion_columns = (ChatLog.fused_emotion, ChatLog.emotion_modalities, ChatLog.emotion_conflict)
    recent_rows = (
        select(*emotion_columns, *detail_columns).where(scope)
        .order_by(ChatLog.created_at.desc(), ChatLog.id.desc()).limit(10).subquery()
    )
    report = union_all(
        select(*emotion_columns, has_audio, func.count().label("size"),
               *(type_coerce(null(), column.type).label(column.key) for column in detail_columns))
        .where(scope).group_by(*emotion_columns, has_audio),
        select(*(recent_rows.c[column.key] for column in emotion_columns), literal(False), literal(0),
               *(recent_rows.c[column.key] for column in detail_columns)),
    ).subquery()
    rows = await db.stream(select(report).order_by(report.c.size.desc(), report.c.created_at.desc(), report.c.id.desc()))
    total = multimodal_count = conflict_count = 0
    distribution: Counter[str] = Counter()
    recent = []
    try:
        async for batch in rows.partitions(512):
            for row in batch:
                if not row.size:
                    recent.append(row)
                    continue
                total += row.size
                distribution[row.fused_emotion or "neutral"] += row.size
                if row.emotion_conflict:
                    conflict_count += row.size
                if row.has_audio or "audio" in _modalities(row.emotion_modalities):
                    multimodal_count += row.size
    finally:
        await rows.close()
    return _summary(total, distribution, multimodal_count, conflict_count, recent)


def _summary(total: int, distribution: Counter[str], multimodal_count: int, conflict_count: int, recent_rows) -> EmotionInsights:
    recent = [
        RecentEmotionItem(
            id=log.id,
            query=log.raw_query,
            input_mode=log.input_mode,
            text_emotion=log.text_emotion or "neutral",
            audio_emotion=log.audio_emotion,
            fused_emotion=log.fused_emotion or "neutral",
            confidence=round(float(log.emotion_confidence or 0), 3),
            conflict=bool(log.emotion_conflict),
            modalities=_modalities(log.emotion_modalities),
            response_strategy=log.response_strategy or "neutral",
            created_at=log.created_at,
        )
        for log in recent_rows
    ]
    return EmotionInsights(
        total_analyzed=total,
        multimodal_count=multimodal_count,
        conflict_count=conflict_count,
        attention_count=sum(distribution[emotion] for emotion in ATTENTION_EMOTIONS),
        urgent_count=distribution["urgent"],
        distribution=[
            EmotionDistributionItem(
                emotion=emotion,
                label=label,
                count=distribution[emotion],
                ratio=round(distribution[emotion] / total, 3) if total else 0,
            )
            for emotion, label in EMOTION_LABELS.items()
        ],
        recent=recent,
    )
