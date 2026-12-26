import asyncio

import pytest

from app.services.qa.answer_knowledge_path_resolver import AnswerKnowledgePathResolver
from app.services.qa.faq_matcher import FAQEntry, FAQMatcher
from app.services.qa.faq_matcher import FAQMatchResult
from app.services.qa.faq_path_resolver import resolve_faq_path_for_request
from app.services.qa.guidematch_gate import GuideMatchGate, answer_scope_conflict, structured_hard_rule, text_date_conflict, load_gate


class Gate:
    def __init__(self, decision):
        self.decision = decision
        self.calls = []

    def decide(self, query, candidate):
        self.calls.append((query, candidate))
        return self.decision


class Cache:
    async def get(self, *args, **kwargs):
        raise AssertionError("gate rejection must not fall through to shared cache")


@pytest.mark.asyncio
@pytest.mark.parametrize("decision,expected", [("reuse", True), ("distinct", False), ("clarify", False)])
async def test_guidematch_controls_fuzzy_faq_and_blocks_cache(decision, expected):
    matcher = FAQMatcher()
    matcher.add([FAQEntry("one", "general", ["大佛在哪里"], "景点资料", ["来源"])])
    gate = Gate(decision)
    result = await AnswerKnowledgePathResolver(faq_matcher=matcher, cache=Cache(), guidematch_gate=gate).resolve(
        normalized_query="大佛在哪里呢", audience=None, persona="guide", vision_present=False,
        scoped_attraction=False, memory_prompt=None, neutral=True, cache_key="test", epoch=1,
        epoch_is_current=lambda: asyncio.sleep(0, result=True),
    )
    assert (result.faq_path is not None) is expected
    assert gate.calls == [("大佛在哪里呢", "大佛在哪里")]
    if not expected:
        assert result.cache_allowed is False


@pytest.mark.parametrize("field", ["poi_id", "target_id", "queried_date"])
def test_structured_conflict_and_one_sided_field(field):
    assert structured_hard_rule({field: "a"}, {field: "b"}) == "distinct"
    assert structured_hard_rule({field: "a"}, {}) == "clarify"
    assert structured_hard_rule({field: "a"}, {field: "a"}) is None


def test_text_dates_do_not_silently_reuse_different_days():
    assert text_date_conflict("今天几点开门", "明天几点开门")
    assert text_date_conflict("2026-11-12开放吗", "开放吗")
    assert not text_date_conflict("今天开放吗", "今天开门吗")


@pytest.mark.parametrize("query,candidate", [
    ("今晚几点关门", "明早几点开门"),
    ("明晚有演出吗", "今晚有演出吗"),
    ("2026年5月1日几点开门", "2026/05/02几点开门"),
])
def test_temporal_conflicts_short_circuit_model(query, candidate):
    assert text_date_conflict(query, candidate)
    # No tokenizer/model attributes: safety decisions must not invoke inference.
    assert object.__new__(GuideMatchGate).decide(query, candidate) == "clarify"


def test_same_calendar_date_spelling_preserves_model_reuse():
    assert not text_date_conflict("2026年5月1日几点开门", "2026-05-01几点开门")
    assert not text_date_conflict("今天晚上几点开门", "今晚几点开门")


@pytest.mark.parametrize("query,candidate", [
    ("星棘湖附近哪里能寄存行李？", "星棘湖附近哪里能租借行李箱？"),
    ("赤藤塔门票能退票吗？", "赤藤塔门票能改票吗？"),
    ("赤藤塔门票能退吗？", "赤藤塔门票能改吗？"),
    ("云栈岛船票可以当天购买吗？", "云栈岛船票必须提前一天购买吗？"),
    ("澄石厅的电梯能到二层吗？", "澄石厅的电梯是否直达地下二层？"),
])
def test_explicit_answer_scope_conflicts_reject_before_model(query, candidate):
    assert answer_scope_conflict(query, candidate)
    assert object.__new__(GuideMatchGate).decide(query, candidate) == "distinct"


def test_answer_scope_guard_keeps_true_paraphrases():
    assert not answer_scope_conflict("星棘湖附近能寄存行李吗", "星棘湖在哪里寄存行李")
    assert not answer_scope_conflict("澄石厅电梯能到二层吗", "澄石厅的电梯能到2层吗")


@pytest.mark.parametrize("query,candidate,expected", [
    ("星棘湖附近哪里能寄存行李？", "星棘湖附近哪里能租借行李箱？", False),
    ("赤藤塔门票能退吗？", "赤藤塔门票能改吗？", False),
    ("澄石厅的电梯能到二层吗？", "澄石厅的电梯是否直达地下二层？", False),
    ("星棘湖哪里能寄存行李呢？", "星棘湖哪里能寄存行李？", True),
])
def test_faq_route_rejects_explicit_scope_conflicts_but_preserves_reuse(query, candidate, expected):
    matcher = FAQMatcher()
    entry = FAQEntry("one", "general", [candidate], "合成回答", ["合成来源"])
    matcher.add([entry])
    matcher.match = lambda value: FAQMatchResult(True, "fuzzy", entry, candidate)
    gate = Gate("reuse")
    decision = resolve_faq_path_for_request(
        matcher, query, audience=None, persona="guide", vision_present=False,
        scoped_attraction=False, guidematch_gate=gate,
    )
    assert (decision is not None) is expected
    assert gate.calls == ([(query, candidate)] if expected else [])


def test_missing_model_disables_nonexact_faq_reuse(tmp_path):
    gate = load_gate(str(tmp_path / "absent"), "cpu")
    assert gate.decide("query", "candidate") == "clarify"
    load_gate.cache_clear()


@pytest.mark.asyncio
async def test_known_cross_attraction_is_rejected_before_model():
    matcher = FAQMatcher()
    matcher.add([
        FAQEntry("one", "景点位置", ["灵山大佛在哪里"], "大佛位置", ["来源"]),
        FAQEntry("two", "景点位置", ["九龙灌浴在哪里"], "灌浴位置", ["来源"]),
    ])
    # Force the first FAQ as the fuzzy candidate to exercise the routing fence.
    from app.services.qa.faq_matcher import FAQMatchResult
    matcher.match = lambda query: FAQMatchResult(True, "fuzzy", matcher.entries[0])
    gate = Gate("reuse")
    result = await AnswerKnowledgePathResolver(faq_matcher=matcher, cache=Cache(), guidematch_gate=gate).resolve(
        normalized_query="九龙灌浴在哪里呢", audience=None, persona="guide", vision_present=False,
        scoped_attraction=False, memory_prompt=None, neutral=True, cache_key="test", epoch=1,
        epoch_is_current=lambda: asyncio.sleep(0, result=True),
    )
    assert result.faq_path is None
    assert gate.calls == []
