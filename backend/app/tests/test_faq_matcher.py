from pathlib import Path

from app.services.qa.faq_matcher import FAQEntry, FAQMatcher


def test_faq_matcher_exact() -> None:
    matcher = FAQMatcher()
    matcher.load_from_file(Path(__file__).resolve().parents[3] / "data" / "processed" / "faq_entries.json")

    result = matcher.match("灵山大佛有多高")

    assert result.is_hit is True
    assert result.level == "exact"
    assert "88" in result.answer


def test_nonexact_candidates_stay_within_entity_and_intent() -> None:
    matcher = FAQMatcher()
    matcher.load_from_file(Path(__file__).resolve().parents[3] / "data" / "processed" / "faq_entries.json")
    for query in ("灵山大佛开放时间", "大佛开放时间", "灵山大佛和梵宫在哪里", "灵山大佛多高和开放时间"):
        assert matcher.match_fuzzy(query) is None, query
        assert not matcher.match(query).is_hit, query

    result = matcher.match("灵山大佛建筑参数是多少")
    assert result.level == "fuzzy"
    assert result.entry.id == "faq_spot_043"


def test_generic_alias_cannot_capture_unsupported_questions() -> None:
    matcher = FAQMatcher()
    matcher.add([FAQEntry("place", "general", ["在哪里"], "景区位置", [])])
    for query in ("厕所在哪里", "卫生间在哪里", "厕所问题"):
        assert not matcher.match(query).is_hit
        assert matcher.match_fuzzy(query) is None
