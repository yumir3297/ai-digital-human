from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, NotFoundError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import (
    DocumentBlock,
    ImportBatch,
    ImportConflict,
    ImportJob,
    KnowledgeRevision,
    RevisionEvidence,
    SourceDocument,
    SourceDocumentVersion,
)
from app.schemas.knowledge_workspace import ParsedSection
from app.schemas.knowledge_workspace import ImportConflictResolution
from app.services.knowledge.file_storage import KnowledgeFileStorage
from app.services.knowledge.import_diff import section_identity
from app.services.knowledge.parsers import BaseDocumentParser, parser_for_path
from app.services.knowledge.ocr import parse_pdf_with_optional_ocr

logger = logging.getLogger(__name__)

# Stored errors predate this policy and must never be trusted as messages.
IMPORT_ERROR_MESSAGES = {
    "storage_failed": "Could not store the uploaded file.",
    "parse_failed": "Document import failed.",
    "unsupported_file_type": "Only PDF, JSON, DOCX and XLSX knowledge documents are supported.",
    "insufficient_storage": "Knowledge upload storage is low on free space. New imports are temporarily disabled.",
    "file_too_large": "The upload exceeds the configured file-size limit.",
    "empty_file": "The uploaded file is empty.",
    "invalid_pdf": "The PDF document is invalid or could not be parsed.",
    "encrypted_pdf": "The PDF is password-protected.",
    "pdf_dependency_missing": "PDF parser dependency is unavailable.",
    "docx_dependency_missing": "DOCX parser dependency is unavailable.",
    "xlsx_dependency_missing": "XLSX parser dependency is unavailable.",
    "document_too_large": "文档内容过大，请拆分文件后重试。",
    "invalid_json": "The JSON document is invalid or is not UTF-8.",
    "invalid_json_shape": "JSON knowledge must be an array or contain an entries array.",
    "invalid_docx": "DOCX 文档无法解析，请检查文件。",
    "invalid_xlsx": "XLSX 文件无法解析，请检查文件。",
    "unsupported_docx_structure": "DOCX 包含不支持的结构，请先人工整理后导入。",
    "unsupported_xlsx_structure": "XLSX 包含不支持的结构，请先人工整理后导入。",
    "unsupported_xlsx_formula": "XLSX 包含公式或错误值，请核对并转换为确定的值。",
    "invalid_xlsx_header": "XLSX 表头无效，请先整理。",
    "needs_ocr": "文档需要人工提取或 OCR，请核查后重新导入。",
    "ocr_unavailable": "本地 OCR 不可用，请检查配置或联系管理员。",
    "ocr_busy": "本地 OCR 正忙，请稍后重试。",
    "ocr_timeout": "本地 OCR 超时，请拆分文档或稍后重试。",
    "ocr_failed": "本地 OCR 未能识别该文件，请人工处理后重试。",
    "parse_timeout": "Document parsing exceeded the time limit.",
    "empty_document": "The document contains no knowledge sections.",
    "too_many_pages": "The document has too many pages or parsed sections.",
    "missing_source_version": "The import job has no stored document version.",
    "source_file_missing": "The stored source file is unavailable.",
    "import_lease_lost": "Import lease expired before draft creation.",
    "not_found": "The requested source was not found.",
}


def project_error(value: str | None, messages: dict[str, str], fallback: str) -> str | None:
    if not value:
        return None
    code = value.partition(":")[0]
    if code not in messages:
        code = fallback
    return f"{code}: {messages[code]}"


def import_exception_error(exc: Exception, fallback: str) -> str:
    code = exc.error_code if isinstance(exc, AppError) else fallback
    if code not in IMPORT_ERROR_MESSAGES:
        code = fallback
    return f"{code}: {IMPORT_ERROR_MESSAGES[code]}"
LEASE_SECONDS = 900


@dataclass(slots=True)
class ImportBatchResult:
    id: str
    state: str
    stage: str
    error: str | None
    jobs: list[ImportJob]


