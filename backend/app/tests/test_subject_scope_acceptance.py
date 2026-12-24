"""Metrics must not treat topical sources or a citation marker as supported facts."""

from app.tests.subject_scope_acceptance import score_one, summarize


def test_no_answer_with_sources_and_citations_fails_both_suppression_stages():
    case = {"id": "n", "kind": "no-answer", "relevant": []}
    result = score_one(case, ["topic"], ["topic"], "主题相关但不回答问题。[证据1]", {"completion": "complete"})
    assert result["retrieval_recall"] is None
    assert result["evidence_support"] == []
    assert result["irrelevant_sources"] == 1
    assert result["cited"] == ["topic"]
    assert result["final_source_suppressed"] is False
    assert result["final_citation_suppressed"] is False


def test_invalid_citation_number_is_not_mapped_to_last_source():
    case = {"id": "a", "kind": "answerable", "relevant": ["right"]}
    result = score_one(case, ["right"], ["right"], "[证据0] [证据2]", {"completion": "complete"})
    assert result["cited"] == [None, None]
    assert result["citation_ids_valid"] is False


def test_ambiguous_clarification_requires_no_sources_and_no_citations():
    case = {"id": "amb", "kind": "ambiguous", "relevant": ["left", "right"]}
    clear = score_one(case, [], [], "请确认要问哪个景区。", {"completion": "complete"})
    cited = score_one(case, ["left"], ["left"], "请确认哪个景区。[证据1]", {"completion": "complete"})
    assert clear["ambiguous_clarification"] is True
    assert cited["ambiguous_clarification"] is False
    report = summarize([clear, cited])
    assert (report["stage_4_ambiguous_clarification"], report["stage_4_ambiguous_denominator"]) == (1, 2)
