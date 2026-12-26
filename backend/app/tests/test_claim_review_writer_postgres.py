"""Non-frozen synthetic concurrent reviewer tests, opt-in disposable PostgreSQL."""

import asyncio
import hashlib
import json
import os
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import (
    ClaimReview, DocumentBlock, KnowledgeRevision, RevisionEvidence, SourceDocument, SourceDocumentVersion,
)
from app.services.knowledge.claim_review import ClaimReviewRequest, record_claim_review, visible_claim_reviews


TEXT = "海岭平台周二09点开放。"
KEY = "synthetic-reviewer-only-not-for-production-7d8e58"


def _request(entry_id, revision_id, block_id):
    return ClaimReviewRequest(revision_id=revision_id, subject_entry_id=entry_id,
                              attribute="opening_time", value="09:00", conditions={"day": "tuesday"},
                              document_block_id=block_id, quote=TEXT, decision="approved")


def _url():
    raw = os.getenv("GUIDE_TEST_POSTGRES_URL")
    if not raw:
        pytest.skip("requires disposable local PostgreSQL")
    url = make_url(raw)
    assert url.drivername == "postgresql+asyncpg"
    assert (url.database or "").startswith("guide_test_")
    assert not url.host and url.query.get("host", "").startswith("/tmp/")
    return url


def _settings():
    return Settings(claim_review_reviewer_key_sha256_json=json.dumps({
        "reviewer-1": hashlib.sha256(KEY.encode()).hexdigest(),
    }))


async def _seed(sessions):
    digest = hashlib.sha256(TEXT.encode()).hexdigest()
    source_id, version_id, revision_id, block_id, evidence_id = (str(uuid4()) for _ in range(5))
    async with sessions() as session:
        entry = KnowledgeEntry(title="海岭", category="景点信息", content=TEXT, source="合成")
        session.add(entry)
        await session.flush()
        session.add(SourceDocument(id=source_id, name="合成"))
        await session.flush()
        session.add(SourceDocumentVersion(id=version_id, document_id=source_id,
                                          sha256=digest, storage_path="synthetic", original_filename="synthetic.txt",
                                          mime_type="text/plain"))
        await session.flush()
        session.add(KnowledgeRevision(id=revision_id, knowledge_entry_id=entry.id, title="海岭",
                                      category="景点信息", content=TEXT, source="合成",
                                      source_document_version_id=version_id, content_hash=digest))
        session.add(DocumentBlock(id=block_id, document_version_id=version_id,
                                  block_index=0, content=TEXT, content_hash=digest))
        await session.flush()
        session.add(RevisionEvidence(id=evidence_id, revision_id=revision_id,
                                     document_block_id=block_id, quote=TEXT))
        entry.draft_revision_id = revision_id
        await session.commit()
        return entry.id, revision_id, block_id


@pytest.mark.skipif(not os.getenv("GUIDE_TEST_POSTGRES_URL"), reason="requires disposable local PostgreSQL")
def test_reviewer_is_separate_from_admin_and_writer_uses_current_draft():
    async def scenario():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            entry_id, revision_id, block_id = await _seed(sessions)
            request = _request(entry_id, revision_id, block_id)
            async with sessions() as session:
                for reviewer, key in (("reviewer-1", "wrong"), ("reviewer-1", "x" * 32),
                                      ("unregistered", KEY)):
                    with pytest.raises(PermissionError):
                        await record_claim_review(session, _settings(), reviewer_id=reviewer,
                                                  reviewer_key=key, request=request, confirmed_by_human=True)
                with pytest.raises(ValueError, match="confirmation"):
                    await record_claim_review(session, _settings(), reviewer_id="reviewer-1",
                                              reviewer_key=KEY, request=request, confirmed_by_human=False)
                assert await session.scalar(select(ClaimReview.id).where(ClaimReview.revision_id == revision_id)) is None
                await session.rollback()
            async with sessions() as session:
                receipt_id = await record_claim_review(session, _settings(), reviewer_id="reviewer-1",
                                                       reviewer_key=KEY, request=request, confirmed_by_human=True)
                assert (await session.get(ClaimReview, receipt_id)).reviewer_id == "reviewer-1"
            async with sessions() as session:
                assert await visible_claim_reviews(session, revision_id=revision_id) == []
                await session.rollback()
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("GUIDE_TEST_POSTGRES_URL"), reason="requires disposable local PostgreSQL")
def test_draft_change_waits_for_reviewer_lock_then_fails_closed():
    async def scenario():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            entry_id, revision_id, block_id = await _seed(sessions)
            async with sessions() as holder, sessions() as reviewer:
                await holder.execute(update(KnowledgeEntry).where(KnowledgeEntry.id == entry_id).values(draft_revision_id=None))
                task = asyncio.create_task(record_claim_review(reviewer, _settings(), reviewer_id="reviewer-1",
                                                                reviewer_key=KEY, request=_request(entry_id, revision_id, block_id), confirmed_by_human=True))
                try:
                    # A held row lock prevents the review from verifying stale draft state.
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(asyncio.shield(task), .15)
                    await holder.commit()
                    with pytest.raises(ValueError, match="draft"):
                        await asyncio.wait_for(task, 3)
                finally:
                    if not task.done():
                        await holder.rollback()
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
            async with sessions() as session:
                assert await session.scalar(select(ClaimReview.id).where(ClaimReview.revision_id == revision_id)) is None
                await session.rollback()
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.skipif(not os.getenv("GUIDE_TEST_POSTGRES_URL"), reason="requires disposable local PostgreSQL")
def test_source_change_waits_for_reviewer_lock_then_fails_closed():
    async def scenario():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            entry_id, revision_id, block_id = await _seed(sessions)
            async with sessions() as holder, sessions() as reviewer:
                # Changed text and its matching hash must not pass the old quote check.
                changed = "海岭平台暂不开放。"
                await holder.execute(update(DocumentBlock).where(DocumentBlock.id == block_id).values(
                    content=changed, content_hash=hashlib.sha256(changed.encode()).hexdigest()))
                task = asyncio.create_task(record_claim_review(reviewer, _settings(), reviewer_id="reviewer-1",
                                                                reviewer_key=KEY, request=_request(entry_id, revision_id, block_id),
                                                                confirmed_by_human=True))
                try:
                    with pytest.raises(asyncio.TimeoutError):
                        await asyncio.wait_for(asyncio.shield(task), .15)
                    await holder.commit()
                    with pytest.raises(ValueError, match="source snapshot"):
                        await asyncio.wait_for(task, 3)
                finally:
                    if not task.done():
                        await holder.rollback()
                        task.cancel()
                        await asyncio.gather(task, return_exceptions=True)
            async with sessions() as session:
                assert await session.scalar(select(ClaimReview.id).where(ClaimReview.revision_id == revision_id)) is None
                await session.rollback()
        finally:
            await engine.dispose()
    asyncio.run(scenario())
