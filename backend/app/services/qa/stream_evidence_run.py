from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from app.services.llm.types import EvidenceGap
from app.services.qa.evidence_retrieval import build_sources, retrieve_evidence
from app.services.qa.stream_events import StreamEvent
from app.services.rag.base import BaseRAGService, RetrievedDocument, RetrievalScope

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class StreamEvidenceOutcome:
    documents: list[RetrievedDocument]
    sources: list[dict]
    error_event: StreamEvent | None = None
    gap_reason: EvidenceGap | None = None


class StreamEvidenceRun:
    """Own one request's FAQ/RAG evidence selection."""

    def __init__(
        self,
        *,
        rag_service: BaseRAGService,
        query: str,
        normalized_query: str,
        scope: RetrievalScope | None,
        faq_documents: list[RetrievedDocument] | None,
        epoch_is_current: Callable[[], Awaitable[bool]],
        max_documents: int = 5,
        retrieval_degraded: bool = False,
        recover_retrieval: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self.rag_service = rag_service
        self.query = query
        self.normalized_query = normalized_query
        self.scope = scope
        self.faq_documents = faq_documents
        self.epoch_is_current = epoch_is_current
        self.max_documents = max_documents
        self.retrieval_degraded = retrieval_degraded
        self.recover_retrieval = recover_retrieval
        self.outcome: StreamEvidenceOutcome | None = None

    async def events(self) -> AsyncIterator[StreamEvent]:
        gap_reason = None
        if self.faq_documents is not None:
            yield StreamEvent(type="status", data={"text": "正在按你的讲解方式改写..."})
            documents = self.faq_documents[:self.max_documents]
            sources = build_sources(documents)
        else:
            yield StreamEvent(type="status", data={"text": "正在检索景区知识..."})
            try:
                evidence = await retrieve_evidence(
                    self.rag_service,
                    query=self.query,
                    normalized_query=self.normalized_query,
                    scope=self.scope,
                    max_documents=self.max_documents,
                )
                documents, sources = evidence.documents, evidence.sources
                if not documents:
                    degraded = (
                        self.retrieval_degraded
                        or getattr(self.rag_service, "last_mode", None) == "fallback:vector_error"
                    )
                    gap_reason = "retrieval_unavailable" if degraded else "no_results"
            except Exception:
                logger.exception("Knowledge retrieval failed")
                if self.recover_retrieval is not None:
                    await self.recover_retrieval()
                documents, sources = [], []
                gap_reason = "retrieval_unavailable"
        if not await self.epoch_is_current():
            self.outcome = StreamEvidenceOutcome(documents=[], sources=[], error_event=self._stale_event())
            yield self.outcome.error_event
            return

        self.outcome = StreamEvidenceOutcome(documents=documents, sources=sources, gap_reason=gap_reason)

    @staticmethod
    def _stale_event() -> StreamEvent:
        return StreamEvent(type="error", data={"message": "知识内容已更新，请重新提问。"})
