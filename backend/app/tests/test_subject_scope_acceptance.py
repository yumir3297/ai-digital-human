"""Metrics must not treat topical sources or a citation marker as supported facts."""

from app.tests.subject_scope_acceptance import score_one, source_before_answer, summarize
from app.services.qa.stream_events import StreamEvent


def test_no_answer_with_sources_and_citations_fails_both_suppression_stages():
    case = {"id": "n", "kind": "no-answer", "relevant": []}
    result = score_one(case, ["topic"], ["topic"], "主题相关但不回答问题。[证据1]", {"completion": "complete"})
    assert result["retrieval_recall"] is None
    assert result["evidence_support"] == []
    assert result["irrelevant_sources"] == 1
    assert result["source_precision"] == 0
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


def test_source_event_must_precede_the_first_chunk_or_audio():
    source = StreamEvent(type="sources", data={"docs": []})
    token = StreamEvent(type="text_chunk", data={"token": "a"})
    audio = StreamEvent(type="audio", data={})
    assert source_before_answer([source, token, audio])
    assert not source_before_answer([token, source])
    assert not source_before_answer([audio, source])


def test_stream_and_final_alignment_report_mismatch_and_negative_warnings():
    case = {"id": "n", "kind": "no-answer", "relevant": []}
    result = score_one(case, ["topic"], ["topic"], "[证据1]", {"completion": "complete"}, chunks="different")
    result["sources_before_answer"] = True
    assert not result["stream_final_aligned"]
    summary = summarize([result])
    assert "no_answer_final_citations_not_suppressed" in summary["warnings"]
    assert "text_chunks_differ_from_final_answer" in summary["warnings"]


def test_gold_source_coverage_does_not_imply_query_evidence_precision():
    case = {"id": "a", "kind": "answerable", "relevant": ["right"]}
    result = score_one(case, ["right", "unrelated"], ["right", "unrelated"],
                       "资料如下：[证据1] [证据2]", {"completion": "complete"})
    result["sources_before_answer"] = True
    assert result["retrieval_recall"] == 1
    assert result["evidence_support"] == ["right"]
    assert result["source_precision"] == 0.5
    assert result["cited_gold_only"] is False
    assert summarize([result])["stage_2_answerable_sources_gold_only"] == 0
