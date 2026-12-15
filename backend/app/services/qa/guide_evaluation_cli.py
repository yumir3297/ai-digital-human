"""Explicit offline snapshot evaluation: python -m app.services.qa.guide_evaluation_cli."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.services.qa.guide_evaluation_isolated import build_isolated_evaluation_pipeline
from app.services.qa.guide_evaluation_runner import EvaluationCase
from app.services.qa.guide_evaluation_snapshot import EvidenceReference
from app.services.qa.guide_evaluation_workflow import attach_human_reviews, evaluate_published_cases
from app.services.qa.guide_quality_review import TurnReview


def _read(path: str):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write_new(path: str, value) -> None:
    # Refuse overwriting or following an existing symlink; only owner can read.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


async def _run(args, output_stream):
    settings = Settings()
    if settings.llm_provider != "stub" and not args.allow_external_model:
        raise ValueError("external model requires --allow-external-model and authorization")
    cases = [EvaluationCase.model_validate(item) for item in _read(args.cases)]
    references = [EvidenceReference.model_validate(item) for item in _read(args.references)]
    engine = create_async_engine(settings.database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            async with httpx.AsyncClient() as client:
                result = await evaluate_published_cases(session, references=references, captured_at=datetime.now(UTC),
                    cases=cases, run_id=args.run_id, model_label=args.model_label,
                    pipeline_factory=lambda snapshots: build_isolated_evaluation_pipeline(snapshots, settings=settings, client=client))
        json.dump(result, output_stream, ensure_ascii=False, indent=2)
        output_stream.write("\n")
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description="Controlled snapshot-only guide evaluation; never run against unauthorized data.")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--references", required=True, help="JSON array of entry_id/revision_id/chunk_id")
    run.add_argument("--cases", required=True, help="JSON array of EvaluationCase objects")
    run.add_argument("--run-id", required=True)
    run.add_argument("--model-label", required=True)
    run.add_argument("--output", required=True, help="New private output file; never overwritten")
    run.add_argument("--allow-external-model", action="store_true", help="Confirm authorization to send evidence to configured provider")
    review = sub.add_parser("attach-reviews")
    review.add_argument("--run", required=True)
    review.add_argument("--reviews", required=True, help="JSON array of human TurnReview objects")
    review.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.command == "run":
        # Reserve before any database access or external request. A failed run
        # can leave an empty/partial file, which must not be treated as a result.
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output_stream:
            asyncio.run(_run(args, output_stream))
    else:
        _write_new(args.output, attach_human_reviews(_read(args.run), [TurnReview.model_validate(item) for item in _read(args.reviews)]))


if __name__ == "__main__":
    main()
