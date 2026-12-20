from pathlib import Path

from app.services.qa.faq_matcher import FAQMatcher


def test_faq_matcher_exact() -> None:
    matcher = FAQMatcher()
    matcher.load_from_file(Path(__file__).resolve().parents[3] / "data" / "processed" / "faq_entries.json")

    result = matcher.match("灵山大佛有多高")

    assert result.is_hit is True
    assert result.level == "exact"
    assert "88" in result.answer


def _loaded_matcher() -> FAQMatcher:
    matcher = FAQMatcher()
    matcher.load_from_file(Path(__file__).resolve().parents[3] / "data" / "processed" / "faq_entries.json")
    return matcher


def test_fuzzy_match_cannot_cross_entity_or_intent_gate() -> None:
    matcher = _loaded_matcher()

    # These used to fuzzy-hit 大照壁/佛足坛 opening entries.
    assert matcher.match("灵山大佛开放时间").is_hit is False
    assert matcher.match("大佛开放时间").is_hit is False
    assert matcher.match_fuzzy("灵山大佛开放时间") is None


def test_fuzzy_match_rejects_unsupported_domain_questions() -> None:
    matcher = _loaded_matcher()

    for query in ("厕所在哪里", "厕所问题", "卫生间在哪里"):
        result = matcher.match(query)
        assert result.is_hit is False, query
        assert result.level == "none"
        assert matcher.match_fuzzy(query) is None


def test_gated_fuzzy_match_still_allows_small_typos_within_same_entry() -> None:
    matcher = _loaded_matcher()

    result = matcher.match("灵山大佛建筑参数是多少")

    assert result.is_hit is True
    assert result.level == "fuzzy"
    assert result.entry is not None
    assert result.entry.id == "faq_spot_043"


def test_complex_multi_requirement_questions_bypass_faq_gate() -> None:
    matcher = _loaded_matcher()

    queries = (
        "请详细介绍灵山梵宫的建筑特色、主要看点和参观顺序",
        "灵山大佛多高和开放时间",
        "带老人游灵山大佛怎么安排半天时间",
    )
    for query in queries:
        decision = matcher.semantic_gate.decide(query)
        assert decision.allowed is False, query
        assert decision.reason in {"complex_query", "multi_intent_query"}, query
        assert matcher.match(query).is_hit is False, query
