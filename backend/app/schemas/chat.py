from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.selection import SelectionContext
from app.schemas.guide_loop import GuideLoopContext


class ConversationContext(BaseModel):
    last_subject: str | None = None
    history_summary: str | None = None


class VisionConfirmation(BaseModel):
    site_id: str = Field(min_length=1, max_length=64)
    spot_code: str = Field(min_length=1, max_length=100)
    published_revision_id: str = Field(min_length=1, max_length=36)


class VisionContext(BaseModel):
    scene_summary: str = ""
    candidate_attractions: list[str] = Field(default_factory=list)
    visual_tags: list[str] = Field(default_factory=list)
    retrieval_query: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, allow_inf_nan=False)
    confirmation: VisionConfirmation | None = None


class EmotionContext(BaseModel):
    audio_emotion: Literal[
        "positive",
        "neutral",
        "confused",
        "dissatisfied",
        "anxious",
        "urgent",
    ] | None = None
    audio_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    audio_source: str | None = Field(default=None, max_length=50)
    audio_event: str | None = Field(default=None, max_length=100)


class GuideNarrationControl(BaseModel):
    """Bounded expression controls for proactive narration.

    These fields never describe facts. They only shape delivery after the
    selected attraction and evidence are resolved from ``query``.
    """

    model_config = ConfigDict(extra="ignore")

    schema_version: Literal["1"] = "1"
    style: Literal["short_narration", "full_narration"] | None = None
    interests: list[
        Literal["history", "nature", "architecture", "culture", "family", "photography", "food"]
    ] = Field(default_factory=list, max_length=3)
    time_budget: Literal["short", "standard", "extended"] | None = None
    weather_adaptation: Literal["precipitation"] | None = None
    simulated: bool = False


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1000)
    session_id: str = Field(min_length=1, max_length=100)
    input_mode: Literal["text", "voice"] = "text"
    text_only: bool = False
    persona: Literal["hanfu", "monk", "modern"] | None = None
    audience: Literal["child", "adult", "expert"] | None = None
    """讲解口径（分众化）：儿童易懂 / 常规 / 文化深度。与 SelectionContext.audience_type
    （路线推荐人群画像 family/culture/free/leisure/general）是两个独立概念，不要合并。"""
    visitor_id: str | None = Field(default=None, min_length=1, max_length=64)
    """稳定的匿名游客标识（前端 localStorage 生成），用于跨会话记忆；不承载任何身份信息。"""
    tts_voice: Literal[
        "gentle-female",
        "calm-female",
        "deep-male",
        "lively-female",
    ] | None = None
    tts_rate: int = Field(default=100, ge=80, le=150)
    tts_volume: int = Field(default=80, ge=0, le=100)
    context: ConversationContext | None = None
    selection: SelectionContext | None = None
    vision_context: VisionContext | None = None
    emotion_context: EmotionContext | None = None
    guide_control: GuideNarrationControl | None = None
    """情境主动讲解的有界表达控制；不参与意图、选择、检索或事实陈述。"""
    guide_loop: GuideLoopContext | None = None


class ChatReplayRequest(BaseModel):
    chat_log_id: int = Field(gt=0)
    session_id: str = Field(min_length=1, max_length=100)
    tts_voice: Literal[
        "gentle-female",
        "calm-female",
        "deep-male",
        "lively-female",
    ] | None = None


class ChatReplayResponse(BaseModel):
    base64_audio: str
    duration_ms: int = Field(ge=0)
    provider: str
    available: bool


class ChatReplayRequest(BaseModel):
    chat_log_id: int = Field(gt=0)
    session_id: str = Field(min_length=1, max_length=100)
    tts_voice: Literal[
        "gentle-female",
        "calm-female",
        "deep-male",
        "lively-female",
    ] | None = None


class ChatReplayResponse(BaseModel):
    base64_audio: str
    duration_ms: int = Field(ge=0)
    provider: str
    available: bool


class SourceItem(BaseModel):
    evidence_id: str | None = None
    entry_id: int | None = None
    revision_id: str | None = None
    chunk_id: str | None = None
    title: str
    snippet: str
    source: str
    score: float | None = None


class StreamEventPayload(BaseModel):
    type: str
    data: dict[str, Any]