class KnowledgeImportService:
    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        storage: KnowledgeFileStorage | None = None,
        parser: BaseDocumentParser | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage or KnowledgeFileStorage(settings)
        self.parser = parser

    async def resolve_conflict(self, conflict_id: str, resolution: ImportConflictResolution) -> None:
        conflict = await self.session.get(ImportConflict, conflict_id)
        if conflict is None:
            raise NotFoundError("Import conflict not found.")
        if conflict.state != "pending":
            raise AppError("This import conflict has already been resolved.", error_code="conflict_already_resolved", status_code=409)
        if conflict.knowledge_entry_id is None:
            raise AppError("This conflict cannot be attached to a knowledge entry.", error_code="invalid_import_conflict", status_code=409)
        entry = await self.session.get(KnowledgeEntry, conflict.knowledge_entry_id)
        if entry is None:
            raise NotFoundError("The conflicted knowledge entry no longer exists.")
        if entry.lock_version != resolution.expected_version:
            raise AppError("The knowledge entry changed. Reload it before resolving the conflict.", error_code="knowledge_version_conflict", status_code=409)

        if resolution.choice == "keep_current":
            conflict.state = "resolved"
            conflict.resolution_json = json.dumps({"choice": resolution.choice}, ensure_ascii=False)
            await self.session.commit()
            return

        incoming = await self.session.get(KnowledgeRevision, conflict.incoming_revision_id)
        if incoming is None:
            raise NotFoundError("The incoming source revision no longer exists.")
        if entry.draft_revision_id != conflict.current_revision_id:
            raise AppError("The current draft changed. Reload it before resolving the conflict.", error_code="knowledge_version_conflict", status_code=409)
        if resolution.choice == "use_incoming":
            revision = incoming
            revision.base_revision_id = entry.published_revision_id
        else:
            if resolution.merged_payload is None:
                raise AppError("A merged revision is required.", error_code="missing_merged_revision")
            payload = resolution.merged_payload
            revision = KnowledgeRevision(
                id=str(uuid4()),
                knowledge_entry_id=entry.id,
                base_revision_id=entry.published_revision_id,
                source_document_version_id=incoming.source_document_version_id,
                title=payload.title,
                category=payload.category,
                content=payload.content,
                source=payload.source,
                aliases="|".join(payload.aliases),
                metadata_json=payload.metadata_json,
                # This is a human-authored draft, not a parser baseline.
                content_hash=None,
                page_start=incoming.page_start,
                page_end=incoming.page_end,
                section_path=incoming.section_path,
            )
            self.session.add(revision)
            await self.session.flush()

        entry.draft_revision_id = revision.id
        entry.title = revision.title
        entry.category = revision.category
        entry.content = revision.content
        entry.source = revision.source
        entry.aliases = revision.aliases
        entry.metadata_json = revision.metadata_json
        entry.lock_version += 1
        conflict.state = "resolved"
        conflict.resolution_json = json.dumps({"choice": resolution.choice, "revision_id": revision.id}, ensure_ascii=False)
        await self.session.commit()

    async def create_import(
        self,
        files: list[UploadFile],
        *,
        document_ids: list[str | None] | None = None,
        idempotency_key: str,
    ) -> ImportBatchResult:
        existing = await self._batch_by_key(idempotency_key)
        if existing is not None:
            return await self.get_batch(existing.id)
        if not files:
            raise AppError("Select at least one file to import.", error_code="empty_upload")
        if len(files) > self.settings.knowledge_import_max_files:
            raise AppError("Too many files in one import batch.", error_code="too_many_files", status_code=413)
        if document_ids is None:
            document_ids = [None] * len(files)
        if len(document_ids) != len(files):
            raise AppError("Each uploaded file must have one document ID slot.", error_code="invalid_document_ids")

        batch = ImportBatch(id=str(uuid4()), idempotency_key=idempotency_key, state="queued")
        self.session.add(batch)
        await self.session.flush()
        jobs: list[ImportJob] = []
        seen_versions: set[tuple[str, str]] = set()
        stored_paths: list[Path] = []

        for index, (upload, document_id) in enumerate(zip(files, document_ids, strict=True)):
            job = ImportJob(
                id=str(uuid4()),
                batch_id=batch.id,
                idempotency_key=f"{batch.id}:{index}",
                original_filename=self.storage._display_filename(upload.filename or "upload"),
                item_index=index,
                state="queued",
                stage="queued",
            )
            stored = None
            try:
                stored = await self.storage.store(upload)
                stored_paths.append(stored.path)
                if document_id:
                    document = await self.session.get(SourceDocument, document_id)
                    if document is None:
                        raise NotFoundError("The source document was not found.")
                else:
                    document = SourceDocument(id=str(uuid4()), name=stored.original_filename)
                    self.session.add(document)
                    await self.session.flush()

                version = await self._version_by_hash(document.id, stored.sha256)
                version_key = (document.id, stored.sha256)
                if version is None:
                    previous = await self._latest_version(document.id)
                    version = SourceDocumentVersion(
                        id=str(uuid4()),
                        document_id=document.id,
                        previous_version_id=previous.id if previous else None,
                        sha256=stored.sha256,
                        storage_path=str(stored.path.relative_to(self.storage.root)),
                        original_filename=stored.original_filename,
                        mime_type=stored.mime_type,
                        parse_status="queued",
                    )
                    self.session.add(version)
                    await self.session.flush()
                elif version.parse_status == "succeeded" or version_key in seen_versions:
                    job.state = "succeeded"
                    job.stage = "unchanged"
                    job.document_version_id = version.id
                    stored.path.unlink(missing_ok=True)
                    stored_paths.remove(stored.path)
                    jobs.append(job)
                    self.session.add(job)
                    seen_versions.add(version_key)
                    continue
                else:
                    active_job = await self.session.execute(
                        select(ImportJob.id).where(
                            ImportJob.document_version_id == version.id,
                            ImportJob.state.in_(["queued", "processing"]),
                        ).limit(1)
                    )
                    if active_job.scalar_one_or_none() is not None:
                        job.state = "succeeded"
                        job.stage = "unchanged_pending"
                        stored.path.unlink(missing_ok=True)
                        stored_paths.remove(stored.path)
                    else:
                        version.parse_status = "queued"
                        version.parse_error = None
                job.document_version_id = version.id
                seen_versions.add(version_key)
            except AppError as exc:
                if stored is not None:
                    stored.path.unlink(missing_ok=True)
                    if stored.path in stored_paths:
                        stored_paths.remove(stored.path)
                job.state = "failed"
                job.error = import_exception_error(exc, "storage_failed")
                job.stage = job.error.partition(":")[0]
            except Exception:
                if stored is not None:
                    stored.path.unlink(missing_ok=True)
                    if stored.path in stored_paths:
                        stored_paths.remove(stored.path)
                job.state = "failed"
                job.stage = "storage_failed"
                job.error = import_exception_error(Exception(), "storage_failed")
            self.session.add(job)
            jobs.append(job)

        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            for path in stored_paths:
                path.unlink(missing_ok=True)
            raced = await self._batch_by_key(idempotency_key)
            if raced is None:
                raise
            return await self.get_batch(raced.id)
        except Exception:
            await self.session.rollback()
            for path in stored_paths:
                path.unlink(missing_ok=True)
            raise
        await self.session.refresh(batch)
        await self._refresh_batch_state(batch.id)
        return await self.get_batch(batch.id)

    async def run_import(self, job_id: str) -> None:
        owner = str(uuid4())
        now = datetime.now(UTC)
        claim = await self.session.execute(
            update(ImportJob)
            .where(
                ImportJob.id == job_id,
                or_(
                    ImportJob.state == "queued",
                    (ImportJob.state == "processing") & (ImportJob.lease_until < now),
                ),
            )
            .values(
                state="processing",
                stage="parsing",
                lease_owner=owner,
                lease_until=now + timedelta(seconds=LEASE_SECONDS),
                error=None,
            )
        )
        await self.session.commit()
        if claim.rowcount != 1:
            return

        try:
            job = await self.session.get(ImportJob, job_id)
            if job is None or job.document_version_id is None:
                raise AppError("The import job has no stored document version.", error_code="missing_source_version")
            version = await self.session.get(SourceDocumentVersion, job.document_version_id)
            if version is None:
                raise NotFoundError("The stored source document version was not found.")
            stored_path = (self.storage.root / version.storage_path).resolve()
            if not stored_path.is_relative_to(self.storage.root.resolve()) or not stored_path.is_file():
                raise AppError("The stored source file is unavailable.", error_code="source_file_missing", status_code=404)
            parser = self.parser or parser_for_path(stored_path, max_pages=self.settings.knowledge_import_max_pages)
            try:
                parse = (lambda: parse_pdf_with_optional_ocr(parser, stored_path, self.settings)) if stored_path.suffix.lower() == ".pdf" and self.parser is None else (lambda: parser.parse(stored_path))
                sections = await asyncio.wait_for(
                    asyncio.to_thread(parse),
                    timeout=self.settings.knowledge_import_parse_timeout_seconds,
                )
            except TimeoutError as exc:
                raise AppError("Document parsing exceeded the time limit.", error_code="parse_timeout", status_code=422) from exc
            if not sections:
                raise AppError("The document contains no knowledge sections.", error_code="empty_document", status_code=422)
            if len(sections) > self.settings.knowledge_import_max_pages:
                raise AppError("The document has too many parsed sections.", error_code="too_many_pages", status_code=413)
            await self.session.rollback()
            await self._save_drafts(job_id, owner, sections)
        except Exception as exc:
            await self.session.rollback()
            await self._mark_failed(job_id, owner, exc)
            logger.warning("Knowledge import job %s failed", job_id)

    async def _save_drafts(self, job_id: str, owner: str, sections: list[ParsedSection]) -> None:
        await self.session.begin()
        # Fence the lease inside the same write transaction as all imported rows.
        # A stale worker must not write after another worker has reclaimed the job.
        claim = await self.session.execute(update(ImportJob).where(
            ImportJob.id == job_id, ImportJob.lease_owner == owner,
            ImportJob.state == "processing", ImportJob.lease_until > datetime.now(UTC),
        ).values(stage="saving"))
        if claim.rowcount != 1:
            raise AppError("Import lease expired before draft creation.", error_code="import_lease_lost", status_code=409)
        job = await self.session.get(ImportJob, job_id)
        version = await self.session.get(SourceDocumentVersion, job.document_version_id)
        if version is None:
            raise NotFoundError("The source document version no longer exists.")
        source_revisions_result = await self.session.execute(
            select(KnowledgeRevision)
            .join(SourceDocumentVersion, KnowledgeRevision.source_document_version_id == SourceDocumentVersion.id)
            # Human edits retain their source pointer for audit, but are not
            # source-derived baselines for automatic reimport matching.
            .where(SourceDocumentVersion.document_id == version.document_id, KnowledgeRevision.content_hash.is_not(None))
            .order_by(KnowledgeRevision.created_at.desc())
        )
        previous_by_identity: dict[str, KnowledgeRevision] = {}
        # Older versions assigned a content hash to human merges. Exclude the
        # revision IDs recorded by conflict resolution, including legacy rows
        # that predate document-block evidence. Never infer source status from
        # the hash alone for those known human-authored revisions.
        resolutions = await self.session.scalars(
            select(ImportConflict.resolution_json).where(
                ImportConflict.state == "resolved", ImportConflict.resolution_json.is_not(None)
            )
        )
        merged_revision_ids: set[str] = set()
        for raw in resolutions:
            try:
                resolution = json.loads(raw)
                if isinstance(resolution, dict) and resolution.get("choice") == "merge" and isinstance(resolution.get("revision_id"), str):
                    merged_revision_ids.add(resolution["revision_id"])
            except (TypeError, ValueError):
                continue
        for previous_revision in source_revisions_result.scalars().all():
            if previous_revision.id in merged_revision_ids:
                continue
            identity = self._revision_identity(previous_revision)
            if identity and identity not in previous_by_identity:
                previous_by_identity[identity] = previous_revision

        # Lock every existing target in a stable order before processing source
        # order, so concurrent imports cannot acquire the same entries in
        # opposite orders. Re-read under the lock before deciding conflicts.
        target_ids = sorted({
            previous_by_identity[identity].knowledge_entry_id
            for section in sections
            if (identity := self._section_identity(section)) in previous_by_identity
        })
        locked_entries = {}
        for entry_id in target_ids:
            entry = await self.session.scalar(
                select(KnowledgeEntry).where(KnowledgeEntry.id == entry_id)
                .with_for_update().execution_options(populate_existing=True)
            )
            if entry is not None:
                locked_entries[entry_id] = entry

        blocks_by_index: dict[int, DocumentBlock] = {}
        for index, section in enumerate(sections, start=1):
            content_hash = hashlib.sha256(section.content.encode("utf-8")).hexdigest()
            block = DocumentBlock(
                id=str(uuid4()), document_version_id=version.id, block_index=index,
                block_type=section.content_type, title=section.title, content=section.content,
                content_hash=content_hash,
                locator_json=json.dumps({"page_start": section.page_start, "page_end": section.page_end,
                                         "section_path": section.section_path,
                                         "extraction_method": section.extraction_method,
                                         **section.locator}, ensure_ascii=False),
            )
            self.session.add(block)
            blocks_by_index[index] = block
        await self.session.flush()

        for index, section in enumerate(sections, start=1):
            identity = self._section_identity(section)
            content_hash = hashlib.sha256(section.content.encode("utf-8")).hexdigest()
            previous_revision = previous_by_identity.get(identity)
            entry = (
                locked_entries.get(previous_revision.knowledge_entry_id)
                if previous_revision is not None
                else None
            )
            if previous_revision is not None and previous_revision.content_hash == content_hash:
                continue

            source_suffix = f" p.{section.page_start}" if section.page_start else ""
            source = (version.original_filename[: 255 - len(source_suffix)] + source_suffix)[:255]
            if entry is None:
                entry = KnowledgeEntry(
                    title=section.title,
                    category="待分类",
                    content=section.content,
                    source=source,
                    aliases="",
                    lock_version=1,
                )
                self.session.add(entry)
                await self.session.flush()
            revision = KnowledgeRevision(
                id=str(uuid4()),
                knowledge_entry_id=entry.id,
                base_revision_id=entry.published_revision_id,
                title=section.title,
                category="待分类",
                content=section.content,
                source=source,
                aliases="",
                metadata_json=json.dumps(
                    {
                        "source_document_id": version.document_id,
                        "sha256": version.sha256,
                        "section_identity": identity,
                        "stable_id": section.stable_id,
                        "extraction_method": section.extraction_method,
                        "content_type": section.content_type,
                        "source_locator": section.locator,
                    },
                    ensure_ascii=False,
                ),
                source_document_version_id=version.id,
                content_hash=content_hash,
                page_start=section.page_start,
                page_end=section.page_end,
                section_path=section.section_path,
            )
            self.session.add(revision)
            await self.session.flush()
            self.session.add(RevisionEvidence(id=str(uuid4()), revision_id=revision.id,
                                              document_block_id=blocks_by_index[index].id, quote=section.content[:500]))
            if previous_revision is not None and entry.draft_revision_id not in {
                None,
                previous_revision.id,
            }:
                self.session.add(
                    ImportConflict(
                        id=str(uuid4()),
                        job_id=job.id,
                        knowledge_entry_id=entry.id,
                        current_revision_id=entry.draft_revision_id,
                        incoming_revision_id=revision.id,
                        kind="content_changed",
                        state="pending",
                    )
                )
            else:
                entry.title = revision.title
                entry.category = revision.category
                entry.content = revision.content
                entry.source = revision.source
                entry.draft_revision_id = revision.id
                entry.lock_version += 1
        version.parse_status = "succeeded"
        version.parse_error = None
        job.state = "succeeded"
        job.stage = "drafts_created"
        job.error = None
        job.lease_owner = None
        job.lease_until = None
        await self.session.commit()
        await self._refresh_batch_state(job.batch_id)

    @staticmethod
    def _section_identity(section: ParsedSection) -> str:
        return section_identity(section)

    @staticmethod
    def _revision_identity(revision: KnowledgeRevision) -> str:
        if revision.metadata_json:
            try:
                identity = json.loads(revision.metadata_json).get("section_identity")
                if identity:
                    return str(identity).strip().casefold()
            except (json.JSONDecodeError, AttributeError):
                pass
        try:
            stable_id = json.loads(revision.metadata_json or "{}").get("stable_id")
        except (json.JSONDecodeError, AttributeError):
            stable_id = None
        if stable_id:
            return f"id:{str(stable_id).strip().casefold()}"
        return section_identity(ParsedSection(title=revision.title, content=revision.content, section_path=revision.section_path))

    async def _mark_failed(self, job_id: str, owner: str, error: Exception) -> None:
        error_message = import_exception_error(error, "parse_failed")
        error_code = error_message.partition(":")[0]
        stage = "needs_ocr" if error_code == "needs_ocr" else "failed"
        # Claim failure in the same transaction as the version update. A read
        # followed by an ORM write would allow a reclaimed lease to be clobbered.
        result = await self.session.execute(
            update(ImportJob)
            .where(ImportJob.id == job_id, ImportJob.state == "processing",
                   ImportJob.lease_owner == owner, ImportJob.lease_until > datetime.now(UTC))
            .values(state="failed", stage=stage, error=error_message,
                    lease_owner=None, lease_until=None)
            .returning(ImportJob.batch_id, ImportJob.document_version_id)
        )
        claimed = result.one_or_none()
        if claimed is None:
            await self.session.rollback()
            return
        batch_id, version_id = claimed
        if version_id:
            version = await self.session.get(SourceDocumentVersion, version_id)
            if version is not None and version.parse_status != "succeeded":
                version.parse_status = stage
                version.parse_error = error_message
        await self.session.commit()
        await self._refresh_batch_state(batch_id)

    async def get_batch(self, batch_id: str) -> ImportBatchResult:
        batch = await self.session.get(ImportBatch, batch_id)
        if batch is None:
            raise NotFoundError("Import batch not found.")
        result = await self.session.execute(
            select(ImportJob)
            .where(ImportJob.batch_id == batch_id)
            .order_by(ImportJob.item_index.asc())
        )
        jobs = list(result.scalars().all())
        state = self._aggregate_state(jobs)
        stage = "queued" if state == "queued" else "completed" if state in {"succeeded", "partial", "failed"} else "processing"
        error = "; ".join(job.error for job in jobs if job.error) or None
        return ImportBatchResult(batch.id, state, stage, error, jobs)

    async def list_recent_batches(self, limit: int = 20) -> list[ImportBatchResult]:
        result = await self.session.execute(
            select(ImportBatch.id).order_by(ImportBatch.created_at.desc()).limit(max(1, min(limit, 50)))
        )
        return [await self.get_batch(batch_id) for batch_id in result.scalars().all()]

    async def retry_batch(self, batch_id: str) -> ImportBatchResult:
        batch = await self.session.get(ImportBatch, batch_id)
        if batch is None:
            raise NotFoundError("Import batch not found.")
        await self.session.execute(
            update(ImportJob)
            .where(ImportJob.batch_id == batch_id, ImportJob.state == "failed")
            .values(state="queued", stage="queued", error=None)
        )
        jobs_result = await self.session.execute(select(ImportJob).where(ImportJob.batch_id == batch_id))
        for job in jobs_result.scalars().all():
            if job.state == "queued" and job.document_version_id:
                version = await self.session.get(SourceDocumentVersion, job.document_version_id)
                if version is not None:
                    version.parse_status = "queued"
                    version.parse_error = None
        batch.state = "queued"
        batch.error = None
        await self.session.commit()
        return await self.get_batch(batch_id)

    async def pending_job_ids(self) -> list[str]:
        now = datetime.now(UTC)
        result = await self.session.execute(
            select(ImportJob.id)
            .where(
                or_(
                    ImportJob.state == "queued",
                    (ImportJob.state == "processing") & (ImportJob.lease_until < now),
                )
            )
            .order_by(ImportJob.created_at)
            .limit(20)
        )
        return list(result.scalars().all())

    async def _refresh_batch_state(self, batch_id: str | None) -> None:
        if batch_id is None:
            return
        batch = await self.session.get(ImportBatch, batch_id)
        if batch is None:
            return
        result = await self.session.execute(select(ImportJob).where(ImportJob.batch_id == batch_id))
        jobs = list(result.scalars().all())
        batch.state = self._aggregate_state(jobs)
        batch.error = "; ".join(project_error(job.error, IMPORT_ERROR_MESSAGES, "parse_failed") for job in jobs if job.error) or None
        await self.session.commit()

    @staticmethod
    def _aggregate_state(jobs: list[ImportJob]) -> str:
        if not jobs or all(job.state == "queued" for job in jobs):
            return "queued"
        if any(job.state in {"queued", "processing"} for job in jobs):
            return "processing"
        succeeded = any(job.state == "succeeded" for job in jobs)
        failed = any(job.state == "failed" for job in jobs)
        if succeeded and failed:
            return "partial"
        return "failed" if failed else "succeeded"

    async def _batch_by_key(self, idempotency_key: str) -> ImportBatch | None:
        result = await self.session.execute(
            select(ImportBatch).where(ImportBatch.idempotency_key == idempotency_key)
        )
        return result.scalar_one_or_none()

    async def _version_by_hash(self, document_id: str, sha256: str) -> SourceDocumentVersion | None:
        result = await self.session.execute(
            select(SourceDocumentVersion).where(
                SourceDocumentVersion.document_id == document_id,
                SourceDocumentVersion.sha256 == sha256,
            )
        )
        return result.scalar_one_or_none()

    async def _latest_version(self, document_id: str) -> SourceDocumentVersion | None:
        result = await self.session.execute(
            select(SourceDocumentVersion)
            .where(SourceDocumentVersion.document_id == document_id)
            .order_by(SourceDocumentVersion.created_at.desc(), SourceDocumentVersion.id.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()
