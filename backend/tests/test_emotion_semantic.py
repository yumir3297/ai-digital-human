import asyncio
import math

import pytest

from app.services.emotion.models import EmotionLabel, EmotionSignal
from app.services.emotion.prototypes import (
    ALLOWED_SEMANTIC_LABELS,
    NEUTRAL_CONTRAST_PROTOTYPES,
    PROTOTYPES,
    prototypes_fingerprint,
)
from app.services.emotion.semantic import EmotionSemanticClassifier


def test_prototype_table_structure_is_valid() -> None:
    assert set(PROTOTYPES) == {
        EmotionLabel.POSITIVE,
        EmotionLabel.CONFUSED,
        EmotionLabel.DISSATISFIED,
        EmotionLabel.ANXIOUS,
    }
    assert EmotionLabel.URGENT not in PROTOTYPES
    assert EmotionLabel.NEUTRAL not in PROTOTYPES
    assert ALLOWED_SEMANTIC_LABELS == frozenset(PROTOTYPES)

    ids = [pid for items in PROTOTYPES.values() for pid, _ in items]
    ids += [pid for pid, _ in NEUTRAL_CONTRAST_PROTOTYPES]
    assert len(ids) == len(set(ids)), "原型 id 必须全局唯一"
    for items in PROTOTYPES.values():
        assert 5 <= len(items) <= 10, "每类 5-10 条原型"
    assert len(NEUTRAL_CONTRAST_PROTOTYPES) >= 10
    for _, sentence in [i for items in PROTOTYPES.values() for i in items] + list(NEUTRAL_CONTRAST_PROTOTYPES):
        assert sentence.strip() and "\n" not in sentence


def test_prototypes_fingerprint_is_stable_and_content_sensitive() -> None:
    assert prototypes_fingerprint() == prototypes_fingerprint()
    assert len(prototypes_fingerprint()) == 12


class TableEmbedder:
    """按句子查表返回向量的确定性 embedder。"""

    model_name = "fake-emotion"

    def __init__(self, table: dict[str, list[float]]) -> None:
        self.table = table
        self.batch_calls: list[list[str]] = []

    def embed(self, text: str) -> list[float]:
        return list(self.table.get(text, [0.0, 0.0, 1.0]))

    def embed_texts(self, texts):
        items = list(texts)
        self.batch_calls.append(items)
        return [self.embed(t) for t in items]


def _demo_classifier(**overrides) -> EmotionSemanticClassifier:
    table = {
        "排队好烦": [1.0, 0.0, 0.0],
        "没听懂": [0.0, 1.0, 0.0],
        "门票多少钱": [0.0, 0.0, 1.0],
        "这队排得我想走了": [0.99, 0.0, 0.01],
        "完全无关的句子": [0.0, 0.0, 1.0],
    }
    kwargs = dict(
        prototypes={EmotionLabel.DISSATISFIED: (("p-diss-01", "排队好烦"),)},
        contrast_prototypes=(("n-fact-01", "门票多少钱"),),
        threshold=0.60,
    )
    kwargs.update(overrides)
    return EmotionSemanticClassifier(TableEmbedder(table), **kwargs)


def test_semantic_hit_returns_signal_with_floor_and_evidence() -> None:
    signal = _demo_classifier().classify("这队排得我想走了")
    assert signal is not None
    assert signal.label == EmotionLabel.DISSATISFIED
    assert signal.source == "text_semantic"
    assert signal.confidence >= 0.72
    assert signal.intensity in {0.45, 0.6, 0.75}
    assert signal.evidence[0].startswith("semantic:p-diss-01@")


def test_contrast_prototype_suppresses_hit() -> None:
    assert _demo_classifier().classify("门票多少钱") is None


def test_below_threshold_returns_none() -> None:
    # 无对照原型时，无关句与唯一原型余弦为 0，低于阈值 → 门控返回 None
    classifier = _demo_classifier(contrast_prototypes=(), threshold=0.60)
    assert classifier.classify("完全无关的句子") is None


def test_nan_score_does_not_pass_gate() -> None:
    class NanEmbedder(TableEmbedder):
        def embed(self, text: str) -> list[float]:
            return [math.nan, 0.0, 0.0]

    classifier = EmotionSemanticClassifier(
        NanEmbedder({}),
        prototypes={EmotionLabel.DISSATISFIED: (("p-diss-01", "排队好烦"),)},
        contrast_prototypes=(),
        threshold=0.60,
    )
    assert classifier.classify("任意输入") is None


def test_cosine_guard_for_dimension_mismatch_and_zero_norm() -> None:
    assert EmotionSemanticClassifier._cosine_similarity([1.0], [1.0, 2.0]) == 0.0
    assert EmotionSemanticClassifier._cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0


def test_margin_disabled_by_default_and_gates_when_enabled() -> None:
    prototypes = {
        EmotionLabel.DISSATISFIED: (("p-diss-01", "排队好烦"),),
        EmotionLabel.CONFUSED: (("p-conf-01", "没听懂"),),
    }
    table = {
        "排队好烦": [1.0, 0.0, 0.0],
        "没听懂": [0.9, 0.1, 0.0],
        "模糊输入": [1.0, 0.0, 0.0],
        "偏迷惑": [0.9, 0.1, 0.0],
    }
    loose = EmotionSemanticClassifier(TableEmbedder(table), prototypes=prototypes, contrast_prototypes=(), threshold=0.6)
    assert loose.classify("偏迷惑") is not None  # margin 关闭：取 top-1
    strict = EmotionSemanticClassifier(
        TableEmbedder(table), prototypes=prototypes, contrast_prototypes=(), threshold=0.6, margin=0.2
    )
    assert strict.classify("偏迷惑") is None  # top1-top2 太小 → 抑制


