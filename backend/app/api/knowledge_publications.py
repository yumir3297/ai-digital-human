from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import require_admin_token
from app.core.deps import get_db_session
from app.schemas.knowledge_workspace import PublicationCreate, PublicationRead
from app.services.knowledge.publication import KnowledgePublicationService, publication_error_for_output

router = APIRouter(dependencies=[Depends(require_admin_token)])


def _to_read(job) -> PublicationRead:
    return PublicationRead(
        id=job.id,
        state=job.state,
        error=publication_error_for_output(job.error) if job.state == "failed" else job.error,
    )


async def _to_read_with_items(job, service: KnowledgePublicationService) -> PublicationRead:
    read = _to_read(job)
    read.items = [item.to_read() for item in await service.load_publication_items_for_output(job.id)]
    return read


@router.post("/", response_model=PublicationRead, status_code=status.HTTP_202_ACCEPTED)
async def create_publication(
    payload: PublicationCreate,
    session: AsyncSession = Depends(get_db_session),
) -> PublicationRead:
    service = KnowledgePublicationService(session)
    job = await service.create_publication(
        payload.items,
        idempotency_key=payload.idempotency_key,
    )
    return await _to_read_with_items(job, service)


@router.get("/{job_id}", response_model=PublicationRead)
async def get_publication(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> PublicationRead:
    service = KnowledgePublicationService(session)
    return await _to_read_with_items(await service.get_publication(job_id), service)


@router.post("/{job_id}/retry", response_model=PublicationRead, status_code=status.HTTP_202_ACCEPTED)
async def retry_publication(
    job_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> PublicationRead:
    service = KnowledgePublicationService(session)
    return await _to_read_with_items(await service.retry_publication(job_id), service)
