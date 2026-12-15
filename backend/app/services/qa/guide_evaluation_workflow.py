"""Explicit offline evaluation orchestration; never constructs a production pipeline."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.qa.guide_evaluation_prompt_observer import EvaluationPromptObserver
from app.services.qa.guide_evaluation_runner import EvaluationCase, run_fixed_cases
from app.services.qa.guide_evaluation_snapshot import EvidenceReference, snapshot_published_evidence
from app.services.qa.guide_quality_review import TurnReview, validate_review_against_run


async def evaluate_published_cases(
    session: AsyncSession, *, references: list[EvidenceReference], captured_at: datetime,
    cases: list[EvaluationCase], run_id: str, model_label: str,
    pipeline_factory: Callable,
) -> dict:
    """Capture published data then run an explicitly supplied isolated pipeline.

    Factory receives snapshots and must return (pipeline, prompt_observer or
    None). It owns configuration, resource lifecycle and side-effect isolation.
    Published status is not review, and the pipeline is not forced to use the
    snapshots. The caller must authorize external disclosure and compare input.
    """
    snapshots = await snapshot_published_evidence(session, references, captured_at=captured_at)
    pipeline, observer = pipeline_factory(snapshots)
    if observer is not None and not isinstance(observer, EvaluationPromptObserver):
        raise TypeError("invalid evaluation observer")
    return await run_fixed_cases(pipeline, cases, run_id=run_id, model_label=model_label,
                                 snapshots=snapshots, prompt_observer=observer)


def attach_human_reviews(run: dict, reviews: list[TurnReview]) -> dict:
    """Attach externally performed reviews only after run/turn/answer checks.

    A failed attachment changes neither the input run nor the review list.
    This validates attribution, not reviewer identity or factual entailment.
    """
    seen = set()
    for review in reviews:
        key = (review.case_id, review.turn, review.reviewer_id)
        if key in seen:
            raise ValueError("duplicate review for reviewer and turn")
        seen.add(key)
        errors = validate_review_against_run(review, run)
        if errors:
            raise ValueError("invalid review attribution: " + ", ".join(errors))
    return {**run, "human_reviews": [review.model_dump(mode="json") for review in reviews]}
