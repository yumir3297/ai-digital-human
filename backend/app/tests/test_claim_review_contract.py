"""Non-frozen synthetic cases: audit identity and publication validity, not entailment.

Review assertions are supplied by a human; these tests must never turn a
literal quote into an automatic assertion that the quoted text proves a claim.
"""

import asyncio
from hashlib import sha256

import pytest

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import (
    DocumentBlock, KnowledgeRevision, RevisionEvidence, SourceDocument, SourceDocumentVersion,
)
from app.models.knowledge_workspace import RevisionSubjectLink
from app.core.config import Settings
from app.services.knowledge.claim_review import (
    ClaimReviewRequest, _record_claim_review_in_transaction as record_claim_review, visible_claim_reviews,
    visible_fact_reviews,
)
from app.services.knowledge.claim_review import record_claim_review as authenticated_claim_review
from app.services.knowledge.workspace import KnowledgeWorkspaceService
from app.services.qa.reviewed_fact_evidence import ReviewedFactNeed
from app.services.rag.base import RetrievedDocument
from app.tests.async_db import open_test_session


TEXT = "云岬古道观景平台周六10点开放。"


def request(*, attribute="opening_time", conditions=None, quote=TEXT, decision="approved", value="10:00"):
    return ClaimReviewRequest(
        revision_id="rev-old", subject_entry_id=71, attribute=attribute,
        value=value, conditions=conditions or {"day": "saturday"},
        document_block_id="block-1", quote=quote, decision=decision,
    )


async def setup():
    engine, session = await open_test_session()
    entry = KnowledgeEntry(id=71, title="云岬古道", category="景点信息", content=TEXT, source="合成公示")
    session.add(entry)
    await session.flush()
    source = SourceDocument(id="source-1", name="合成公示")
    session.add(source)
    await session.flush()
    version = SourceDocumentVersion(id="document-1", document_id=source.id,
                                    sha256=sha256(TEXT.encode()).hexdigest(), storage_path="synthetic",
                                    original_filename="synthetic.txt", mime_type="text/plain")
    session.add(version)
    await session.flush()
    block = DocumentBlock(id="block-1", document_version_id=version.id, block_index=0,
                          content=TEXT, content_hash=sha256(TEXT.encode()).hexdigest())
    revision = KnowledgeRevision(id="rev-old", knowledge_entry_id=71, title=entry.title,
                                 category=entry.category, content=TEXT, source=entry.source,
                                 source_document_version_id=version.id,
                                 content_hash=sha256(TEXT.encode()).hexdigest())
    session.add_all([block, revision])
    await session.flush()
    session.add(RevisionEvidence(id="link-1", revision_id="rev-old", document_block_id="block-1", quote=TEXT))
    await session.commit()
    return engine, session, entry, block


