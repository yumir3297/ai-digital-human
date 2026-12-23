from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator

from app.schemas.chat import ConversationContext
from app.services.llm.types import EvidenceGap, EvidenceGapReply, LLMStreamEvent
from app.services.rag.base import RetrievedDocument


class BaseLLMService(ABC):
    @abstractmethod
    async def stream_generate(
        self,
        query: str,
        documents: list[RetrievedDocument],
        *,
        persona: str | None = None,
        audience: str | None = None,
        memory: str | None = None,
        active_subject: str | None = None,
    ) -> AsyncGenerator[LLMStreamEvent, None]:
        """Yield answer chunks for the current query."""

    @abstractmethod
    async def respond_to_evidence_gap(
        self,
        query: str,
        *,
        reason: EvidenceGap,
        active_subject: str | None,
        context: ConversationContext | None,
        persona: str | None,
        audience: str | None,
    ) -> EvidenceGapReply:
        """Offer a clarification or verification step without making scenic claims."""
