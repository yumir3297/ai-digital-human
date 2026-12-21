from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import require_admin_token
from app.core.config import Settings
from app.core.deps import get_app_settings, get_db_session
from app.core.exceptions import AppError, NotFoundError
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import ImportConflict, KnowledgeRevision, RevisionSubjectLink, SourceDocumentVersion, UnderstandingRun
from app.schemas.knowledge_workspace import (
    ImportBatchRead,
    ImportConflictRead,
    ImportConflictResolution,
    ImportJobRead,
    KnowledgeRevisionRead,
    RevisionSubjectLinkCreate,
    UnderstandingRunRead,
)
from app.services.knowledge.imports import IMPORT_ERROR_MESSAGES, ImportBatchResult, KnowledgeImportService, project_error
from app.services.knowledge.understanding import UNDERSTANDING_ERROR_MESSAGES, KnowledgeUnderstandingService

router = APIRouter(dependencies=[Depends(require_admin_token)])

# Include current and historical import stages; unknown stored values are not
# safe to expose because older upload handlers wrote error codes directly.
IMPORT_STAGES = frozenset({
    "queued", "extracting", "parsing", "saving", "unchanged", "unchanged_pending",
    "drafts_created", "processing", "completed", "succeeded", "failed", "needs_ocr",
}) | IMPORT_ERROR_MESSAGES.keys()


def _import_stage_read(stage: str) -> str:
    return stage if stage in IMPORT_STAGES else "failed"


@router.post("/revisions/{revision_id}/evidence-backfill")
async def backfill_evidence_gate(
    revision_id: str,
    settings: Settings = Depends(get_app_settings),
) -> None:
    """Reserve an authenticated endpoint without enabling experimental writes."""
    if not settings.knowledge_evidence_backfill_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    # Do not invoke the experimental service until provenance, audit retention,
    # lock ordering and failure handling have passed their release gates.
    raise HTTPException(status_code=503, detail="Evidence backfill is not available")


async def _to_read(batch: ImportBatchResult, session: AsyncSession) -> ImportBatchRead:
    jobs: list[ImportJobRead] = []
    for job in batch.jobs:
        version = (
            await session.get(SourceDocumentVersion, job.document_version_id)
            if job.document_version_id is not None
            else None
        )
        revision_result = await session.execute(
            select(KnowledgeRevision.knowledge_entry_id).where(
                KnowledgeRevision.source_document_version_id == job.document_version_id
            )
        ) if job.document_version_id else None
        conflict_result = await session.execute(
            select(ImportConflict).where(ImportConflict.job_id == job.id).order_by(ImportConflict.created_at)
        )
        conflicts = []
        for conflict in conflict_result.scalars().all():
            current = await session.get(KnowledgeRevision, conflict.current_revision_id) if conflict.current_revision_id else None
            incoming = await session.get(KnowledgeRevision, conflict.incoming_revision_id) if conflict.incoming_revision_id else None
            conflicts.append(
                ImportConflictRead(
                    id=conflict.id,
                    knowledge_entry_id=conflict.knowledge_entry_id,
                    current_revision_id=conflict.current_revision_id,
                    incoming_revision_id=conflict.incoming_revision_id,
                    kind=conflict.kind,
                    state=conflict.state,
                    current_revision=_revision_read(current),
                    incoming_revision=_revision_read(incoming),
                )
            )
        jobs.append(
            ImportJobRead(
                id=job.id,
                filename=job.original_filename,
                document_id=version.document_id if version else None,
                document_version_id=job.document_version_id,
                state=job.state,
                stage=_import_stage_read(job.stage),
                error=project_error(job.error, IMPORT_ERROR_MESSAGES, "parse_failed"),
                knowledge_entry_ids=sorted(set(revision_result.scalars().all())) if revision_result else [],
                conflicts=conflicts,
            )
        )
    error = "; ".join(job.error for job in jobs if job.error) or None
    return ImportBatchRead(id=batch.id, state=batch.state, stage=batch.stage, error=error, jobs=jobs)


def _revision_read(revision: KnowledgeRevision | None) -> KnowledgeRevisionRead | None:
    if revision is None:
        return None
    return KnowledgeRevisionRead(
        id=revision.id,
        knowledge_entry_id=revision.knowledge_entry_id,
        title=revision.title,
        category=revision.category,
        content=revision.content,
        source=revision.source,
        aliases=[item for item in revision.aliases.split("|") if item],
        metadata_json=revision.metadata_json,
        created_at=revision.created_at,
    )


