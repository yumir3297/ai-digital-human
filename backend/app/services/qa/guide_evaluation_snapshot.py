"""Read-only evidence snapshot for offline evaluation, not a publication gate."""
from __future__ import annotations

import hashlib
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision


class EvidenceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    entry_id: int = Field(gt=0)
    revision_id: str = Field(min_length=1, max_length=36)
    chunk_id: str = Field(min_length=1, max_length=120)


class EvidenceSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    reference: EvidenceReference
    title: str
    source: str
    content: str
    content_sha256: str
    captured_at: datetime


async def snapshot_published_evidence(
    session: AsyncSession, references: list[EvidenceReference], *, captured_at: datetime,
) -> list[EvidenceSnapshot]:
    """Capture exact current published chunks or reject the entire request.

    This does not authenticate a reviewer or verify factual support. Callers
    must explicitly authorize storage/use of source text and independently
    review its provenance and claims. No model calls are made here.
    """
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise ValueError("captured_at must be timezone-aware")
    keys = [(r.entry_id, r.revision_id, r.chunk_id) for r in references]
    if not keys or len(set(keys)) != len(keys) or len(keys) > 100:
        raise ValueError("provide 1 to 100 distinct evidence references")
    snapshots = []
    # One statement provides a single database statement snapshot, rather than
    # combining rows read before and after a concurrent publication change.
    rows = (await session.execute(
        select(KnowledgeEntry.id, KnowledgeRevision.id, KnowledgeChunk.chunk_id,
               KnowledgeChunk.content, KnowledgeChunk.source, KnowledgeRevision.title, KnowledgeRevision.source)
        .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeChunk.revision_id)
        .join(KnowledgeEntry, KnowledgeEntry.id == KnowledgeChunk.source_entry_id)
        .where(KnowledgeEntry.id.in_({r.entry_id for r in references}),
               KnowledgeEntry.withdrawn_at.is_(None),
               KnowledgeEntry.published_revision_id == KnowledgeRevision.id,
               KnowledgeRevision.knowledge_entry_id == KnowledgeEntry.id,
               KnowledgeChunk.chunk_id.in_({r.chunk_id for r in references}))
    )).all()
    indexed = {(entry, revision, chunk): (content, source, title, revision_source)
               for entry, revision, chunk, content, source, title, revision_source in rows}
    for ref in references:
        row = indexed.get((ref.entry_id, ref.revision_id, ref.chunk_id))
        if row is None:
            raise ValueError(f"evidence is not currently published: {ref.chunk_id}")
        content, source, title, revision_source = row
        if not content.strip() or not source.strip() or source != revision_source:
            raise ValueError(f"invalid evidence content or source: {ref.chunk_id}")
        snapshots.append(EvidenceSnapshot(reference=ref, title=title, source=source, content=content,
                                          content_sha256=hashlib.sha256(content.encode("utf-8")).hexdigest(),
                                          captured_at=captured_at))
    return snapshots