def test_build_validates_embedding_count() -> None:
    class ShortEmbedder(TableEmbedder):
        def embed_texts(self, texts):
            return [[1.0, 0.0, 0.0]]  # 2 条原型却只返回 1 个向量

    with pytest.raises(RuntimeError):
        EmotionSemanticClassifier(
            ShortEmbedder({}),
            prototypes={
                EmotionLabel.DISSATISFIED: (("p-diss-01", "排队好烦"),),
                EmotionLabel.CONFUSED: (("p-conf-01", "没听懂"),),
            },
            contrast_prototypes=(),
        )


from app.services.emotion.hybrid import HybridEmotionAnalyzer
from app.services.emotion.text import TextEmotionAnalyzer


class StubSemantic:
    def __init__(self, signal=None, error: Exception | None = None) -> None:
        self.signal = signal
        self.error = error
        self.calls: list[str] = []

    def classify(self, text: str):
        self.calls.append(text)
        if self.error is not None:
            raise self.error
        return self.signal


def _analyze(analyzer: HybridEmotionAnalyzer, text: str) -> EmotionSignal:
    return asyncio.run(analyzer.analyze(text))


def test_rule_non_neutral_short_circuits_before_semantic() -> None:
    stub = StubSemantic(EmotionSignal(EmotionLabel.POSITIVE, 0.9, 0.5, "text_semantic"))
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=stub)
    result = _analyze(analyzer, "排队太久了，体验很差")
    assert result.label == EmotionLabel.DISSATISFIED
    assert result.source == "text_rules"
    assert stub.calls == []


def test_semantic_fills_neutral_gap() -> None:
    signal = EmotionSignal(EmotionLabel.DISSATISFIED, 0.75, 0.6, "text_semantic", ("semantic:p-diss-01@0.80",))
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=StubSemantic(signal))
    result = _analyze(analyzer, "这队排得我想走了")
    assert result.label == EmotionLabel.DISSATISFIED
    assert result.source == "text_semantic"


def test_degrade_to_rules_when_semantic_missing() -> None:
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=None)
    result = _analyze(analyzer, "这队排得我想走了")
    assert result.label == EmotionLabel.NEUTRAL
    assert result.source == "text_rules"


def test_urgent_never_consults_semantic() -> None:
    stub = StubSemantic(EmotionSignal(EmotionLabel.POSITIVE, 0.9, 0.5, "text_semantic"))
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=stub)
    result = _analyze(analyzer, "我的孩子找不到了，快帮帮我！")
    assert result.label == EmotionLabel.URGENT
    assert stub.calls == []


def test_empty_or_unavailable_text_short_circuits() -> None:
    stub = StubSemantic(EmotionSignal(EmotionLabel.POSITIVE, 0.9, 0.5, "text_semantic"))
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=stub)
    result = _analyze(analyzer, "   ")
    assert result.available is False
    assert stub.calls == []


def test_semantic_exception_falls_back_to_rules() -> None:
    analyzer = HybridEmotionAnalyzer(
        rules=TextEmotionAnalyzer(),
        semantic=StubSemantic(error=RuntimeError("boom")),
    )
    result = _analyze(analyzer, "这队排得我想走了")
    assert result.label == EmotionLabel.NEUTRAL
    assert result.source == "text_rules"


def test_is_factual_question_table() -> None:
    from app.services.emotion.hybrid import _is_factual_question

    assert _is_factual_question("门票多少钱") is True
    assert _is_factual_question("几点关门") is True
    assert _is_factual_question("卫生间在哪里") is True
    assert _is_factual_question("外面热不热") is False
    assert _is_factual_question("门票太贵了，感觉不值") is False
    assert _is_factual_question("这队排得我想走了") is False


def test_factual_question_guard_skips_semantic() -> None:
    stub = StubSemantic(EmotionSignal(EmotionLabel.DISSATISFIED, 0.8, 0.6, "text_semantic"))
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=stub)
    result = _analyze(analyzer, "门票多少钱")
    assert result.label == EmotionLabel.NEUTRAL
    assert stub.calls == []


def test_factual_question_guard_does_not_suppress_plain_complaint() -> None:
    signal = EmotionSignal(EmotionLabel.DISSATISFIED, 0.8, 0.6, "text_semantic")
    stub = StubSemantic(signal)
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=stub)
    result = _analyze(analyzer, "门票太贵了，感觉不值")
    assert result.label == EmotionLabel.DISSATISFIED
    assert stub.calls == ["门票太贵了，感觉不值"]


def test_demo_line_still_reaches_semantic() -> None:
    signal = EmotionSignal(EmotionLabel.DISSATISFIED, 0.8, 0.6, "text_semantic")
    stub = StubSemantic(signal)
    analyzer = HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=stub)
    assert _analyze(analyzer, "这队排得我想走了").label == EmotionLabel.DISSATISFIED
    assert stub.calls == ["这队排得我想走了"]