def test_only_explicit_reviewed_current_revision_can_be_read():
    async def scenario():
        engine, session, entry, _ = await setup()
        try:
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
            entry.draft_revision_id = "rev-old"
            await session.commit()
            await record_claim_review(session, reviewer_id="local-reviewer-1", request=request(),
                                      confirmed_by_human=True)
            assert await visible_claim_reviews(session, revision_id="rev-old") == []  # not published yet
            entry.draft_revision_id = None
            entry.published_revision_id = "rev-old"
            await session.commit()
            claims = await visible_claim_reviews(session, revision_id="rev-old")
            assert len(claims) == 1
            assert (claims[0].subject_entry_id, claims[0].attribute, claims[0].value,
                    claims[0].conditions_json, claims[0].reviewer_id, claims[0].quote) == (
                        71, "opening_time", "10:00", '{"day":"saturday"}', "local-reviewer-1", TEXT)

            entry.published_revision_id = None
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
            entry.published_revision_id = "rev-old"
            from datetime import datetime, timezone
            entry.withdrawn_at = datetime.now(timezone.utc)
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_unaudited_or_unanchored_claim_cannot_be_recorded_and_rejection_blocks_conflict():
    async def scenario():
        engine, session, entry, block = await setup()
        try:
            entry.draft_revision_id = "rev-old"
            await session.commit()
            for reviewer, human, item in (
                ("", True, request()),
                ("local-reviewer-1", False, request()),
                ("local-reviewer-1", True, request(quote="雨天也开放。")),
            ):
                with pytest.raises(ValueError):
                    await record_claim_review(session, reviewer_id=reviewer, request=item,
                                              confirmed_by_human=human)
                await session.rollback()
            # A string in the source does NOT prove this false rain claim. This
            # is an explicit human rejection, not an automatic fact checker.
            await record_claim_review(session, reviewer_id="local-reviewer-1",
                                      request=request(attribute="weather_closure", value="closed",
                                                      conditions={"weather": "rain"}, decision="rejected"),
                                      confirmed_by_human=True)
            await record_claim_review(session, reviewer_id="local-reviewer-2",
                                      request=request(attribute="weather_closure", value="closed",
                                                      conditions={"weather": "rain"}),
                                      confirmed_by_human=True)
            entry.draft_revision_id = None
            entry.published_revision_id = "rev-old"
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
            block.content = "来源内容已改变。"
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_review_requires_draft_and_conflicting_approved_values_are_not_visible():
    async def scenario():
        engine, session, entry, block = await setup()
        try:
            with pytest.raises(ValueError, match="draft"):
                await record_claim_review(session, reviewer_id="reviewer-1", request=request(),
                                          confirmed_by_human=True)
            await session.rollback()
            entry.draft_revision_id = "rev-old"
            await session.commit()
            with pytest.raises(ValueError, match="subject"):
                await record_claim_review(session, reviewer_id="reviewer-1",
                                          request=request().model_copy(update={"subject_entry_id": 72}),
                                          confirmed_by_human=True)
            await session.rollback()
            await record_claim_review(session, reviewer_id="reviewer-1", request=request(),
                                      confirmed_by_human=True)
            await record_claim_review(session, reviewer_id="reviewer-2",
                                      request=request(value="11:00"), confirmed_by_human=True)
            entry.published_revision_id = "rev-old"
            entry.draft_revision_id = None
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
            block.content_hash = "0" * 64
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_related_subject_review_does_not_survive_subject_revision_change():
    async def scenario():
        engine, session, entry, _ = await setup()
        try:
            subject = KnowledgeEntry(id=72, title="溪湾栈道", category="景点信息", content="初版", source="合成")
            session.add(subject)
            await session.flush()
            session.add_all([
                KnowledgeRevision(id="subject-v1", knowledge_entry_id=72, title=subject.title,
                                  category=subject.category, content="初版", source="合成"),
                KnowledgeRevision(id="subject-v2", knowledge_entry_id=72, title=subject.title,
                                  category=subject.category, content="新版", source="合成"),
                RevisionSubjectLink(id="relation-1", revision_id="rev-old", subject_entry_id=72),
            ])
            await session.flush()
            subject.published_revision_id = "subject-v1"
            entry.draft_revision_id = "rev-old"
            await session.commit()
            item = request().model_copy(update={"subject_entry_id": 72})
            await record_claim_review(session, reviewer_id="reviewer-1", request=item, confirmed_by_human=True)
            entry.published_revision_id = "rev-old"
            entry.draft_revision_id = None
            await session.commit()
            claims = await visible_claim_reviews(session, revision_id="rev-old")
            assert len(claims) == 1 and claims[0].subject_revision_id == "subject-v1"
            subject.published_revision_id = "subject-v2"
            await session.commit()
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize(("decision", "value"), [("approved", "11:00"), ("rejected", "10:00")])
def test_review_in_another_publication_can_veto_candidate(decision, value):
    async def scenario():
        engine, session, entry, block = await setup()
        try:
            entry.draft_revision_id = "rev-old"
            await session.commit()
            await record_claim_review(session, reviewer_id="reviewer-1", request=request(), confirmed_by_human=True)
            entry.published_revision_id = "rev-old"
            entry.draft_revision_id = None
            notice = KnowledgeEntry(id=72, title="开放公示", category="服务", content=TEXT, source="合成")
            session.add(notice)
            await session.flush()
            session.add(KnowledgeRevision(id="notice-v1", knowledge_entry_id=notice.id, title=notice.title,
                                          category=notice.category, content=TEXT, source=notice.source,
                                          source_document_version_id=block.document_version_id))
            await session.flush()
            session.add_all([
                RevisionSubjectLink(id="notice-subject", revision_id="notice-v1", subject_entry_id=entry.id),
                RevisionEvidence(id="notice-evidence", revision_id="notice-v1", document_block_id=block.id, quote=TEXT),
            ])
            notice.draft_revision_id = "notice-v1"
            await session.commit()
            related = request(decision=decision, value=value).model_copy(update={"revision_id": "notice-v1"})
            await record_claim_review(session, reviewer_id="reviewer-2", request=related, confirmed_by_human=True)
            need = {"subject_entry_id": entry.id, "attribute": "opening_time", "conditions": {"day": "saturday"}}
            assert len(await visible_fact_reviews(session, **need)) == 1  # draft is invisible
            fact = ReviewedFactNeed(entry.id, "opening_time", (("day", "saturday"),))
            candidates = [RetrievedDocument(title="便民资料", content="有休息区。", entry_id=index)
                          for index in range(73, 78)]
            evidence, = await fact.excerpts(session, candidates)
            assert (evidence.entry_id, evidence.revision_id, evidence.content) == (entry.id, "rev-old", TEXT)
            notice.published_revision_id = "notice-v1"
            notice.draft_revision_id = None
            await session.commit()
            assert len(await visible_claim_reviews(session, revision_id="rev-old")) == 1
            assert await visible_fact_reviews(session, **need) == []
            assert await fact.excerpts(session, candidates) == []
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_discard_unpublished_draft_removes_review_receipts():
    async def scenario():
        engine, session, entry, _ = await setup()
        try:
            entry.draft_revision_id = "rev-old"
            await session.commit()
            await record_claim_review(session, reviewer_id="reviewer-1", request=request(),
                                      confirmed_by_human=True)
            await KnowledgeWorkspaceService(session).discard_draft(71)
            assert await session.get(KnowledgeEntry, 71, populate_existing=True) is None
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())


def test_writer_is_disabled_by_default_and_rejects_unsupported_sqlite():
    async def scenario():
        engine, session, entry, _ = await setup()
        try:
            entry.draft_revision_id = "rev-old"
            await session.commit()
            with pytest.raises(PermissionError):
                await authenticated_claim_review(session, Settings(), reviewer_id="reviewer-1",
                                                 reviewer_key="not-provisioned", request=request(),
                                                 confirmed_by_human=True)
            secret = "only-a-synthetic-long-secret-for-this-test"
            credentials = '{"reviewer-1":"' + sha256(secret.encode()).hexdigest() + '"}'
            settings = Settings(claim_review_reviewer_key_sha256_json=credentials)
            with pytest.raises(RuntimeError, match="PostgreSQL READ COMMITTED"):
                await authenticated_claim_review(session, settings, reviewer_id="reviewer-1",
                                                 reviewer_key=secret, request=request(),
                                                 confirmed_by_human=True)
            assert await visible_claim_reviews(session, revision_id="rev-old") == []
        finally:
            await session.close()
            await engine.dispose()
    asyncio.run(scenario())
