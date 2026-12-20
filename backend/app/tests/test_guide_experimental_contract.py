"""GuideMatch/GuideLoop 的纯本地契约测试。"""

import pytest


from app.services.qa.faq_matcher import FAQEntry, FAQMatchResult
from app.services.qa.guideloop import GuideLoop
from app.services.qa.guidematch import GuideMatch, GuideMatchScope


@pytest.mark.parametrize("decision", ["reuse", "distinct", "clarify"])
def test_guidematch_decisions_are_explicit(decision):
    gate = GuideMatch(reuse_threshold=0.72, clarify_threshold=0.56)
    candidate = {
        "reuse": ("大佛在哪里", "大佛在哪里"),
        "distinct": ("停车场怎么收费", "灵山大佛在哪里"),
        "clarify": ("大佛在哪里和半日路线怎么安排", "大佛在哪里"),
    }[decision]
    result = gate.decide(*candidate)
    assert result.decision == decision


@pytest.mark.parametrize("field", ["poi_id", "target_id", "queried_date"])
def test_guidematch_structured_mismatch_rejects_and_one_sided_scope_clarifies(field):
    gate = GuideMatch()
    left = GuideMatchScope(**{field: "a"})
    right = GuideMatchScope(**{field: "b"})
    missing = GuideMatchScope()
    assert gate.decide("问题", "问题", query_scope=left, candidate_scope=right).decision == "distinct"
    assert gate.decide("问题", "问题", query_scope=left, candidate_scope=missing).decision == "clarify"


def test_guidematch_date_conflict_is_not_silent_reuse():
    gate = GuideMatch()
    assert gate.decide("今天几点开门", "明天几点开门").decision == "distinct"
    assert gate.decide("今天开放吗", "今天开门吗").decision == "reuse"


def test_guideloop_high_confidence_reuses_only_same_scope():
    result = GuideLoop().evaluate_faq(
        "灵山大佛在哪里",
        FAQMatchResult(
            is_hit=True,
            level="exact",
            entry=FAQEntry("location", "景点位置", ["灵山大佛在哪里"], "灵山大佛位于景区核心区。", ["官方资料"]),
            matched_alias="灵山大佛在哪里",
        ),
        audience="adult",
        query_scope=GuideMatchScope(poi_id="13", audience="adult"),
        candidate_scope=GuideMatchScope(poi_id="13", audience="adult"),
    )
    assert result.action == "reuse"
    assert result.guide_match is not None
    assert result.guide_match.decision == "reuse"


def test_guideloop_cross_scope_is_not_reused():
    result = GuideLoop().evaluate_faq(
        "灵山大佛在哪里",
        FAQMatchResult(
            is_hit=True,
            level="exact",
            entry=FAQEntry("location", "景点位置", ["灵山大佛在哪里"], "答案", ["来源"]),
            matched_alias="灵山大佛在哪里",
        ),
        audience="adult",
        query_scope=GuideMatchScope(poi_id="13"),
        candidate_scope=GuideMatchScope(poi_id="15"),
    )
    assert result.action == "fallback_rag"
    assert result.guide_match.decision == "distinct"


def test_guideloop_missing_scope_or_target_requires_clarification():
    unknown_scope = GuideLoop().evaluate_faq(
        "大佛在哪里呢",
        FAQMatchResult(
            is_hit=True,
            level="fuzzy",
            entry=FAQEntry("location", "景点位置", ["灵山大佛在哪里"], "答案", ["来源"]),
            matched_alias="灵山大佛在哪里",
        ),
        audience="adult",
    )
    missing_target = GuideLoop().evaluate_faq(
        "灵山大佛在哪里",
        FAQMatchResult(
            is_hit=True,
            level="exact",
            entry=FAQEntry("location", "景点位置", ["灵山大佛在哪里"], "答案", ["来源"]),
            matched_alias="灵山大佛在哪里",
        ),
        audience="adult",
        query_scope=GuideMatchScope(poi_id="13", target_id="location"),
        candidate_scope=GuideMatchScope(poi_id="13"),
    )
    assert unknown_scope.action == "clarify"
    assert missing_target.action == "clarify"
