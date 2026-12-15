"""Human-review records for narration evaluation; no automatic fact checking."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimAssessment(StrictRecord):
    claim: str = Field(min_length=1)
    verdict: Literal["supported", "unsupported", "uncertain"]
    evidence_refs: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1)

    @model_validator(mode="after")
    def require_evidence_for_support(self):
        if not self.claim.strip() or not self.rationale.strip():
            raise ValueError("claim and rationale cannot be blank")
        if any(not ref.strip() for ref in self.evidence_refs):
            raise ValueError("evidence references cannot be blank")
        if self.verdict == "supported" and not self.evidence_refs:
            raise ValueError("supported claims require evidence references")
        return self


class TurnReview(StrictRecord):
    case_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    turn: int = Field(default=1, gt=0)
    reviewer_id: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    claims: list[ClaimAssessment]
    topic: Literal["pass", "fail", "not_applicable"]
    directness: Literal["pass", "fail", "not_applicable"]
    ordering: Literal["pass", "fail", "not_applicable"]
    repetition: Literal["pass", "fail", "not_applicable"]
    interaction: Literal["pass", "fail", "not_applicable"]
    notes: str = Field(min_length=1)

    @model_validator(mode="after")
    def reject_blank_metadata(self):
        if any(not text.strip() for text in (self.case_id, self.run_id, self.reviewer_id, self.answer, self.notes)):
            raise ValueError("review metadata cannot be blank")
        return self


def claim_summary(review: TurnReview) -> dict:
    """Report all claims, with uncertain included in the denominator.

    None (not 100%) means no factual claims were identified. Reviewers must
    agree how to split claims; do not aggregate independent reviews as cases.
    """
    total = len(review.claims)
    supported = sum(c.verdict == "supported" for c in review.claims)
    unsupported = sum(c.verdict == "unsupported" for c in review.claims)
    uncertain = total - supported - unsupported
    return {
        "total": total, "supported": supported, "unsupported": unsupported, "uncertain": uncertain,
        "support_rate": supported / total if total else None,
        "unsupported_rate": unsupported / total if total else None,
    }


def validate_review_against_run(review: TurnReview, run: dict) -> list[str]:
    """Detect attribution mistakes; this does not authenticate or score a review."""
    errors = []
    if review.run_id != run.get("run_id"):
        errors.append("run_id mismatch")
    rows = [row for row in run.get("results", [])
            if row.get("case_id") == review.case_id and row.get("turn") == review.turn]
    if len(rows) != 1:
        return errors + ["review turn not uniquely found"]
    events = rows[0].get("events", [])
    complete_texts = [e.get("data", {}).get("text") for e in events
                      if e.get("type") == "text" and e.get("data", {}).get("is_complete") is True]
    chunks = [e.get("data", {}).get("token") for e in events if e.get("type") == "text_chunk"]
    if len(complete_texts) == 1 and isinstance(complete_texts[0], str):
        answer = complete_texts[0]
    elif not complete_texts and chunks and all(isinstance(chunk, str) for chunk in chunks):
        answer = "".join(chunks)
    else:
        return errors + ["answer unavailable or ambiguous"]
    if answer != review.answer:
        errors.append("review answer mismatch")
    return errors
