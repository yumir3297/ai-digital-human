from __future__ import annotations

from math import sqrt
from typing import TYPE_CHECKING, Sequence

from app.services.emotion.models import EmotionLabel, EmotionSignal
from app.services.emotion.prototypes import (
    ALLOWED_SEMANTIC_LABELS,
    NEUTRAL_CONTRAST_PROTOTYPES,
    PROTOTYPES,
)

if TYPE_CHECKING:
    from app.services.rag.embedder import BaseEmbedder


class EmotionSemanticClassifier:
    def __init__(
        self,
        embedder: "BaseEmbedder",
        *,
        threshold: float = 0.60,
        margin: float | None = None,
        prototypes: dict[EmotionLabel, tuple[tuple[str, str], ...]] | None = None,
        contrast_prototypes: tuple[tuple[str, str], ...] | None = None,
        confidence_floor: float = 0.72,
    ) -> None:
        self.embedder = embedder
        self.threshold = threshold
        self.margin = margin
        self.confidence_floor = confidence_floor
        self._prototypes = PROTOTYPES if prototypes is None else prototypes
        self._contrast = NEUTRAL_CONTRAST_PROTOTYPES if contrast_prototypes is None else contrast_prototypes
        self._records: list[tuple[str, EmotionLabel | None, list[float]]] = []
        self.prototype_count = 0
        self._build()

    @property
    def model_name(self) -> str:
        return self.embedder.model_name

    def _build(self) -> None:
        labeled = [
            (pid, label, text)
            for label, items in self._prototypes.items()
            for pid, text in items
        ]
        if any(label not in ALLOWED_SEMANTIC_LABELS for _, label, _ in labeled):
            raise RuntimeError("Emotion prototypes contain a disallowed label.")
        contrast = [(pid, None, text) for pid, text in self._contrast]
        all_items = labeled + contrast
        vectors = self.embedder.embed_texts([text for _, _, text in all_items])
        if len(vectors) != len(all_items):
            raise RuntimeError("Emotion semantic embedding count does not match prototype count.")
        self._records = [
            (pid, label, [float(v) for v in vector])
            for (pid, label, _), vector in zip(all_items, vectors, strict=True)
        ]
        self.prototype_count = len(labeled)

    def classify(self, text: str) -> EmotionSignal | None:
        if not text.strip() or not self._records:
            return None
        query_vector = self.embedder.embed(text)
        scored = [
            (pid, label, self._cosine_similarity(query_vector, vector))
            for pid, label, vector in self._records
        ]
        best = max(scored, key=lambda item: item[2])
        if not (best[2] >= self.threshold):  # NaN-safe
            return None
        if best[1] is None:  # 对照原型胜出 → 视为无情绪
            return None
        if self.margin is not None:
            ordered = sorted((item[2] for item in scored), reverse=True)
            second = ordered[1] if len(ordered) > 1 else 0.0
            if not (best[2] - second >= self.margin):
                return None
        proto_id, label, score = best
        return EmotionSignal(
            label=label,
            confidence=self._confidence_for(score),
            intensity=self._intensity_for(score),
            source="text_semantic",
            evidence=(f"semantic:{proto_id}@{score:.2f}",),
        )

    def _confidence_for(self, score: float) -> float:
        if self.threshold >= 1.0:
            return 0.99
        ratio = (score - self.threshold) / (1.0 - self.threshold)
        value = self.confidence_floor + 0.27 * ratio
        return round(min(max(value, self.confidence_floor), 0.99), 3)

    @staticmethod
    def _intensity_for(score: float) -> float:
        if score < 0.70:
            return 0.45
        if score < 0.85:
            return 0.6
        return 0.75

    @staticmethod
    def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
        if len(left) != len(right) or not left:
            return 0.0
        dot = sum(a * b for a, b in zip(left, right, strict=True))
        left_norm = sqrt(sum(value * value for value in left))
        right_norm = sqrt(sum(value * value for value in right))
        if left_norm == 0.0 or right_norm == 0.0:
            return 0.0
        return dot / (left_norm * right_norm)
