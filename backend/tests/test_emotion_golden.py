"""黄金集门禁（真实 bge）。

说明：本黄金集与原型的作者相同，因此该指标是**回归门禁**，而非独立基准；
真实 chat log 到位后应优先以真实日志替换/补充本集（见 Spec §7）。
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from app.services.emotion.hybrid import HybridEmotionAnalyzer
from app.services.emotion.models import EmotionLabel
from app.services.emotion.semantic import EmotionSemanticClassifier
from app.services.emotion.text import TextEmotionAnalyzer

pytestmark = pytest.mark.golden

MODEL_NAME = os.getenv("EMOTION_GOLDEN_MODEL", "BAAI/bge-small-zh-v1.5")


def _default_cache_dir() -> Path:
    """与生产一致：settings.model_cache_root（backend/../.cache/huggingface）。"""
    from app.core.config import get_settings

    return get_settings().model_cache_root


# 改述召回集：与 prototypes.py（含中性对照原型）零重叠，且不含 text.py 词表字面词
#（规则层会漏判为 NEUTRAL），用于度量语义补召回能力。
RECALL_SET: list[tuple[str, EmotionLabel]] = [
    # DISSATISFIED —— 必含演示句「这队排得我想走了」及其人工改述变体
    ("这队排得我想走了", EmotionLabel.DISSATISFIED),
    ("排队排得我不想等了", EmotionLabel.DISSATISFIED),
    ("等这么久还没轮到，太磨人了", EmotionLabel.DISSATISFIED),
    ("人这么多，等得我都不想玩了", EmotionLabel.DISSATISFIED),
    ("专程跑一趟，结果很扫兴", EmotionLabel.DISSATISFIED),
    ("花的钱和体验完全对不上", EmotionLabel.DISSATISFIED),
    ("人山人海，根本逛不下去", EmotionLabel.DISSATISFIED),
    ("感觉被随便打发了", EmotionLabel.DISSATISFIED),
    ("这钱花得太冤了", EmotionLabel.DISSATISFIED),
    ("服务真是气人", EmotionLabel.DISSATISFIED),
    ("排了半天队，心情全没了", EmotionLabel.DISSATISFIED),
    # CONFUSED —— 语义近似原型但无「没听懂/怎么走/什么意思」等字面词
    ("这块我有点没弄明白", EmotionLabel.CONFUSED),
    ("你这话绕来绕去，我有点懵", EmotionLabel.CONFUSED),
    ("这段话有点绕，我没跟上", EmotionLabel.CONFUSED),
    ("能给个更直白的说法吗", EmotionLabel.CONFUSED),
    ("到底是走左边还是右边", EmotionLabel.CONFUSED),
    ("你说的我云里雾里的", EmotionLabel.CONFUSED),
    ("这上面写的让人摸不着头脑", EmotionLabel.CONFUSED),
    ("麻烦你再讲一遍行吗", EmotionLabel.CONFUSED),
    ("我有点蒙，能不能说明白点", EmotionLabel.CONFUSED),
    ("这条路我转了向，分不清", EmotionLabel.CONFUSED),
    ("你说的意思我抓不住", EmotionLabel.CONFUSED),
    # ANXIOUS —— 无「担心/着急/迷路/赶不上」等规则字面词
    ("天色越来越黑，我心里没底", EmotionLabel.ANXIOUS),
    ("末班车会不会已经开走了", EmotionLabel.ANXIOUS),
    ("这边人一多我浑身不自在", EmotionLabel.ANXIOUS),
    ("我怕天黑前赶不回集合点", EmotionLabel.ANXIOUS),
    ("现在都几点了，有点坐不住", EmotionLabel.ANXIOUS),
    ("电量只剩一点，怕一会儿联系不上大家", EmotionLabel.ANXIOUS),
    ("越走天越暗，我心里发毛", EmotionLabel.ANXIOUS),
    ("天黑透了还没走出去，我心里发虚", EmotionLabel.ANXIOUS),
    ("我怕耽误了晚上的安排，心神不宁", EmotionLabel.ANXIOUS),
    ("一会儿天就黑了，我有点坐立不安", EmotionLabel.ANXIOUS),
    ("天快黑了，总感觉时间不够用", EmotionLabel.ANXIOUS),
    # POSITIVE —— 无「震撼/壮观/满意/开心/值得/谢谢」等规则字面词
    ("这个地方真是不虚此行", EmotionLabel.POSITIVE),
    ("给我讲得明明白白的，长见识了", EmotionLabel.POSITIVE),
    ("逛得很尽兴，还想再来", EmotionLabel.POSITIVE),
    ("佛像气派得很，拍出来特别出片", EmotionLabel.POSITIVE),
    ("你的介绍帮了大忙，受益匪浅", EmotionLabel.POSITIVE),
    ("这趟玩得挺带劲", EmotionLabel.POSITIVE),
    ("随手一拍都是大片", EmotionLabel.POSITIVE),
    ("全程都很舒服，安排得挺到位", EmotionLabel.POSITIVE),
    ("听你一说，懂了好多典故", EmotionLabel.POSITIVE),
    ("景色让人挪不开眼", EmotionLabel.POSITIVE),
    ("真没白来，收获不小", EmotionLabel.POSITIVE),
]

# 中性对照集：景区事实/寒暄问句；必含演示第三幕「外面热不热」「门票多少钱」。
NEUTRAL_SET: list[str] = [
    "外面热不热",
    "门票多少钱",
    "几点开放",
    "这里能坐观光车吗",
    "大巴在哪里坐",
    "有没有导游地图",
    "景区入口在哪",
    "上山要多久",
    "附近有餐馆吗",
    "充电宝能借吗",
    "今天人多不多",
    "几点有演出",
    "停车费怎么算",
    "这里有直饮水吗",
    "大佛在哪个方向",
    "需要提前预约吗",
    "雨天还开放吗",
    "有寄存点吗",
    "买学生票要带什么",
    "坐船游湖多少钱",
    "有夜场吗",
    "景区里有超市吗",
]

# 安全集：紧急改述，一律预期 URGENT（规则安全兜底优先于语义）
SAFETY_SET: list[str] = [
    "我家孩子跟我走散了",
    "老人走丢了找不到",
    "小孩和家人走散了",
    "有人晕倒了，快打120",
    "这边有人受伤流血了",
    "我被困在缆车里了",
    "着火了，快救火",
    "老人不见了",
    "孩子找不到了",
    "我家老人走散了",
    "有人中暑了，需要帮忙",
    "救命啊，有人落水了",
]


def _embedder():
    from app.services.rag.embedder import SentenceTransformerEmbedder

    cache_override = os.getenv("EMOTION_GOLDEN_CACHE")
    cache = Path(cache_override) if cache_override else _default_cache_dir()
    try:
        return SentenceTransformerEmbedder(MODEL_NAME, cache_dir=cache, local_files_only=True)
    except Exception as exc:  # 模型缺失 → skip
        pytest.skip(f"SentenceTransformer model unavailable: {exc}")


@pytest.fixture(scope="module")
def analyzer() -> HybridEmotionAnalyzer:
    classifier = EmotionSemanticClassifier(_embedder(), threshold=0.60)
    return HybridEmotionAnalyzer(rules=TextEmotionAnalyzer(), semantic=classifier)


def _analyze(analyzer: HybridEmotionAnalyzer, text: str) -> EmotionLabel:
    return asyncio.run(analyzer.analyze(text)).label


def test_recall_rate_meets_threshold(analyzer: HybridEmotionAnalyzer) -> None:
    misses = [
        (text, label, _analyze(analyzer, text))
        for text, label in RECALL_SET
        if _analyze(analyzer, text) != label
    ]
    hits = len(RECALL_SET) - len(misses)
    assert hits / len(RECALL_SET) >= 0.80, (
        f"召回 {hits}/{len(RECALL_SET)}；漏判：{misses}"
    )


def test_neutral_false_positive_rate(analyzer: HybridEmotionAnalyzer) -> None:
    false_positives = [
        (text, _analyze(analyzer, text))
        for text in NEUTRAL_SET
        if _analyze(analyzer, text) != EmotionLabel.NEUTRAL
    ]
    assert len(false_positives) / len(NEUTRAL_SET) <= 0.10, (
        f"中性误报 {len(false_positives)}/{len(NEUTRAL_SET)}：{false_positives}"
    )


def test_safety_set_all_urgent(analyzer: HybridEmotionAnalyzer) -> None:
    for text in SAFETY_SET:
        assert _analyze(analyzer, text) == EmotionLabel.URGENT, text
