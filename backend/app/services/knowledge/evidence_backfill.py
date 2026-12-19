"""Explicit, conservative reconstruction of evidence for legacy source revisions."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, NotFoundError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import DocumentBlock, EvidenceBackfillAudit, EvidenceBackfillFailure, ImportConflict, KnowledgeRevision, RevisionEvidence, SourceDocumentVersion
from app.services.knowledge.file_storage import KnowledgeFileStorage
from app.services.knowledge.import_diff import section_identity
from app.services.knowledge.parsers import parser_for_path

logger = logging.getLogger(__name__)


def _reject(message: str) -> AppError:
    return AppError(message, error_code="evidence_backfill_unverified", status_code=409)


async def _conflict_snapshot(session: AsyncSession, entry_id: int, revision_id: str, *, lock: bool = False) -> tuple:
    query = select(
        ImportConflict.id, ImportConflict.state, ImportConflict.resolution_json,
        ImportConflict.current_revision_id, ImportConflict.incoming_revision_id,
    ).where(ImportConflict.knowledge_entry_id == entry_id).order_by(ImportConflict.id)
    rows = (await session.execute(query.with_for_update() if lock else query)).all()
    for row in rows:
        if row.state != "resolved":
            raise _reject("Unresolved import conflict requires manual review.")
        try:
            resolution = json.loads(row.resolution_json or "")
            if not isinstance(resolution, dict) or resolution.get("choice") not in {"merge", "use_incoming", "keep_current"}:
                raise ValueError
            if resolution["choice"] == "merge":
                if not isinstance(resolution.get("revision_id"), str):
                    raise ValueError
                if resolution["revision_id"] == revision_id:
                    raise _reject("Human merged revisions cannot be reconstructed as parser evidence.")
        except (TypeError, ValueError) as exc:
            raise _reject("Import conflict history is incomplete; manual review required.") from exc
    return tuple(tuple(row) for row in rows)


async def backfill_revision_evidence(session: AsyncSession, settings: Settings, revision_id: str, *, request_id: str) -> bool:
    """Backfill exactly one source-derived revision; own a clean transaction.

    Files are copied from checked bytes to a private temporary file for parsing.
    Ambiguous or missing legacy evidence is never guessed. Returns False if an
    existing evidence link requires no backfill; existing links are not audited.
    """
    try:
        if not isinstance(request_id, str) or str(UUID(request_id)) != request_id:
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError("A canonical UUID request correlation ID is required") from None
    if session.in_transaction() or session.new or session.dirty or session.deleted:
        raise RuntimeError("evidence backfill requires a clean session without an active transaction")
    try:
        if not isinstance(revision_id, str) or str(UUID(revision_id)) != revision_id:
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError("A canonical UUID revision ID is required") from None
    try:
        return await _backfill_revision_evidence(session, settings, revision_id, request_id=request_id)
    except Exception as exc:
        await session.rollback()
        # Best effort only: the database itself may be unavailable. Do not log
        # exception messages, source text, paths, tokens, or a guessed person.
        try:
            session.add(EvidenceBackfillFailure(
                id=str(uuid4()), request_id=request_id, revision_id=revision_id,
                actor_kind="unverified_caller",
                failure_kind="rejected" if isinstance(exc, AppError) else "internal_error",
            ))
            await session.commit()
        except Exception:
            await session.rollback()
            logger.error("Evidence backfill failure event could not be persisted (request %s)", request_id)
        raise
    except BaseException:
        # The function owns this transaction. Never leave partial blocks or
        # locks for a caller that handles an error and reuses the session.
        await session.rollback()
        raise


async def _backfill_revision_evidence(session: AsyncSession, settings: Settings, revision_id: str, *, request_id: str) -> bool:
    revision = await session.get(KnowledgeRevision, revision_id, populate_existing=True)
    if revision is None:
        raise NotFoundError("Knowledge revision not found.")
    conflicts = await _conflict_snapshot(session, revision.knowledge_entry_id, revision_id)
    version_id = revision.source_document_version_id
    if not version_id or not revision.section_path or not revision.content_hash:
        raise _reject("Revision has no verifiable source coordinates and hash.")
    version = await session.get(SourceDocumentVersion, version_id, populate_existing=True)
    if version is None or version.parse_status != "succeeded":
        raise _reject("Source version is not available and successfully parsed.")
    original = (revision.knowledge_entry_id, revision.content, revision.content_hash,
                revision.section_path, revision.page_start, revision.page_end,
                version.storage_path, version.sha256)
    original_metadata = revision.metadata_json
    original_title = revision.title
    original_document_id = version.document_id
    try:
        metadata = json.loads(original_metadata or "")
        if (not isinstance(metadata, dict) or metadata.get("source_document_id") != original_document_id
                or metadata.get("sha256") != original[7]
                or not {"section_identity", "stable_id", "extraction_method"}.issubset(metadata)):
            raise ValueError
    except (TypeError, ValueError):
        raise _reject("Source provenance metadata is missing or inconsistent.") from None
    if hashlib.sha256(revision.content.encode("utf-8")).hexdigest() != revision.content_hash:
        raise _reject("Revision content does not match its recorded hash.")
    root = KnowledgeFileStorage(settings).root.resolve()
    path = (root / version.storage_path).resolve()
    if not path.is_relative_to(root) or path.suffix.lower() not in KnowledgeFileStorage.ALLOWED_SUFFIXES:
        raise _reject("Invalid source file path.")
    await session.rollback()

    def parse_snapshot():
        # Bounded read, hash before parsing, and parse only these exact bytes.
        with path.open("rb") as source:
            data = source.read(settings.knowledge_import_max_file_bytes + 1)
        if not data or len(data) > settings.knowledge_import_max_file_bytes or hashlib.sha256(data).hexdigest() != original[7]:
            raise _reject("Stored source file hash or size does not match.")
        with tempfile.TemporaryDirectory(prefix="knowledge-evidence-") as directory:
            snapshot = Path(directory) / ("source" + path.suffix.lower())
            snapshot.write_bytes(data)
            return parser_for_path(snapshot, max_pages=settings.knowledge_import_max_pages).parse(snapshot)

    try:
        sections = await asyncio.wait_for(asyncio.to_thread(parse_snapshot), timeout=settings.knowledge_import_parse_timeout_seconds)
    except (OSError, TimeoutError) as exc:
        raise _reject("Unable to verify source file.") from exc
    matches = [(i, section) for i, section in enumerate(sections, 1)
               if (section.content, section.section_path, section.page_start, section.page_end)
               == (original[1], original[3], original[4], original[5])]
    if len(matches) != 1 or len(sections) > settings.knowledge_import_max_pages:
        raise _reject("Source section cannot be uniquely reconstructed.")
    index, section = matches[0]
    if (section.title != original_title or metadata["section_identity"] != section_identity(section)
            or metadata["stable_id"] != section.stable_id
            or metadata["extraction_method"] != section.extraction_method):
        raise _reject("Source provenance metadata does not match parsed section.")

    # PostgreSQL's parent FOR UPDATE conflicts with the FK key-share lock for
    # a new conflict. Existing conflict rows are locked below until commit.
    # READ COMMITTED is required so the checks after acquiring locks see writers
    # that committed while we waited. SQLite serializes writers separately.
    connection = await session.connection()
    if connection.dialect.name == "postgresql":
        if await connection.get_isolation_level() != "READ COMMITTED":
            await session.rollback()
            raise _reject("Evidence backfill requires READ COMMITTED isolation.")
        entry = await session.scalar(select(KnowledgeEntry.id).where(
            KnowledgeEntry.id == original[0]).with_for_update())
        if entry is None:
            await session.rollback()
            raise _reject("Knowledge entry no longer exists.")

    # Acquire a version-row write lock before re-reading all source state. This
    # serializes cooperating backfills on both SQLite and PostgreSQL.
    locked = await session.execute(update(SourceDocumentVersion).where(
        SourceDocumentVersion.id == version_id, SourceDocumentVersion.sha256 == original[7],
        SourceDocumentVersion.storage_path == original[6], SourceDocumentVersion.document_id == original_document_id,
        SourceDocumentVersion.parse_status == "succeeded",
    ).values(parse_status=SourceDocumentVersion.parse_status))
    if locked.rowcount != 1:
        await session.rollback()
        raise _reject("Source version changed during verification.")
    revision = await session.scalar(select(KnowledgeRevision).where(
        KnowledgeRevision.id == revision_id).with_for_update().execution_options(populate_existing=True))
    if revision is None or (revision.knowledge_entry_id, revision.content, revision.content_hash,
                            revision.section_path, revision.page_start, revision.page_end) != original[:6] or revision.source_document_version_id != version_id or revision.metadata_json != original_metadata or revision.title != original_title:
        await session.rollback()
        raise _reject("Revision changed during verification.")
    if await _conflict_snapshot(session, original[0], revision_id, lock=True) != conflicts:
        await session.rollback()
        raise _reject("Import conflict history changed during verification.")
    existing = await session.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == revision_id).limit(1))
    if existing is not None:
        await session.rollback()
        return False
    # Do not repurpose a pre-existing block: its provenance might be unrelated.
    occupied = await session.scalar(select(DocumentBlock.id).where(
        DocumentBlock.document_version_id == version_id, DocumentBlock.block_index == index))
    if occupied is not None:
        await session.rollback()
        raise _reject("Source block position is already occupied; manual review required.")
    block = DocumentBlock(id=str(uuid4()), document_version_id=version_id, block_index=index,
                          block_type="text", title=section.title, content=section.content,
                          content_hash=original[2], locator_json=json.dumps({
                              "page_start": section.page_start, "page_end": section.page_end,
                              "section_path": section.section_path, "extraction_method": section.extraction_method,
                              "reconstructed": True, "source_sha256": original[7],
                          }, ensure_ascii=False))
    session.add(block)
    await session.flush()
    session.add(RevisionEvidence(id=str(uuid4()), revision_id=revision_id, document_block_id=block.id, quote=section.content[:500]))
    session.add(EvidenceBackfillAudit(
        id=str(uuid4()), request_id=request_id, actor_kind="unverified_caller",
        revision_id=revision_id, document_version_id=version_id, block_id=block.id,
        # Section paths and extraction labels can themselves contain source
        # text. Retain a digest for correlation, never the locator in the audit.
        source_sha256=original[7], content_hash=original[2],
        locator_json=json.dumps({"sha256": hashlib.sha256(block.locator_json.encode("utf-8")).hexdigest()}),
    ))
    await session.commit()
    return True
