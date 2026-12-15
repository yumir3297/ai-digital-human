import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.exc import IntegrityError

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.models.guide_package import GuidePackageReviewRecord
from app.services.knowledge.guide_package_attestation import ReviewerKey, package_digest, sign_package
from app.services.knowledge.guide_package_gate import (
    EvidenceConflict, FactBinding, GuidePackage, Review, ReviewedFact, append_review_record, append_conflict_record,
    binding_digest, check_guide_package, check_guide_package_for_use, review_record_digest,
)

NOW = datetime(2026, 12, 15, tzinfo=timezone.utc)
SECRET = b"x" * 32


async def signed_check(session, package):
    attestation = sign_package(package, reviewer_id="审校员", key_id="test", secret=SECRET)
    keys = {"test": ReviewerKey(reviewer_id="审校员", secret=SECRET, active=True,
                                authorized_packages=frozenset({package.package_id}))}
    return await check_guide_package_for_use(session, package, now=NOW, attestation=attestation, trusted_keys=keys,
                                             current_packages={package.package_id: package_digest(package)})


def test_gate_requires_current_identity_quote_and_matching_review():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                session.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="资料片段", source="来源"),
                ])
                await session.flush()
                binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="资料片段")
                review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))

                async def check(b=binding, r=review, require_protected_review=False):
                    return await check_guide_package(session, GuidePackage(package_id="draft", facts=[ReviewedFact(binding=b, review=r)]), now=NOW, require_protected_review=require_protected_review)

                assert await check() == []  # Does not prove entailment or authenticate reviewer.
                record = await append_review_record(session, package_id="draft", fact=ReviewedFact(binding=binding, review=review))
                await session.flush()
                assert await check(require_protected_review=True) == []
                package = GuidePackage(package_id="draft", facts=[ReviewedFact(binding=binding, review=review)])
                assert await signed_check(session, package) == []
                signature = sign_package(package, reviewer_id="审校员", key_id="test", secret=SECRET)
                keys = {"test": ReviewerKey("审校员", SECRET, True, frozenset({"draft"}))}
                assert any("anchor" in e for e in await check_guide_package_for_use(
                    session, package, now=NOW, attestation=signature, trusted_keys=keys))
                conflicted = package.model_copy(update={"unresolved_conflicts": [
                    EvidenceConflict(fact_id="F1", description="待核实冲突")
                ]})
                # Even a valid historical signature must not bypass a newer
                # independently supplied package state containing a conflict.
                anchor = {"draft": package_digest(conflicted)}
                assert any("anchor" in e for e in await check_guide_package_for_use(
                    session, package, now=NOW, attestation=signature, trusted_keys=keys, current_packages=anchor))
                conflict_signature = sign_package(conflicted, reviewer_id="审校员", key_id="test", secret=SECRET)
                assert any("unresolved evidence conflict" in e for e in await check_guide_package_for_use(
                    session, conflicted, now=NOW, attestation=conflict_signature, trusted_keys=keys, current_packages=anchor))
                assert any("attestation invalid" in e for e in await check_guide_package_for_use(
                    session, package, now=NOW, attestation=conflict_signature, trusted_keys=keys, current_packages=anchor))
                impostor = sign_package(package, reviewer_id="other", key_id="other", secret=SECRET)
                errors = await check_guide_package_for_use(
                    session, package, now=NOW, attestation=impostor,
                    trusted_keys={"other": ReviewerKey("other", SECRET, True, frozenset({"draft"}))},
                    current_packages={package.package_id: package_digest(package)},
                )
                assert any("reviewer does not match" in error for error in errors)
                # SQLite timestamps can tie; chain order must follow hashes,
                # not arbitrary UUID ordering.
                second_binding = binding.model_copy(update={"fact_id": "F2"})
                second_review = review.model_copy(update={"binding_sha256": binding_digest(second_binding)})
                second = await append_review_record(session, package_id="draft", fact=ReviewedFact(binding=second_binding, review=second_review))
                assert second.previous_record_hash == record.record_hash
                assert await signed_check(session, package) == []
                assert record.record_hash == review_record_digest(
                    package_id="draft", fact_id="F1", binding_sha256=binding_digest(binding), reviewer="审校员",
                    decision="approved", reviewed_at=NOW, previous_record_hash=None,
                )
                record.record_hash = "tampered"
                await session.flush()
                assert any("audit chain" in e for e in await check(require_protected_review=True))
                assert any("audit chain" in e for e in await signed_check(session, package))
                record.record_hash = review_record_digest(
                    package_id="draft", fact_id="F1", binding_sha256=binding_digest(binding), reviewer="审校员",
                    decision="approved", reviewed_at=NOW, previous_record_hash=None,
                )
                await session.flush()
                assert any("approval" in e for e in await check(b=binding.model_copy(update={"claim": "修改后"})))
                expired = binding.model_copy(update={"valid_until": NOW - timedelta(seconds=1)})
                assert any("expired" in e for e in await check(b=expired))
                assert any("quote" in e for e in await check(b=binding.model_copy(update={"evidence_quote": "不存在"})))
                assert any("source" in e for e in await check(b=binding.model_copy(update={"source_ref": "错误"})))
                assert any("published" in e for e in await check(b=binding.model_copy(update={"revision_id": "old"})))
                entry = await session.get(KnowledgeEntry, 1)
                session.add(KnowledgeRevision(id="rev2", knowledge_entry_id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases=""))
                entry.published_revision_id = "rev2"
                await session.flush()
                assert any("published" in e for e in await check())
                entry.published_revision_id = "rev1"
                await session.flush()
                assert await check() == []
                conflict = GuidePackage(package_id="draft", facts=[ReviewedFact(binding=binding, review=review)],
                                        unresolved_conflicts=[EvidenceConflict(fact_id="F1", description="来源互相矛盾")])
                assert any("unresolved evidence conflict" in e for e in await check_guide_package(session, conflict, now=NOW))
                entry.withdrawn_at = NOW
                await session.flush()
                assert any("published" in e for e in await check())
        finally:
            await engine.dispose()
    asyncio.run(scenario())


