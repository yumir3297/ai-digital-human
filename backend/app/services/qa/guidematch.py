"""GuideMatch: a conservative decision layer for reusing guide answers.

GuideMatch is intentionally deterministic.  It is a safety gate between a
candidate matcher and a visitor-facing answer, rather than another answer
generator.  A low-confidence or out-of-scope candidate is rejected or sent to
the normal RAG/LLM path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Literal


GuideMatchLabel = Literal["reuse", "distinct", "clarify"]

_DATE_PATTERN = re.compile(r"(?:今天|明天|后天|昨天|前天|\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)")
_TIME_SENSITIVE_TERMS = (
    "今天",
    "明天",
    "后天",
    "昨天",
    "现在",
    "当前",
    "几点",
    "什么时候",
    "开放",
    "开门",
    "停止参观",
    "演出",
    "活动",
)
_COMPLEX_TERMS = (
    "路线",
    "行程",
    "规划",
    "怎么逛",
    "带老人",
    "带孩子",
    "亲子",
    "半日",
    "一日游",
)


@dataclass(frozen=True, slots=True)
class GuideMatchScope:
    """Structured conditions that must agree before an answer is reused."""

    poi_id: str | None = None
    target_id: str | None = None
    queried_date: str | None = None
    audience: str | None = None
    knowledge_epoch: int | None = None


@dataclass(frozen=True, slots=True)
class GuideMatchDecision:
    decision: GuideMatchLabel
    reason: str
    score: float
    unsafe_reuse: bool = False

    @property
    def reusable(self) -> bool:
        return self.decision == "reuse"


class GuideMatch:
    """Decide whether a candidate guide answer may be reused safely.

    ``reuse`` requires either an exact normalized question or a sufficiently
    strong candidate score.  Time-sensitive questions with missing or
    conflicting dates are never silently reused.  Structured scope conflicts
    are rejected before text similarity is considered.
    """

    def __init__(self, *, reuse_threshold: float = 0.72, clarify_threshold: float = 0.56) -> None:
        if not 0.0 <= clarify_threshold <= reuse_threshold <= 1.0:
            raise ValueError("GuideMatch thresholds must satisfy 0 <= clarify <= reuse <= 1")
        self.reuse_threshold = reuse_threshold
        self.clarify_threshold = clarify_threshold

    def decide(
        self,
        query: str,
        candidate: str,
        *,
        score: float | None = None,
        query_scope: GuideMatchScope | None = None,
        candidate_scope: GuideMatchScope | None = None,
    ) -> GuideMatchDecision:
        query_text = self._normalize(query)
        candidate_text = self._normalize(candidate)
        if not query_text or not candidate_text:
            return GuideMatchDecision("clarify", "empty_question_or_candidate", 0.0)

        scope_decision = self._compare_scope(query_scope, candidate_scope)
        if scope_decision is not None:
            return scope_decision

        query_dates = self._dates(query_text)
        candidate_dates = self._dates(candidate_text)
        if self._time_sensitive(query_text, candidate_text):
            if query_dates and candidate_dates and query_dates != candidate_dates:
                return GuideMatchDecision("distinct", "date_conflict", 0.0, unsafe_reuse=True)
            if bool(query_dates) != bool(candidate_dates):
                return GuideMatchDecision("clarify", "missing_date", 0.0, unsafe_reuse=True)

        if query_text == candidate_text:
            return GuideMatchDecision("reuse", "exact_normalized_match", 1.0)

        similarity = self._score(query_text, candidate_text, score)
        if any(term in query_text for term in _COMPLEX_TERMS):
            return GuideMatchDecision("clarify", "complex_query_requires_full_planning", similarity, unsafe_reuse=True)
        if similarity >= self.reuse_threshold:
            return GuideMatchDecision("reuse", "same_scope_high_similarity", similarity)
        if similarity >= self.clarify_threshold:
            return GuideMatchDecision("clarify", "similar_but_not_safe_to_reuse", similarity, unsafe_reuse=True)
        return GuideMatchDecision("distinct", "below_reuse_threshold", similarity)

    @staticmethod
    def _normalize(value: str | None) -> str:
        return "".join((value or "").strip().casefold().split())

    @staticmethod
    def _dates(value: str) -> set[str]:
        return set(_DATE_PATTERN.findall(value))

    @staticmethod
    def _time_sensitive(*values: str) -> bool:
        return any(term in value for value in values for term in _TIME_SENSITIVE_TERMS)

    def _score(self, query: str, candidate: str, supplied: float | None) -> float:
        if supplied is not None:
            if not 0.0 <= supplied <= 1.0:
                raise ValueError("GuideMatch score must be between 0 and 1")
            return supplied
        return SequenceMatcher(None, query, candidate).ratio()

    @staticmethod
    def _compare_scope(
        query_scope: GuideMatchScope | None,
        candidate_scope: GuideMatchScope | None,
    ) -> GuideMatchDecision | None:
        if query_scope is None or candidate_scope is None:
            return None
        for field in ("poi_id", "target_id"):
            left = getattr(query_scope, field)
            right = getattr(candidate_scope, field)
            if left and right and left != right:
                return GuideMatchDecision("distinct", f"{field}_conflict", 0.0, unsafe_reuse=True)
            if bool(left) != bool(right):
                return GuideMatchDecision("clarify", f"{field}_missing", 0.0, unsafe_reuse=True)
        left_date = query_scope.queried_date
        right_date = candidate_scope.queried_date
        if left_date and right_date and left_date != right_date:
            return GuideMatchDecision("distinct", "queried_date_conflict", 0.0, unsafe_reuse=True)
        if bool(left_date) != bool(right_date):
            return GuideMatchDecision("clarify", "queried_date_missing", 0.0, unsafe_reuse=True)
        if query_scope.audience and candidate_scope.audience and query_scope.audience != candidate_scope.audience:
            return GuideMatchDecision("distinct", "audience_conflict", 0.0, unsafe_reuse=True)
        if (
            query_scope.knowledge_epoch is not None
            and candidate_scope.knowledge_epoch is not None
            and query_scope.knowledge_epoch != candidate_scope.knowledge_epoch
        ):
            return GuideMatchDecision("distinct", "knowledge_epoch_conflict", 0.0, unsafe_reuse=True)
        return None
