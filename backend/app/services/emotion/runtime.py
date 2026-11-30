from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING

from app.services.emotion.prototypes import prototypes_fingerprint
from app.services.emotion.semantic import EmotionSemanticClassifier

if TYPE_CHECKING:
    from app.services.rag.embedder import BaseEmbedder

logger = logging.getLogger(__name__)

_emotion_classifier: EmotionSemanticClassifier | None = None
_emotion_classifier_key: tuple | None = None
_emotion_classifier_lock = threading.Lock()


def get_emotion_semantic_classifier(
    embedder: "BaseEmbedder | None",
    *,
    threshold: float = 0.60,
    margin: float | None = None,
) -> EmotionSemanticClassifier | None:
    if embedder is None:
        return None
    key = (embedder.model_name, threshold, margin, prototypes_fingerprint())
    global _emotion_classifier, _emotion_classifier_key
    if _emotion_classifier is not None and _emotion_classifier_key == key:
        return _emotion_classifier
    with _emotion_classifier_lock:
        if _emotion_classifier is not None and _emotion_classifier_key == key:
            return _emotion_classifier
        try:
            classifier = EmotionSemanticClassifier(embedder, threshold=threshold, margin=margin)
        except Exception:
            logger.exception("Emotion semantic classifier build failed; semantic recall disabled.")
            return None
        _emotion_classifier = classifier
        _emotion_classifier_key = key
        return classifier
