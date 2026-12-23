from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import aclosing

from app.schemas.chat import ChatRequest
from app.services.emotion import EmotionLabel, EmotionResponsePolicy
from app.services.llm.base import BaseLLMService
from app.services.llm.types import EvidenceGap
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.stream_events import StreamEvent

logger = logging.getLogger(__name__)


class NoEvidenceAnswerHandler:
    """Turn an evidence gap into a contextual reply without scenic claims."""

    def __init__(
        self,
        *,
        fast_path_answer_factory,
        llm_service: BaseLLMService,
        epoch_is_current: Callable[[int | None], Awaitable[bool]],
        llm_provider_name: str,
        blind_spot_tracker=None,
    ) -> None:
        self.fast_path_answer_factory = fast_path_answer_factory
        self.llm_service = llm_service
        self.epoch_is_current = epoch_is_current
        self.blind_spot_tracker = blind_spot_tracker
        self.llm_provider_name = llm_provider_name

    async def events(
        self,
        *,
        request: ChatRequest,
        normalized_query: str,
        start: float,
        resolved: ResolvedInteraction,
        response_policy: EmotionResponsePolicy,
        expected_epoch: int | None,
        reason: EvidenceGap,
        audience: str | None,
        protected_hit_level: str | None = None,
        local_reply: str | None = None,
    ) -> AsyncIterator[StreamEvent]:
        if not await self.epoch_is_current(expected_epoch):
            yield StreamEvent(type="error", data={"message": "知识内容已更新，请重新提问。"})
            return
        yield StreamEvent(type="evidence_gap", data={"reason": reason})
        yield StreamEvent(type="status", data={"text": "正在整理回复..."})
        reply = await self.llm_service.respond_to_evidence_gap(
            request.query,
            reason=reason,
            active_subject=resolved.active_subject,
            context=request.context,
            persona=request.persona,
            audience=audience,
        )
        if not await self.epoch_is_current(expected_epoch):
            yield StreamEvent(type="error", data={"message": "知识内容已更新，请重新提问。"})
            return
        if reason == "no_results" and not reply.clarify and self.blind_spot_tracker is not None:
            try:
                await self.blind_spot_tracker.record(
                    raw_query=request.query,
                    normalized_query=normalized_query,
                    category="rag_no_docs",
                )
                logger.info("Blind spot recorded (RAG no docs)")
            except Exception:
                logger.exception("Knowledge blind spot recording failed")

        hit_level = "clarify" if reply.clarify else "rag_insufficient"
        if reason == "retrieval_unavailable":
            hit_level = "rag_unavailable"
        async with aclosing(
            self.fast_path_answer_factory.events(
                request=request,
                normalized_query=normalized_query,
                answer=local_reply if not reply.generated and local_reply is not None else reply.text,
                sources=[],
                hit_level=protected_hit_level or hit_level,
                start=start,
                resolved=resolved,
                response_policy=response_policy,
                expected_epoch=expected_epoch,
                provider=self.llm_provider_name if reply.generated else "local",
                degraded=reason in {"retrieval_unavailable", "retrieval_not_run"} or not reply.generated,
                followups_enabled=False,
                apply_prefix=response_policy.label != EmotionLabel.CONFUSED,
            )
        ) as answer_events:
            async for event in answer_events:
                yield event