def _understanding_read(run: UnderstandingRun) -> UnderstandingRunRead:
    return UnderstandingRunRead(
        id=run.id,
        document_version_id=run.document_version_id,
        state=run.state,
        model=run.model,
        prompt_version=run.prompt_version,
        output_json=run.output_json,
        error=project_error(run.error, UNDERSTANDING_ERROR_MESSAGES, "understanding_failed"),
        created_at=run.created_at,
        completed_at=run.completed_at,
    )


@router.post("/", response_model=ImportBatchRead, status_code=status.HTTP_202_ACCEPTED)
async def create_import(
    files: Annotated[list[UploadFile], File()],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)],
    document_ids: Annotated[list[str] | None, Form()] = None,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> ImportBatchRead:
    normalized_ids = [value or None for value in document_ids] if document_ids else None
    service = KnowledgeImportService(session, settings)
    result = await service.create_import(files, document_ids=normalized_ids, idempotency_key=idempotency_key)
    return await _to_read(result, session)


@router.get("/recent", response_model=list[ImportBatchRead])
async def list_recent_import_batches(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> list[ImportBatchRead]:
    batches = await KnowledgeImportService(session, settings).list_recent_batches()
    return [await _to_read(batch, session) for batch in batches]


@router.get("/{batch_id}", response_model=ImportBatchRead)
async def get_import_batch(
    batch_id: str,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> ImportBatchRead:
    batch = await KnowledgeImportService(session, settings).get_batch(batch_id)
    return await _to_read(batch, session)


@router.post("/{batch_id}/retry", response_model=ImportBatchRead, status_code=status.HTTP_202_ACCEPTED)
async def retry_import_batch(
    batch_id: str,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> ImportBatchRead:
    batch = await KnowledgeImportService(session, settings).retry_batch(batch_id)
    return await _to_read(batch, session)


@router.post("/conflicts/{conflict_id}/resolve")
async def resolve_import_conflict(
    conflict_id: str,
    payload: ImportConflictResolution,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, str]:
    await KnowledgeImportService(session, settings).resolve_conflict(conflict_id, payload)
    return {"state": "resolved"}


@router.post("/documents/{document_version_id}/understand", response_model=UnderstandingRunRead, status_code=status.HTTP_202_ACCEPTED)
async def understand_document(
    document_version_id: str,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> UnderstandingRunRead:
    run = await KnowledgeUnderstandingService(session, settings).understand_document(document_version_id)
    return _understanding_read(run)


@router.get("/understanding/{run_id}", response_model=UnderstandingRunRead)
async def get_understanding_run(run_id: str, session: AsyncSession = Depends(get_db_session)) -> UnderstandingRunRead:
    run = await session.get(UnderstandingRun, run_id)
    if run is None:
        raise NotFoundError("Knowledge understanding run not found.")
    return _understanding_read(run)


@router.post("/understanding/{run_id}/create-drafts", status_code=status.HTTP_201_CREATED)
async def create_understanding_drafts(
    run_id: str,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, list[int]]:
    revisions = await KnowledgeUnderstandingService(session, settings).create_drafts(run_id)
    return {"knowledge_entry_ids": [revision.knowledge_entry_id for revision in revisions]}


@router.post("/revisions/{revision_id}/subjects", status_code=status.HTTP_201_CREATED)
async def link_revision_subject(
    revision_id: str,
    payload: RevisionSubjectLinkCreate,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    revision = await session.get(KnowledgeRevision, revision_id)
    subject = await session.get(KnowledgeEntry, payload.subject_entry_id)
    if revision is None:
        raise NotFoundError("Knowledge revision not found.")
    if subject is None or subject.category != "景点信息" or subject.withdrawn_at is not None:
        raise AppError("The selected subject must be an active attraction knowledge entry.", error_code="invalid_subject", status_code=422)
    existing = await session.scalar(
        select(RevisionSubjectLink.id).where(
            RevisionSubjectLink.revision_id == revision.id,
            RevisionSubjectLink.subject_entry_id == subject.id,
        )
    )
    if existing is None:
        from uuid import uuid4

        session.add(RevisionSubjectLink(id=str(uuid4()), revision_id=revision.id, subject_entry_id=subject.id))
        await session.commit()
    return {"state": "linked"}
