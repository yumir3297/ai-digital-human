import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.services.emotion.hybrid import HybridEmotionAnalyzer
from app.services.emotion.models import EmotionLabel, EmotionSignal
from app.services.emotion.text import TextEmotionAnalyzer
from app.services.qa.request_context_resolver import RequestContextResolver


def test_request_context_uses_semantic_emotion():
    signal = EmotionSignal(EmotionLabel.DISSATISFIED, 0.8, 0.6, "text_semantic")
    semantic = SimpleNamespace(classify=lambda text: signal)
    selector = SimpleNamespace(resolve=AsyncMock(return_value=SimpleNamespace(warnings=["invalid_attraction_id"])))
    resolver = RequestContextResolver(
        guided_selector=selector, query_rewriter=None, intent_router=None,
        visitor_memory_repository=None, vision_catalog=None, vision_site_id=None,
        text_emotion_analyzer=HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=semantic),
    )
    request = SimpleNamespace(query="这队排得我想走了", emotion_context=None,
                              selection=SimpleNamespace(attraction_id="missing"), context=None)
    result = asyncio.run(resolver.resolve(request))
    assert result.text_emotion.label == EmotionLabel.DISSATISFIED
    assert result.text_emotion.source == "text_semantic"
    assert result.error_code == "attraction_selection_stale"
