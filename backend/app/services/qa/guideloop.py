"""GuideLoop runtime coordinator.

GuideLoop turns a candidate answer into an explicit runtime decision.  It
keeps the visitor path simple: reuse an approved FAQ only when GuideMatch
allows it, preserve FAQ evidence for audience-specific rewriting, and fall
back to RAG when the candidate is not safe.  The class is deliberately free of
database state so it can be used in the existing per-request pipeline and
cannot outlive a knowledge-version check.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.services.qa.faq_matcher import FAQMatchResult
from app.services.qa.guidematch import GuideMatch, GuideMatchDecision, GuideMatchScope


GuideLoopAction = Literal["reuse", "style_with_evidence", "fallback_rag", "clarify"]


@dataclass(frozen=True, slots=True)
class GuideLoopDecision:
    action: GuideLoopAction
    reason: str
    match_level: str = "none"
    guide_match: GuideMatchDecision | None = None

    def to_event_data(self) -> dict:
        data = {
            "name": "GuideLoop",
            "action": self.action,
            "reason": self.reason,
            "match_level": self.match_level,
        }
        if self.guide_match is not None:
            data["guide_match"] = {
                "name": "GuideMatch",
                "decision": self.guide_match.decision,
                "reason": self.guide_match.reason,
                "score": round(self.guide_match.score, 4),
                "unsafe_reuse": self.guide_match.unsafe_reuse,
            }
        return data


class GuideLoop:
    """Coordinate safe answer reuse and deterministic fallback decisions."""

    def __init__(self, guide_match: GuideMatch | None = None) -> None:
        self.guide_match = guide_match or GuideMatch()

    def evaluate_faq(
        self,
        query: str,
        result: FAQMatchResult,
        *,
        audience: str,
        query_scope: GuideMatchScope | None = None,
        candidate_scope: GuideMatchScope | None = None,
    ) -> GuideLoopDecision:
        if not result.is_hit or result.entry is None:
            return GuideLoopDecision("fallback_rag", "no_faq_candidate")
        if not result.answer.strip() or not result.sources:
            return GuideLoopDecision("fallback_rag", "faq_candidate_has_no_answer_or_source", result.level)

        if result.level != "exact" and (query_scope is None or not query_scope.poi_id):
            return GuideLoopDecision("clarify", "nonexact_candidate_without_subject", result.level)

        candidate = result.matched_alias or (result.entry.aliases[0] if result.entry.aliases else result.answer)
        matched = self.guide_match.decide(
            query,
            candidate,
            query_scope=query_scope,
            candidate_scope=candidate_scope,
        )
        if matched.decision == "distinct":
            return GuideLoopDecision("fallback_rag", matched.reason, result.level, matched)
        if matched.decision == "clarify":
            return GuideLoopDecision("clarify", matched.reason, result.level, matched)
        if audience in {"child", "expert"}:
            return GuideLoopDecision("style_with_evidence", "audience_requires_evidence_rewrite", result.level, matched)
        return GuideLoopDecision("reuse", "approved_faq_reuse", result.level, matched)
