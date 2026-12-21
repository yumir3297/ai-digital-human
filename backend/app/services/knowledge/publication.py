from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Sequence
from uuid import uuid4

from sqlalchemy import and_, case, func, literal_column, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import AppError, NotFoundError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import (
    ImportConflict,
    KnowledgeRevision,
    RevisionSubjectLink,
    KnowledgeState,
    PublicationItem,
    PublicationJob,
    VectorPublicationIntent,
)
from app.schemas.knowledge_workspace import PublicationItemRead, PublicationSelection
from app.services.data_import.chunker import KnowledgeChunker
from app.services.rag.embedder import BaseEmbedder
from app.services.rag.vector_store import BaseVectorStore, MetadataValue, VectorStoreRecord

logger = logging.getLogger(__name__)
LEASE_SECONDS = 900
LEASE_RENEW_INTERVAL_SECONDS = 300
RAG_PENDING_RETRY_SECONDS = 30


def _is_rag_pending(exc: BaseException) -> bool:
    return isinstance(exc, AppError) and exc.error_code == "rag_pending"


def _lease_lost_error() -> AppError:
    return AppError("Publication lease expired before commit.", error_code="publication_lease_lost", status_code=409)


@dataclass(frozen=True)
class PublicationItemSnapshot:
    """Safe service projection; never exposes a persisted legacy error string."""

    id: str
    knowledge_entry_id: int
    revision_id: str
    expected_lock_version: int
    state: str
    error: str | None

    def to_read(self) -> PublicationItemRead:
        return PublicationItemRead(
            id=self.id,
            knowledge_entry_id=self.knowledge_entry_id,
            revision_id=self.revision_id,
            state=self.state,
            error=self.error,
        )


def _to_publication_item(item: PublicationItem) -> PublicationItemSnapshot:
    return PublicationItemSnapshot(
        id=item.id,
        knowledge_entry_id=item.knowledge_entry_id,
        revision_id=item.revision_id,
        expected_lock_version=item.expected_lock_version,
        state=item.state,
        error=_safe_publication_error(item.error),
    )


def publication_error_for_output(error: str | None, *, error_code: str | None = None) -> str | None:
    return _safe_publication_error(error, error_code=error_code)


def _safe_publication_error(error: str | None, *, error_code: str | None = None) -> str | None:
    if error is None:
        return None
    code_messages = {"rag_pending": "RAG publication incomplete; rebuild required."}
    if error_code == "rag_pending":
        return code_messages[error_code]
    if error_code == "rag_generation_conflict":
        if error in {"RAG conflict", "RAG publication superseded.", "RAG generation changed during write."}:
            return "RAG publication superseded."
        return "Publication failed due to an internal error."
    safe_messages = {
        "Publication failed due to an internal error.",
        "The selected draft changed. Reload it before publishing.",
        "Withdrawn knowledge cannot be published.",
        "Resolve pending source conflicts before publishing this entry.",
        "The selected knowledge draft was not found.",
        "Publication workers are not configured.",
        "The selected drafts contain no indexable text.",
        "RAG publication incomplete; rebuild required.",
        "Another publication changed the published version.",
        "景点编号与已发布景点或本批次其他景点重复，请修改后重新发布。",
    }
    return error if error in safe_messages else "Publication failed due to an internal error."


def _database_now_expression(session: AsyncSession):
    dialect = session.bind.dialect.name if session.bind is not None else ""
    if dialect == "sqlite":
        # SQLite has no native timestamp type; match SQLAlchemy's text format with
        # millisecond precision instead of the second-precision legacy now() shim.
        return func.strftime("%Y-%m-%d %H:%M:%f000", "now")
    if dialect in {"postgresql", "postgres"}:
        # clock_timestamp() is evaluated at actual statement/lock execution time,
        # unlike now() which is fixed at transaction start.
        return func.clock_timestamp()
    return func.now()


def _format_deadline_seconds(seconds: float) -> str:
    value = float(seconds)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Lease duration must be a finite non-negative number.")
    formatted = f"{value:.6f}".rstrip("0").rstrip(".")
    return formatted or "0"


def _database_deadline_expression(session: AsyncSession, seconds: float):
    dialect = session.bind.dialect.name if session.bind is not None else ""
    amount = _format_deadline_seconds(seconds)
    if dialect == "sqlite":
        # Evaluate the deadline at UPDATE execution time, including any wait before
        # the statement runs; strftime modifiers support fractional seconds.
        return func.strftime("%Y-%m-%d %H:%M:%f000", "now", f"+{amount} seconds")
    if dialect in {"postgresql", "postgres"}:
        # clock_timestamp() is the real statement time; anchor the interval to it
        # inside the UPDATE itself rather than a previous SELECT result.
        return func.clock_timestamp() + literal_column(f"INTERVAL '{amount} seconds'")
    return datetime.now(UTC) + timedelta(seconds=float(seconds))


