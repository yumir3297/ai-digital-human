"""景点自动讲解接口。

复用既有 QA pipeline（RAG + LLM）生成讲解词，再用其 TTS 服务合成整段音频：

- 走 ``stream_chat(text_only=True)`` 累积全文，不新增非流式 pipeline 方法。
- 结果按 ``景点|音色|模型`` 缓存并做 singleflight，二次靠近秒返回。
- 任何失败都降级为 ``available=False``，不抛 5xx，由前端改用静态简介 + 浏览器朗读。
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.chat import build_pipeline
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.knowledge.visibility import VisibilityService
from app.services.provider_budget import provider_budget_scope

router = APIRouter()
logger = logging.getLogger(__name__)

NARRATION_PROMPT = "请介绍{name}"

# pipeline 答案会带上风格化前缀与证据标记，讲解场景需要清理
# 风格化前缀形态多样（"好的，让我为您道来——" / "来，咱们看看——" / "根据官方资料记载——"），
# 统一按「开头一段不含句末标点、以 —— 收尾」的模式剥离。
_LEAD_STYLER_RE = re.compile(r"^[^。！？\n]{0,24}?——\s*")
# 检索降级时 pipeline 会插入一行说明，讲解场景直接去掉
_DEGRADED_LEAD_RE = re.compile(r"^AI讲解服务暂时不可用[^\n]*[:：]\s*")
_CITATION_RE = re.compile(r"[\[【]\s*(?:证据)?\s*\d+\s*[\]】]")
_NARRATION_CACHE: dict[str, dict[str, Any]] = {}
_LOCK_REGISTRY: dict[str, asyncio.Lock] = {}


class NarrationRequest(BaseModel):
    attraction: str = Field(min_length=1, max_length=50)
    attraction_id: int | None = Field(default=None, ge=1)
    audience: str | None = Field(default=None, min_length=1, max_length=20)
    tts_voice: str | None = None


def _cache_key(
    attraction: str,
    voice: str,
    model: str,
    *,
    attraction_id: int | None = None,
    audience: str | None = None,
) -> str:
    return f"{attraction}|{attraction_id or ''}|{audience or ''}|{voice}|{model}"


def _get_lock(key: str) -> asyncio.Lock:
    lock = _LOCK_REGISTRY.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _LOCK_REGISTRY[key] = lock
    return lock


def _clean(text: str) -> str:
    cleaned = (text or "").strip()
    cleaned = _DEGRADED_LEAD_RE.sub("", cleaned, count=1)
    cleaned = _LEAD_STYLER_RE.sub("", cleaned, count=1)
    cleaned = _CITATION_RE.sub("", cleaned)
    cleaned = cleaned.replace("**", "").replace("##", "")
    return cleaned.strip()


def _degraded(attraction: str, reason: str) -> dict[str, Any]:
    return {
        "attraction": attraction,
        "text": "",
        "base64_audio": "",
        "duration_ms": 0,
        "provider": "",
        "sources": [],
        "cached": False,
        "available": False,
        "reason": reason,
    }


async def _generate(
    session: AsyncSession,
    settings: Settings,
    attraction: str,
    tts_voice: str | None,
    *,
    attraction_id: int | None = None,
    audience: str | None = None,
) -> dict[str, Any]:
    try:
        pipeline = await build_pipeline(session, settings, tts_voice_preset=tts_voice)
    except Exception:
        logger.exception("Narration pipeline build failed for %s", attraction)
        return _degraded(attraction, "pipeline_unavailable")

    text = ""
    terminal_seen = False
    terminal_ok = False
    terminal_reason = "llm_incomplete"
    failed = False
    sources: list[dict[str, Any]] = []
    try:
        request = ChatRequest(
            query=NARRATION_PROMPT.format(name=attraction),
            session_id=f"narration-{attraction}",
            text_only=True,
            audience=audience,
            selection=(
                SelectionContext(mode="attraction", attraction_id=attraction_id)
                if attraction_id is not None
                else None
            ),
        )
        async for event in pipeline.stream_chat(request):
            data = event.data or {}
            if event.type == "sources":
                sources = list(data.get("docs") or [])
                continue
            if event.type == "text":
                # 只暂存完整文本；文本是否可作为讲解仍由可靠 terminal 决定。
                if data.get("is_complete"):
                    text = data.get("text") or text
                continue
            if event.type == "done":
                terminal_seen = True
                # fast path 与 LLM 路径都会以 done 收尾。只有显式标记 complete
                # 且未降级的 terminal 才能证明整段讲解已可靠生成。
                terminal_ok = (
                    data.get("completion") == "complete"
                    and not bool(data.get("degraded", False))
                )
                if terminal_ok:
                    terminal_reason = ""
                elif data.get("degraded"):
                    terminal_reason = "llm_unavailable"
                else:
                    terminal_reason = "llm_incomplete"
                continue
            if event.type == "error":
                failed = True
                terminal_ok = False
                terminal_reason = "llm_unavailable"
    except Exception:
        logger.exception("Narration generation failed for %s", attraction)
        failed = True
        terminal_ok = False
        terminal_reason = "llm_unavailable"

    if failed or not terminal_seen or not terminal_ok:
        reason = "llm_unavailable" if failed else (terminal_reason or "llm_incomplete")
        logger.info(
            "Narration rejected for %s: terminal_seen=%s terminal_ok=%s reason=%s",
            attraction,
            terminal_seen,
            terminal_ok,
            reason,
        )
        return _degraded(attraction, reason)

    text = _clean(text)
    if not text:
        return _degraded(attraction, "llm_unavailable")

    base64_audio = ""
    duration_ms = 0
    provider = ""
    try:
        audio = await pipeline.tts_service.synthesize(text)
        base64_audio = audio.base64_audio
        duration_ms = audio.duration_ms
        provider = audio.provider
    except Exception:
        logger.exception("Narration TTS failed for %s", attraction)

    return {
        "attraction": attraction,
        "text": text,
        "base64_audio": base64_audio,
        "duration_ms": duration_ms,
        "provider": provider,
        "sources": sources,
        "cached": False,
        "available": True,
        "reason": "" if base64_audio else "tts_unavailable",
    }


@router.post("/narration", summary="生成景点自动讲解文本与语音")
async def create_narration(
    payload: NarrationRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, Any]:
    attraction = payload.attraction.strip()
    voice = payload.tts_voice or settings.tts_voice
    # Unit-level callers may pass a lightweight placeholder session; production
    # requests always use AsyncSession and therefore always namespace by DB epoch.
    if hasattr(session, "execute"):
        epoch = await VisibilityService(session).read_epoch()
    else:
        epoch = (await KnowledgeGenerationRepository(session).get()).generation
    key = f"e{epoch}:" + _cache_key(
        attraction,
        voice,
        settings.llm_model or "stub",
        attraction_id=payload.attraction_id,
        audience=payload.audience,
    )

    cached = _NARRATION_CACHE.get(key)
    if cached is not None:
        return {**cached, "cached": True}

    async with _get_lock(key):
        cached = _NARRATION_CACHE.get(key)
        if cached is not None:
            return {**cached, "cached": True}
        with provider_budget_scope(getattr(request.app.state, "provider_budget", None)):
            result = await _generate(
                session,
                settings,
                attraction,
                payload.tts_voice,
                attraction_id=payload.attraction_id,
                audience=payload.audience,
            )
        if hasattr(session, "execute") and await VisibilityService(session).read_epoch() != epoch:
            return _degraded(attraction, "knowledge_updated")
        if result["available"]:
            _NARRATION_CACHE[key] = result
        return result