def test_rejection_or_revocation_blocks_previously_approved_fact(tmp_path):
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'review.db'}")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="资料片段")
            review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
            fact = ReviewedFact(binding=binding, review=review)
            package = GuidePackage(package_id="draft", facts=[fact])
            async with factory() as session:
                session.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="资料片段", source="来源"),
                ])
                record = await append_review_record(session, package_id="draft", fact=fact)
                record_id = record.record_id
                await session.commit()
            async with factory() as session:
                assert await signed_check(session, package) == []
                record = await session.get(GuidePackageReviewRecord, record_id)
                record.revoked_at = NOW
                await session.commit()
            async with factory() as session:
                assert any("no active" in error for error in await signed_check(session, package))
                record = await session.get(GuidePackageReviewRecord, record_id)
                record.revoked_at = None
                rejected = fact.model_copy(update={"review": review.model_copy(update={"decision": "rejected"})})
                await append_review_record(session, package_id="draft", fact=rejected)
                await session.commit()
            async with factory() as session:
                errors = await signed_check(session, package)
                assert any("recorded rejection or revocation" in error for error in errors)
        finally:
            await engine.dispose()
    asyncio.run(scenario())


def test_appended_revocation_blocks_old_approval_and_detects_tampering(tmp_path):
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'revocation.db'}")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="资料片段")
        review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
        fact = ReviewedFact(binding=binding, review=review)
        package = GuidePackage(package_id="revocation", facts=[fact])
        try:
            async with factory() as setup:
                setup.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="资料片段", source="来源"),
                ])
                await append_review_record(setup, package_id=package.package_id, fact=fact)
                await setup.commit()
            async with factory() as reader:
                assert await signed_check(reader, package) == []
                async with factory() as writer:
                    revoked = fact.model_copy(update={"review": review.model_copy(update={"decision": "revoked"})})
                    record = await append_review_record(writer, package_id=package.package_id, fact=revoked)
                    revocation_id = record.record_id
                    await writer.commit()
                assert any("revocation" in error for error in await signed_check(reader, package))
            async with factory() as writer:
                record = await writer.get(GuidePackageReviewRecord, revocation_id)
                record.decision = "approved"
                await writer.commit()
            async with factory() as reader:
                assert any("audit chain" in error for error in await signed_check(reader, package))
        finally:
            await engine.dispose()
    asyncio.run(scenario())


