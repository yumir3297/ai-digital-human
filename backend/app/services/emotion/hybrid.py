from __future__ import annotations

import asyncio
import logging

from app.services.emotion.models import EmotionLabel, EmotionSignal
from app.services.emotion.semantic import EmotionSemanticClassifier
from app.services.emotion.text import TextEmotionAnalyzer

logger = logging.getLogger(__name__)


_FACTUAL_DOMAIN_CUES = (
    "门票", "票价", "价格", "多少钱", "费用", "收费",
    "几点", "开放时间", "什么时候开放", "营业时间",
    "在哪里", "在哪儿", "怎么走", "多远",
    "停车", "卫生间", "厕所", "寄存", "轮椅", "讲解器", "wifi", "WiFi", "无线网",
    "退票", "宠物",
)
_QUESTION_MARKERS = ("吗", "呢", "?", "？", "多少", "几", "怎么", "哪", "能不能", "可不可以", "是不是", "有没有")


def _is_factual_question(text: str) -> bool:
    """事实型问句（领域线索 + 疑问标记）不交给语义层，避免给 FAQ 直答误拼致歉前缀。"""
    normalized = (text or "").strip()
    if not normalized:
        return False
    has_domain = any(cue in normalized for cue in _FACTUAL_DOMAIN_CUES)
    has_question = any(marker in normalized for marker in _QUESTION_MARKERS)
    return has_domain and has_question


class HybridEmotionAnalyzer:
    """规则优先、语义补召回的两级文本情绪识别。"""

    def __init__(
        self,
        *,
        rules: TextEmotionAnalyzer,
        semantic: EmotionSemanticClassifier | None = None,
    ) -> None:
        self.rules = rules
        self.semantic = semantic

    async def analyze(self, text: str) -> EmotionSignal:
        rule_signal = self.rules.analyze(text)
        if not rule_signal.available or not (text or "").strip():
            return rule_signal
        if rule_signal.label != EmotionLabel.NEUTRAL:
            return rule_signal
        if _is_factual_question(text):
            return rule_signal
        if self.semantic is None:
            return rule_signal
        try:
            semantic_signal = await asyncio.to_thread(self.semantic.classify, text)
        except Exception:
            logger.exception("Emotion semantic classification failed; falling back to rules.")
            return rule_signal
        return semantic_signal or rule_signal