def _attraction_code(category: str, raw: str | None) -> str | None:
    if category != "景点信息" or not raw:
        return None
    try:
        metadata = json.loads(raw)
    except (TypeError, ValueError):
        return None
    code = metadata.get("attraction_id") if isinstance(metadata, dict) else None
    return code.strip() or None if isinstance(code, str) else None


class KnowledgePublicationService:
    def __init__(
        self,
        session: AsyncSession,
        embedder: BaseEmbedder | None = None,
        vector_store: BaseVectorStore | None = None,
    ) -> None:
        self.session = session
        self.embedder = embedder
        self.vector_store = vector_store

    async def create_publication(
        self,
        items: Sequence[PublicationSelection | dict],
        *,
        idempotency_key: str,
    ) -> PublicationJob:
        existing = await self._job_by_idempotency_key(idempotency_key)
        if existing is not None:
            return existing
        selections = [
            item if isinstance(item, PublicationSelection) else PublicationSelection.model_validate(item)
            for item in items
        ]
        if not selections or len({item.entry_id for item in selections}) != len(selections):
            raise AppError("Choose at least one unique knowledge entry.", error_code="invalid_publication")

        job = PublicationJob(id=str(uuid4()), idempotency_key=idempotency_key, state="queued")
        self.session.add(job)
        await self.session.flush()
        for selection in selections:
            entry = await self.session.get(KnowledgeEntry, selection.entry_id)
            revision = await self.session.get(KnowledgeRevision, selection.revision_id)
            if entry is None or revision is None or revision.knowledge_entry_id != selection.entry_id:
                raise NotFoundError("The selected knowledge draft was not found.")
            if entry.withdrawn_at is not None:
                raise AppError("Withdrawn knowledge cannot be published.", error_code="knowledge_withdrawn", status_code=409)
            if entry.lock_version != selection.expected_version or entry.draft_revision_id != selection.revision_id:
                raise AppError("The selected draft changed. Reload it before publishing.", error_code="knowledge_version_conflict", status_code=409)
            pending_conflict = await self.session.scalar(
                select(ImportConflict.id).where(
                    ImportConflict.knowledge_entry_id == entry.id,
                    ImportConflict.state == "pending",
                ).limit(1)
            )
            if pending_conflict is not None:
                raise AppError("Resolve pending source conflicts before publishing this entry.", error_code="pending_import_conflict", status_code=409)
            self.session.add(
                PublicationItem(
                    id=str(uuid4()),
                    job_id=job.id,
                    knowledge_entry_id=entry.id,
                    revision_id=revision.id,
                    expected_lock_version=selection.expected_version,
                    state="queued",
                )
            )
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raced = await self._job_by_idempotency_key(idempotency_key)
            if raced is None:
                raise
            return raced
        await self.session.refresh(job)
        return job

    @staticmethod
    def _claimable_clause(db_now):
        return or_(
            and_(
                PublicationJob.state == "queued",
                or_(PublicationJob.lease_until.is_(None), PublicationJob.lease_until <= db_now),
            ),
            and_(
                PublicationJob.state == "preparing",
                PublicationJob.lease_until < db_now,
            ),
        )

    def _preflight_vector_store(self) -> None:
        if self.vector_store is None:
            return
        for attribute in (
            "ensure_ready_for_write",
            "ensure_ready",
            "require_ready",
            "check_ready",
            "_require_ready",
        ):
            check = getattr(self.vector_store, attribute, None)
            if callable(check):
                check()
                return

    def _lease_session_maker(self):
        bind = self.session.bind
        engine = bind if isinstance(bind, AsyncEngine) else getattr(bind, "engine", None)
        if not isinstance(engine, AsyncEngine):
            return None
        return async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)

    async def _lease_heartbeat(
        self,
        job_id: str,
        owner: str,
        session_maker,
        lease_lost: asyncio.Event,
    ) -> None:
        interval = max(0.05, min(LEASE_RENEW_INTERVAL_SECONDS, LEASE_SECONDS / 3))
        while True:
            await asyncio.sleep(interval)
            try:
                async with session_maker() as heartbeat_session:
                    db_now = _database_now_expression(heartbeat_session)
                    renewed = await heartbeat_session.execute(
                        update(PublicationJob)
                        .where(
                            PublicationJob.id == job_id,
                            PublicationJob.state == "preparing",
                            PublicationJob.lease_owner == owner,
                            PublicationJob.lease_until > db_now,
                        )
                        .values(lease_until=_database_deadline_expression(heartbeat_session, LEASE_SECONDS))
                        .execution_options(synchronize_session=False)
                    )
                    await heartbeat_session.commit()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # A transient database/connection error is an unknown lease state,
                # not proof of ownership loss; retry on the next heartbeat. The
                # authoritative CAS checks before vector write and commit still
                # reject an actually expired or stolen lease.
                logger.warning(
                    "Knowledge publication %s lease heartbeat failed; retrying exception_type=%s",
                    job_id,
                    type(exc).__name__,
                )
                continue
            if renewed.rowcount != 1:
                # The CAS executed successfully and matched no unexpired owned row:
                # ownership is now confirmed lost (expired, stolen, or finished).
                lease_lost.set()
                return

    @staticmethod
    async def _wait_for_task_protected(task: asyncio.Task):
        cancelled: asyncio.CancelledError | None = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as exc:
                if task.done() and task.cancelled():
                    break
                cancelled = exc
            except BaseException:
                break
        if task.cancelled():
            task_error: BaseException | None = asyncio.CancelledError()
            task_result = None
        else:
            task_error = task.exception()
            task_result = task.result() if task_error is None else None
        return task_result, task_error, cancelled

    @classmethod
    async def _wait_for_protected(cls, task: asyncio.Task):
        result, error, cancelled = await cls._wait_for_task_protected(task)
        if cancelled is not None:
            raise cancelled
        if error is not None:
            raise error
        return result

    async def _compensate_unpublished_vectors(
        self, job_id: str, records: list[VectorStoreRecord]
    ) -> None:
        ids = [record.id for record in records]
        if not ids or self.vector_store is None:
            return
        await self.session.rollback()
        committed = set((await self.session.execute(
            select(KnowledgeChunk.chunk_id).where(KnowledgeChunk.chunk_id.in_(ids))
        )).scalars().all())
        # End the read transaction before the worker thread performs deletions.
        await self.session.rollback()
        orphan_ids = [record_id for record_id in ids if record_id not in committed]
        if not orphan_ids:
            return
        logger.info(
            "Removing %s unpublished vector records for publication %s",
            len(orphan_ids),
            job_id,
        )
        delete_task = asyncio.create_task(
            asyncio.to_thread(self.vector_store.delete_ids, orphan_ids)
        )
        await self._wait_for_protected(delete_task)

    def _vector_identity(self) -> str:
        identity = getattr(self.vector_store, "publication_identity", None)
        if not callable(identity):
            raise AppError("Vector store does not support durable publication recovery.", error_code="vector_recovery_unsupported", status_code=503)
        return identity()

    async def _record_vector_intent(self, job_id: str, records: list[VectorStoreRecord]) -> str:
        intent_id = str(uuid4())
        self.session.add(VectorPublicationIntent(
            id=intent_id, job_id=job_id, index_identity=self._vector_identity(),
            chunk_ids_json=json.dumps([record.id for record in records]), state="pending",
        ))
        await self.session.commit()
        return intent_id

    async def recover_vector_intent(self, intent_id: str) -> bool:
        """Recover one intent under the writer lock; ambiguous state fails closed."""
        if self.vector_store is None:
            raise AppError("Vector store unavailable.", error_code="vector_recovery_unsupported", status_code=503)
        await self.session.rollback()
        async with self.vector_store.write_guard():
            intent = await self.session.get(VectorPublicationIntent, intent_id, populate_existing=True)
            if intent is None or intent.state != "pending":
                await self.session.rollback()
                return False
            if self._vector_identity() != intent.index_identity:
                await self.session.rollback()
                raise AppError("Vector target changed; manual recovery or rebuild required.", error_code="vector_recovery_target_changed", status_code=409)
            try:
                ids = json.loads(intent.chunk_ids_json)
            except (ValueError, TypeError):
                await self.session.rollback()
                raise AppError("Invalid vector intent; manual recovery required.", error_code="vector_recovery_invalid", status_code=409) from None
            if not isinstance(ids, list) or not ids or any(not isinstance(item, str) or not item for item in ids) or len(set(ids)) != len(ids):
                await self.session.rollback()
                raise AppError("Invalid vector intent; manual recovery required.", error_code="vector_recovery_invalid", status_code=409)
            committed = set((await self.session.scalars(select(KnowledgeChunk.chunk_id).where(KnowledgeChunk.chunk_id.in_(ids)))).all())
            orphans = [item for item in ids if item not in committed]
            # Keep the advisory lock over the database check and deletion. The
            # intent remains pending on any exception or interrupted process.
            if orphans:
                task = asyncio.create_task(asyncio.to_thread(self.vector_store.delete_ids, orphans))
                await self._wait_for_protected(task)
            intent.state = "recovered"
            await self.session.commit()
            return True

    async def pending_vector_intent_ids(self, *, after_id: str = "", limit: int = 20) -> list[str]:
        """Page pending intents by immutable ID so a broken row cannot starve others."""
        result = await self.session.scalars(
            select(VectorPublicationIntent.id)
            .where(VectorPublicationIntent.state == "pending", VectorPublicationIntent.id > after_id)
            .order_by(VectorPublicationIntent.id)
            .limit(max(1, min(limit, 100)))
        )
        return list(result.all())

    async def _renew_lease_for_write(self, job_id: str, owner: str) -> None:
        db_now = _database_now_expression(self.session)
        renewed = await self.session.execute(
            update(PublicationJob)
            .where(
                PublicationJob.id == job_id,
                PublicationJob.state == "preparing",
                PublicationJob.lease_owner == owner,
                PublicationJob.lease_until > db_now,
            )
            .values(lease_until=_database_deadline_expression(self.session, LEASE_SECONDS))
            .execution_options(synchronize_session=False)
        )
        if renewed.rowcount != 1:
            await self.session.rollback()
            raise _lease_lost_error()
        await self.session.commit()

    async def _ensure_vectors_uncommitted(self, records: list[VectorStoreRecord]) -> None:
        ids = [record.id for record in records]
        if not ids:
            return
        existing = await self.session.scalar(
            select(KnowledgeChunk.chunk_id)
            .where(KnowledgeChunk.chunk_id.in_(ids))
            .limit(1)
        )
        # Release the read transaction before entering the long vector write.
        await self.session.rollback()
        if existing is not None:
            raise AppError(
                "Another publication changed the published version.",
                error_code="knowledge_version_conflict",
                status_code=409,
            )

    async def _finalize_failure(self, job_id: str, owner: str, error: Exception) -> None:
        await self.session.rollback()
        if isinstance(error, AppError) and error.error_code == "publication_lease_lost":
            logger.warning("Knowledge publication %s abandoned after losing its lease", job_id)
        elif _is_rag_pending(error):
            await self._defer_publication(job_id, owner, error)
            logger.info("Knowledge publication %s deferred while RAG publication is pending", job_id)
        else:
            await self._mark_failed(job_id, owner, error)
            logger.error(
                "Knowledge publication %s failed during preparation or commit exception_type=%s",
                job_id,
                type(error).__name__,
            )

    async def run_publication(self, job_id: str) -> bool:
        owner = str(uuid4())
        pending_cancellation: asyncio.CancelledError | None = None
        try:
            db_now = _database_now_expression(self.session)
            claim = await self.session.execute(
                update(PublicationJob)
                .where(
                    PublicationJob.id == job_id,
                    self._claimable_clause(db_now),
                )
                .values(
                    state="preparing",
                    lease_owner=owner,
                    lease_until=_database_deadline_expression(self.session, LEASE_SECONDS),
                    error=None,
                )
                .execution_options(synchronize_session=False)
            )
            if claim.rowcount != 1:
                await self.session.rollback()
                await self.session.get(PublicationJob, job_id, populate_existing=True)
                return False
            await self.session.execute(
                update(PublicationItem)
                .where(PublicationItem.job_id == job_id)
                .values(state="preparing", error=None)
                .execution_options(synchronize_session=False)
            )
            # Claiming the job and preparing all items must be one transaction.
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

        heartbeat_task: asyncio.Task | None = None
        lease_lost = asyncio.Event()
        session_maker = self._lease_session_maker()
        try:
            if self.embedder is None or self.vector_store is None:
                raise AppError("Publication workers are not configured.", error_code="publication_worker_unavailable", status_code=503)
            if session_maker is not None:
                heartbeat_task = asyncio.create_task(
                    self._lease_heartbeat(job_id, owner, session_maker, lease_lost)
                )
            try:
                # Avoid computing embeddings for a job that cannot be written while a
                # managed RAG rebuild holds the pending barrier. The upsert inside the
                # writer lock still performs the authoritative final check.
                self._preflight_vector_store()
                job, items = await self._load_job_items(job_id)
                if job is None:
                    raise NotFoundError("Publication job not found.")
                chunks, documents = await self._build_chunks(items)
                commit_items = [
                    (item.id, item.knowledge_entry_id, item.revision_id, item.expected_lock_version)
                    for item, _, _ in items
                ]
                # Drop the preparation read transaction before long embedding work
                # so the lease heartbeat can renew on SQLite as well.
                await self.session.rollback()
                records = await self._embed_chunks(chunks, documents)
                if lease_lost.is_set():
                    raise _lease_lost_error()
                # No reader transaction is open while waiting for the writer.
                async with self.vector_store.write_guard():
                    await self._renew_lease_for_write(job_id, owner)
                    wrote = False
                    intent_id = None
                    try:
                        if records:
                            # Never overwrite vectors whose chunks are already committed
                            # by another successful publication of the same revision.
                            await self._ensure_vectors_uncommitted(records)
                            intent_id = await self._record_vector_intent(job_id, records)
                            wrote = True
                            # Cancellation (including repeated cancellations) must not
                            # release the lock while the worker thread is still writing.
                            write = asyncio.create_task(asyncio.to_thread(self.vector_store.upsert, records))
                            await self._wait_for_protected(write)
                        commit = asyncio.create_task(self._commit_publication(job_id, owner, commit_items, chunks))
                        await self._wait_for_protected(commit)
                        if intent_id:
                            intent = await self.session.get(VectorPublicationIntent, intent_id)
                            intent.state = "committed"
                            await self.session.commit()
                    except BaseException:
                        if records and wrote:
                            compensation = asyncio.create_task(
                                self._compensate_unpublished_vectors(job_id, records)
                            )
                            _, compensation_error, compensation_cancel = (
                                await self._wait_for_task_protected(compensation)
                            )
                            if compensation_cancel is not None:
                                pending_cancellation = compensation_cancel
                            if compensation_error is not None:
                                if isinstance(compensation_error, asyncio.CancelledError):
                                    if pending_cancellation is None:
                                        pending_cancellation = compensation_error
                                else:
                                    logger.error(
                                        "Vector compensation failed for publication %s exception_type=%s",
                                        job_id,
                                        type(compensation_error).__name__,
                                    )
                        raise
            finally:
                if heartbeat_task is not None:
                    heartbeat_task.cancel()
                    stop_task = asyncio.ensure_future(
                        asyncio.gather(heartbeat_task, return_exceptions=True)
                    )
                    _, _, heartbeat_cancel = await self._wait_for_task_protected(stop_task)
                    if heartbeat_cancel is not None:
                        pending_cancellation = heartbeat_cancel
        except Exception as exc:
            finalize_task = asyncio.create_task(self._finalize_failure(job_id, owner, exc))
            _, finalize_error, finalize_cancel = await self._wait_for_task_protected(finalize_task)
            if finalize_cancel is not None:
                pending_cancellation = finalize_cancel
            if finalize_error is not None:
                if pending_cancellation is not None:
                    raise pending_cancellation
                raise finalize_error
        if pending_cancellation is not None:
            raise pending_cancellation
        # Refresh the identity-map instance for callers holding the job object
        # without mutating ORM state through stale writes.
        await self.session.get(PublicationJob, job_id, populate_existing=True)
        return True

    async def _build_chunks(
        self, items: list[tuple[PublicationItem, KnowledgeEntry, KnowledgeRevision]]
    ) -> tuple[list[KnowledgeChunk], list[str]]:
        chunker = KnowledgeChunker()
        chunks: list[KnowledgeChunk] = []
        for item, entry, revision in items:
            if entry.withdrawn_at is not None:
                raise AppError("A selected entry was withdrawn before publication.", error_code="knowledge_withdrawn", status_code=409)
            if revision.base_revision_id != entry.published_revision_id:
                raise AppError("The selected draft is based on an older published version.", error_code="knowledge_version_conflict", status_code=409)
            pending_conflict = await self.session.scalar(
                select(ImportConflict.id).where(
                    ImportConflict.knowledge_entry_id == entry.id,
                    ImportConflict.state == "pending",
                ).limit(1)
            )
            if pending_conflict is not None:
                raise AppError("Resolve pending source conflicts before publishing this entry.", error_code="pending_import_conflict", status_code=409)
            subject_ids = list(
                (
                    await self.session.execute(
                        select(RevisionSubjectLink.subject_entry_id).where(RevisionSubjectLink.revision_id == revision.id)
                    )
                ).scalars()
            )
            try:
                revision_metadata = json.loads(revision.metadata_json or "{}")
            except json.JSONDecodeError:
                revision_metadata = {}
            if not isinstance(revision_metadata, dict):
                revision_metadata = {}
            if subject_ids:
                revision_metadata["subject_entry_ids"] = subject_ids
            snapshot = SimpleNamespace(
                id=entry.id,
                title=revision.title,
                category=revision.category,
                content=revision.content,
                source=revision.source,
                aliases=revision.aliases,
                metadata_json=json.dumps(revision_metadata, ensure_ascii=False),
                published_revision_id=revision.id,
            )
            chunks.extend(chunker.build_chunks([snapshot]))

        if not chunks:
            raise AppError("The selected drafts contain no indexable text.", error_code="empty_publication")
        documents = ["\n".join([chunk.title, chunk.category, chunk.content]) for chunk in chunks]
        return chunks, documents

    async def _embed_chunks(
        self, chunks: list[KnowledgeChunk], documents: list[str]
    ) -> list[VectorStoreRecord]:
        if self.embedder is None:
            raise AppError("Publication workers are not configured.", error_code="publication_worker_unavailable", status_code=503)
        embeddings = await asyncio.to_thread(self.embedder.embed_texts, documents)
        if len(embeddings) != len(chunks):
            raise AppError("Embedding count did not match prepared knowledge chunks.", error_code="embedding_mismatch")
        return [
            VectorStoreRecord(
                id=chunk.chunk_id,
                document=document,
                metadata=self._metadata_for(chunk),
                embedding=embedding,
            )
            for chunk, document, embedding in zip(chunks, documents, embeddings, strict=True)
        ]

    async def _prepare(
        self, items: list[tuple[PublicationItem, KnowledgeEntry, KnowledgeRevision]]
    ) -> tuple[list[VectorStoreRecord], list[KnowledgeChunk]]:
        chunks, documents = await self._build_chunks(items)
        records = await self._embed_chunks(chunks, documents)
        return records, chunks

    async def _commit_publication(
        self,
        job_id: str,
        owner: str,
        original_items: list[tuple[str, int, str, int]],
        chunks: list[KnowledgeChunk],
    ) -> None:
        await self.session.begin()
        dialect = self.session.bind.dialect.name if self.session.bind is not None else ""
        lease_now = _database_now_expression(self.session)
        lease_where = (
            PublicationJob.id == job_id,
            PublicationJob.state == "preparing",
            PublicationJob.lease_owner == owner,
            PublicationJob.lease_until > lease_now,
        )
        if dialect == "sqlite":
            # SQLite has no row locks; validate without writing so existing lock
            # ordering (first write on knowledge rows) stays intact. The final CAS
            # below re-checks the lease after the SQLite write lock is acquired.
            guarded = await self.session.scalar(
                select(PublicationJob.id).where(*lease_where).limit(1)
            )
            if guarded is None:
                raise _lease_lost_error()
        else:
            # Lock and renew the job row for the whole commit transaction.
            guarded = await self.session.execute(
                update(PublicationJob)
                .where(*lease_where)
                .values(lease_until=_database_deadline_expression(self.session, LEASE_SECONDS))
                .execution_options(synchronize_session=False)
            )
            if guarded.rowcount != 1:
                raise _lease_lost_error()
        # Serialize publication with other knowledge changes before inspecting identities.
        if dialect == "sqlite":
            if await self.session.get(KnowledgeState, 1) is None:
                raise AppError("Knowledge state is unavailable; check database migrations.", error_code="knowledge_state_missing", status_code=409)
        else:
            state_update = await self.session.execute(
                update(KnowledgeState)
                .where(KnowledgeState.id == 1)
                .values(epoch=KnowledgeState.epoch + 1)
                .execution_options(synchronize_session=False)
            )
            if state_update.rowcount != 1:
                raise AppError("Knowledge state is unavailable; check database migrations.", error_code="knowledge_state_missing", status_code=409)
        selected_ids = {entry_id for _, entry_id, _, _ in original_items}
        # Reimport creates pending conflicts while holding the entry lock. Fence
        # it before checking conflicts, and use one order for multi-item jobs.
        for entry_id in sorted(selected_ids):
            await self.session.scalar(
                select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
                .with_for_update().execution_options(populate_existing=True)
            )
        published = (await self.session.execute(
            select(KnowledgeEntry.id, KnowledgeRevision.category, KnowledgeRevision.metadata_json)
            .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeEntry.published_revision_id)
            .where(KnowledgeEntry.withdrawn_at.is_(None))
        )).all()
        codes: dict[str, int] = {}
        for entry_id, category, metadata in published:
            if entry_id not in selected_ids:
                code = _attraction_code(category, metadata)
                if code:
                    codes[code] = entry_id
        for _, entry_id, revision_id, _ in original_items:
            revision = await self.session.get(KnowledgeRevision, revision_id)
            if revision is None or revision.knowledge_entry_id != entry_id:
                raise AppError("A selected draft no longer exists.", error_code="knowledge_version_conflict", status_code=409)
            code = _attraction_code(revision.category, revision.metadata_json)
            if code and code in codes:
                raise AppError("景点编号与已发布景点或本批次其他景点重复，请修改后重新发布。", error_code="duplicate_attraction_code", status_code=409)
            if code:
                codes[code] = entry_id
        for item_id, entry_id, revision_id, expected_lock_version in original_items:
            entry = await self.session.get(KnowledgeEntry, entry_id)
            revision = await self.session.get(KnowledgeRevision, revision_id)
            if entry is None or revision is None or revision.knowledge_entry_id != entry_id:
                raise AppError("A selected draft no longer exists.", error_code="knowledge_version_conflict", status_code=409)
            if entry.withdrawn_at is not None:
                raise AppError("A selected entry was withdrawn before publication.", error_code="knowledge_withdrawn", status_code=409)
            if revision.base_revision_id != entry.published_revision_id:
                raise AppError("Another publication changed the published version.", error_code="knowledge_version_conflict", status_code=409)
            pending_conflict = await self.session.scalar(
                select(ImportConflict.id).where(
                    ImportConflict.knowledge_entry_id == entry.id,
                    ImportConflict.state == "pending",
                ).limit(1)
            )
            if pending_conflict is not None:
                raise AppError("Resolve pending source conflicts before publishing this entry.", error_code="pending_import_conflict", status_code=409)
            if expected_lock_version > entry.lock_version:
                raise AppError("The knowledge entry version moved backwards.", error_code="knowledge_version_conflict", status_code=409)

            switched = await self.session.execute(
                update(KnowledgeEntry)
                .where(
                    KnowledgeEntry.id == entry_id,
                    KnowledgeEntry.published_revision_id == revision.base_revision_id,
                    KnowledgeEntry.withdrawn_at.is_(None),
                )
                .values(
                    published_revision_id=revision.id,
                    title=revision.title,
                    category=revision.category,
                    content=revision.content,
                    source=revision.source,
                    aliases=revision.aliases,
                    metadata_json=revision.metadata_json,
                    draft_revision_id=case(
                        (KnowledgeEntry.draft_revision_id == revision.id, None),
                        else_=KnowledgeEntry.draft_revision_id,
                    ),
                    lock_version=KnowledgeEntry.lock_version + 1,
                )
                .execution_options(synchronize_session=False)
            )
            if switched.rowcount != 1:
                raise AppError("Another publication or withdrawal won the race.", error_code="knowledge_version_conflict", status_code=409)
            entry.published_revision_id = revision.id
            entry.title = revision.title
            entry.category = revision.category
            entry.content = revision.content
            entry.source = revision.source
            entry.aliases = revision.aliases
            entry.metadata_json = revision.metadata_json
            if entry.draft_revision_id == revision.id:
                entry.draft_revision_id = None
            entry.lock_version += 1

        items_update = await self.session.execute(
            update(PublicationItem)
            .where(
                PublicationItem.job_id == job_id,
                PublicationItem.state == "preparing",
            )
            .values(state="succeeded", error=None)
            .execution_options(synchronize_session=False)
        )
        if items_update.rowcount != len(original_items):
            raise AppError(
                "Publication items changed before commit.",
                error_code="knowledge_version_conflict",
                status_code=409,
            )

        self.session.add_all(chunks)
        if dialect == "sqlite":
            await self.session.execute(
                update(KnowledgeState)
                .where(KnowledgeState.id == 1)
                .values(epoch=KnowledgeState.epoch + 1)
                .execution_options(synchronize_session=False)
            )
        await self.session.flush()
        commit_now = _database_now_expression(self.session)
        committing = await self.session.execute(
            update(PublicationJob)
            .where(
                PublicationJob.id == job_id,
                PublicationJob.state == "preparing",
                PublicationJob.lease_owner == owner,
                PublicationJob.lease_until > commit_now,
            )
            .values(state="committing")
            .execution_options(synchronize_session=False)
        )
        if committing.rowcount != 1:
            raise _lease_lost_error()
        succeeded = await self.session.execute(
            update(PublicationJob)
            .where(
                PublicationJob.id == job_id,
                PublicationJob.state == "committing",
                PublicationJob.lease_owner == owner,
            )
            .values(state="succeeded", error=None, lease_owner=None, lease_until=None)
            .execution_options(synchronize_session=False)
        )
        if succeeded.rowcount != 1:
            raise _lease_lost_error()
        await self.session.commit()

    async def _load_job_items(
        self, job_id: str
    ) -> tuple[PublicationJob | None, list[tuple[PublicationItemSnapshot, KnowledgeEntry, KnowledgeRevision]]]:
        job = await self.session.get(PublicationJob, job_id)
        result = await self.session.execute(
            select(PublicationItem, KnowledgeEntry, KnowledgeRevision)
            .join(KnowledgeEntry, KnowledgeEntry.id == PublicationItem.knowledge_entry_id)
            .join(KnowledgeRevision, KnowledgeRevision.id == PublicationItem.revision_id)
            .where(PublicationItem.job_id == job_id)
            .order_by(PublicationItem.knowledge_entry_id)
        )
        return job, [(_to_publication_item(item), entry, revision) for item, entry, revision in result.all()]

    async def load_publication_items_for_output(self, job_id: str) -> list[PublicationItemSnapshot]:
        result = await self.session.scalars(
            select(PublicationItem)
            .where(PublicationItem.job_id == job_id)
            .order_by(PublicationItem.knowledge_entry_id)
        )
        return [_to_publication_item(item) for item in result.all()]

    async def _mark_failed(self, job_id: str, owner: str, error: Exception) -> None:
        message = _safe_publication_error(error.message, error_code=error.error_code) if isinstance(error, AppError) else "Publication failed due to an internal error."
        db_now = _database_now_expression(self.session)
        failed = await self.session.execute(
            update(PublicationJob)
            .where(
                PublicationJob.id == job_id,
                PublicationJob.state == "preparing",
                PublicationJob.lease_owner == owner,
                PublicationJob.lease_until > db_now,
            )
            .values(
                state="failed",
                error=message,
                lease_owner=None,
                lease_until=None,
            )
            .execution_options(synchronize_session=False)
        )
        if failed.rowcount != 1:
            await self.session.rollback()
            return
        await self.session.execute(
            update(PublicationItem)
            .where(
                PublicationItem.job_id == job_id,
                PublicationItem.state != "succeeded",
            )
            .values(state="failed", error=message)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()

    async def _defer_publication(self, job_id: str, owner: str, error: Exception) -> None:
        db_now = _database_now_expression(self.session)
        retry_at = _database_deadline_expression(self.session, RAG_PENDING_RETRY_SECONDS)
        deferred = await self.session.execute(
            update(PublicationJob)
            .where(
                PublicationJob.id == job_id,
                PublicationJob.state == "preparing",
                PublicationJob.lease_owner == owner,
                PublicationJob.lease_until > db_now,
            )
            .values(
                state="queued",
                lease_owner=None,
                lease_until=retry_at,
                error=_safe_publication_error(error.message, error_code=error.error_code),
            )
            .execution_options(synchronize_session=False)
        )
        if deferred.rowcount != 1:
            await self.session.rollback()
            return
        # Keep the original item snapshot (entry/revision/expected version); only
        # reset transient processing state so the job can be reclaimed later.
        await self.session.execute(
            update(PublicationItem)
            .where(
                PublicationItem.job_id == job_id,
                PublicationItem.state != "succeeded",
            )
            .values(state="queued", error=None)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()

    async def get_publication(self, job_id: str) -> PublicationJob:
        job = await self.session.get(PublicationJob, job_id, populate_existing=True)
        if job is None:
            raise NotFoundError("Publication job not found.")
        return job

    async def retry_publication(self, job_id: str) -> PublicationJob:
        job = await self.get_publication(job_id)
        if job.state != "failed":
            raise AppError("Only failed publication jobs can be retried.", error_code="publication_not_retryable", status_code=409)
        retried = await self.session.execute(
            update(PublicationJob)
            .where(
                PublicationJob.id == job_id,
                PublicationJob.state == "failed",
            )
            .values(
                state="queued",
                error=None,
                lease_owner=None,
                lease_until=None,
            )
            .execution_options(synchronize_session=False)
        )
        if retried.rowcount != 1:
            await self.session.rollback()
            current = await self.get_publication(job_id)
            if current.state != "failed":
                raise AppError("Only failed publication jobs can be retried.", error_code="publication_not_retryable", status_code=409)
            raise AppError("Publication job could not be retried.", error_code="publication_not_retryable", status_code=409)
        await self.session.execute(
            update(PublicationItem)
            .where(
                PublicationItem.job_id == job_id,
                PublicationItem.state != "succeeded",
            )
            .values(state="queued", error=None)
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        return await self.get_publication(job_id)

    async def pending_job_ids(self) -> list[str]:
        db_now = _database_now_expression(self.session)
        result = await self.session.execute(
            select(PublicationJob.id)
            .where(self._claimable_clause(db_now))
            .order_by(PublicationJob.created_at)
            .limit(20)
        )
        return list(result.scalars().all())

    @staticmethod
    def _metadata_for(chunk: KnowledgeChunk) -> dict[str, MetadataValue]:
        metadata: dict[str, MetadataValue] = {
            "chunk_id": chunk.chunk_id,
            "source_entry_id": chunk.source_entry_id,
            "revision_id": chunk.revision_id or "",
            "title": chunk.title,
            "category": chunk.category,
            "source": chunk.source,
            "chunk_index": chunk.chunk_index,
        }
        try:
            decoded = json.loads(chunk.metadata_json or "{}")
        except json.JSONDecodeError:
            decoded = {}
        if isinstance(decoded, dict):
            for key, value in decoded.items():
                if key in metadata:
                    continue
                if isinstance(value, (str, int, float, bool)):
                    metadata[key] = value
                elif value is not None:
                    metadata[key] = json.dumps(value, ensure_ascii=False)
        return metadata

    async def _job_by_idempotency_key(self, key: str) -> PublicationJob | None:
        result = await self.session.execute(
            select(PublicationJob).where(PublicationJob.idempotency_key == key)
        )
        return result.scalar_one_or_none()
