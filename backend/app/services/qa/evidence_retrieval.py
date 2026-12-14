from __future__ import annotations

from dataclasses import dataclass

from app.services.llm.prompt_builder import evidence_id_for, select_evidence_documents
from app.services.rag.base import BaseRAGService, RetrievedDocument, RetrievalScope


@dataclass(slots=True)
class RetrievedEvidence:
    documents: list[RetrievedDocument]
    sources: list[dict]


def build_evidence_sources(documents: list[RetrievedDocument]) -> list[dict]:
    """Name the given evidence documents in prompt order.

    This is the single source of truth for SSE source numbering: callers pass
    the same documents that the prompt builder will render, and each source
    keeps the prompt's 1-based position.
    """
    return [
        {
            "evidence_id": evidence_id_for(index),
            "title": document.title.strip() or "未命名资料",
            "snippet": document.snippet,
            "source": document.source.strip() or "未标注来源",
            "score": document.score,
            "entry_id": document.entry_id,
            "revision_id": document.revision_id,
            "chunk_id": document.chunk_id,
        }
        for index, document in enumerate(documents, start=1)
    ]


def align_evidence(
    documents: list[RetrievedDocument],
    sources: list[dict],
    max_documents: int | None,
) -> tuple[list[RetrievedDocument], list[dict]]:
    """Truncate documents and sources together, or rebuild sources if they drift.

    ``max_documents`` must come from the prompt builder that will render these
    documents. ``None`` means no prompt builder exists, so no limit is invented.
    """
    selected = select_evidence_documents(documents, max_documents)
    if len(sources) == len(documents):
        return selected, list(sources[: len(selected)])
    # Never expose source ids for evidence the prompt will not contain.
    return selected, build_evidence_sources(selected)


async def retrieve_evidence(
    rag_service: BaseRAGService,
    *,
    query: str,
    normalized_query: str,
    scope: RetrievalScope | None,
    max_documents: int | None = None,
) -> RetrievedEvidence:
    documents = await rag_service.retrieve(
        query,
        normalized_query=normalized_query,
        scope=scope,
    )
    selected = select_evidence_documents(documents, max_documents)
    return RetrievedEvidence(
        documents=selected,
        sources=build_evidence_sources(selected),
    )
