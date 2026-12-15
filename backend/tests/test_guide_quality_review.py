import pytest
from pydantic import ValidationError

from app.services.qa.guide_quality_review import TurnReview, claim_summary, validate_review_against_run


def review(claims):
    return TurnReview(case_id="wall-short", run_id="run-1", reviewer_id="reviewer-1", answer="回答",
                      claims=claims, topic="pass", directness="pass", ordering="pass",
                      repetition="not_applicable", interaction="not_applicable", notes="人工审阅")


def test_claim_metrics_do_not_hide_uncertainty_or_empty_answers():
    assert claim_summary(review([]))["support_rate"] is None
    result = claim_summary(review([
        {"claim": "一", "verdict": "supported", "evidence_refs": ["entry=1/revision=r/chunk=c"], "rationale": "直接支持"},
        {"claim": "二", "verdict": "unsupported", "rationale": "资料明确相反"},
        {"claim": "三", "verdict": "uncertain", "rationale": "资料不足"},
    ]))
    assert result == {"total": 3, "supported": 1, "unsupported": 1, "uncertain": 1,
                      "support_rate": 1 / 3, "unsupported_rate": 1 / 3}


def test_supported_claim_requires_nonblank_evidence_and_reason():
    for claim in [
        {"claim": "一", "verdict": "supported", "rationale": "依据"},
        {"claim": "一", "verdict": "supported", "evidence_refs": [" "], "rationale": "依据"},
        {"claim": "一", "verdict": "uncertain", "rationale": " "},
    ]:
        with pytest.raises(ValidationError):
            review([claim])


def test_review_is_bound_to_run_case_turn_and_answer():
    record = review([]).model_copy(update={"turn": 2, "answer": "第二轮回答"})
    run = {"run_id": "run-1", "results": [
        {"case_id": "wall-short", "turn": 1, "events": [{"type": "text", "data": {"text": "第一轮", "is_complete": True}}]},
        {"case_id": "wall-short", "turn": 2, "events": [{"type": "text_chunk", "data": {"token": "第二轮"}}, {"type": "text_chunk", "data": {"token": "回答"}}]},
    ]}
    assert validate_review_against_run(record, run) == []
    assert "run_id mismatch" in validate_review_against_run(record.model_copy(update={"run_id": "other"}), run)
    assert "review answer mismatch" in validate_review_against_run(record.model_copy(update={"turn": 1}), run)
    assert "review turn not uniquely found" in validate_review_against_run(record.model_copy(update={"turn": 3}), run)
    run["results"].append(run["results"][1])
    assert "review turn not uniquely found" in validate_review_against_run(record, run)