def test_recorded_conflict_blocks_old_signed_package_and_detects_edit(tmp_path):
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'conflict.db'}")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="资料片段")
        review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
        fact = ReviewedFact(binding=binding, review=review)
        package = GuidePackage(package_id="conflict", facts=[fact])
        try:
            async with factory() as setup:
                setup.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="资料片段", source="来源"),
                ])
                await append_review_record(setup, package_id=package.package_id, fact=fact)
                await setup.commit()
            async with factory() as reader:
                assert await signed_check(reader, package) == []
                async with factory() as writer:
                    conflict = EvidenceConflict(fact_id="F1", description="两份资料矛盾")
                    record = await append_conflict_record(writer, package_id=package.package_id, conflict=conflict,
                                                          reviewer="审校员", recorded_at=NOW)
                    record_id = record.record_id
                    await writer.commit()
                assert any("recorded conflict" in error for error in await signed_check(reader, package))
            async with factory() as writer:
                record = await writer.get(GuidePackageReviewRecord, record_id)
                assert record.conflict_description == "两份资料矛盾"
                record.conflict_description = "被篡改的描述"
                await writer.commit()
            async with factory() as reader:
                assert any("conflict description mismatch" in error for error in await signed_check(reader, package))
            async with factory() as writer:
                record = await writer.get(GuidePackageReviewRecord, record_id)
                record.conflict_description = "两份资料矛盾"
                record.decision = "approved"
                await writer.commit()
            async with factory() as reader:
                assert any("audit chain" in error for error in await signed_check(reader, package))
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize("root_exists", [False, True])
def test_database_rejects_concurrent_chain_forks(tmp_path, root_exists):
    """Independent stale writers cannot both commit the same chain position."""
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'fork.db'}")
        async with engine.begin() as conn:
            await conn.run_sync(GuidePackageReviewRecord.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        def record(record_id, previous):
            return GuidePackageReviewRecord(record_id=record_id, package_id="p", fact_id=record_id,
                binding_sha256="a" * 64, reviewer="r", decision="approved", reviewed_at=NOW,
                previous_record_hash=previous, record_hash=record_id.ljust(64, "0"))
        try:
            previous = None
            if root_exists:
                async with factory() as setup:
                    root = record("root", None)
                    previous = root.record_hash
                    setup.add(root)
                    await setup.commit()
            # Both writers choose the same previously observed parent. The
            # second write is attempted after the first commits, as after a
            # database lock wait; uniqueness must still reject it.
            async with factory() as writer1, factory() as writer2:
                writer1.add(record("first", previous))
                writer2.add(record("second", previous))
                await writer1.commit()
                with pytest.raises(IntegrityError):
                    await writer2.commit()
                await writer2.rollback()
        finally:
            await engine.dispose()
    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["revoke", "revision_source", "chunk_content"])
def test_gate_refreshes_previously_loaded_rows_after_external_change(tmp_path, change):
    """The reader deliberately retains ORM objects across a writer's commit."""
    async def scenario():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'refresh.db'}")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__, GuidePackageReviewRecord.__table__):
                await conn.run_sync(table.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        binding = FactBinding(fact_id="F1", claim="候选事实", entry_id=1, revision_id="rev1", chunk_id="chunk1", source_ref="来源", evidence_quote="资料片段")
        review = Review(reviewer="审校员", reviewed_at=NOW, decision="approved", binding_sha256=binding_digest(binding))
        fact = ReviewedFact(binding=binding, review=review)
        package = GuidePackage(package_id="refresh", facts=[fact])
        try:
            async with factory() as setup:
                setup.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases="", published_revision_id="rev1"),
                    KnowledgeRevision(id="rev1", knowledge_entry_id=1, title="示例", category="景点信息", content="资料片段", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="chunk1", source_entry_id=1, revision_id="rev1", chunk_index=1, title="示例", category="景点信息", content="资料片段", source="来源"),
                ])
                record = await append_review_record(setup, package_id=package.package_id, fact=fact)
                record_id = record.record_id
                await setup.commit()
            async with factory() as reader:
                # Strong references ensure SQLAlchemy's identity map retains these rows.
                retained = [await reader.get(GuidePackageReviewRecord, record_id),
                            await reader.get(KnowledgeRevision, "rev1"),
                            await reader.get(KnowledgeChunk, "chunk1")]
                assert await signed_check(reader, package) == []
                async with factory() as writer:
                    if change == "revoke":
                        (await writer.get(GuidePackageReviewRecord, record_id)).revoked_at = NOW
                    elif change == "revision_source":
                        (await writer.get(KnowledgeRevision, "rev1")).source = "已变更"
                    else:
                        (await writer.get(KnowledgeChunk, "chunk1")).content = "已变更"
                    await writer.commit()
                errors = await signed_check(reader, package)
                expected = {"revoke": "no active", "revision_source": "source mismatch", "chunk_content": "quote not found"}
                assert any(expected[change] in error for error in errors)
                assert len(retained) == 3
        finally:
            await engine.dispose()
    asyncio.run(scenario())
