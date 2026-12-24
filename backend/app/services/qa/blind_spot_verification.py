from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.chat_log import ChatLog
from app.models.faq import FAQEntryRecord
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_blind_spot import KnowledgeBlindSpot
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.services.knowledge.visibility import VisibilityService
from app.services.operations import as_utc, synthetic_session
from app.services.qa.faq_matcher import faq_version


_CITATIONS = re.compile(r"\[证据[1-9][0-9]*\]")


async def update_document_target(session: AsyncSession, entry_id: int, revision_id: str | None) -> None:
    await session.execute(update(KnowledgeBlindSpot).where(
        KnowledgeBlindSpot.resolution_type == "document",
        KnowledgeBlindSpot.resolved_knowledge_id == entry_id,
    ).values(
        status="open", resolved_at=None, verification_version=revision_id,
        verification_after=datetime.now(UTC) if revision_id else None,
        verification_result=None, verification_log_id=None,
    ))


class BlindSpotVerificationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = KnowledgeBlindSpotRepository(session)

    async def recheck(self, spot_id: int, *, demo: bool = False) -> tuple[KnowledgeBlindSpot, ChatLog | None]:
        spot = await self.repository.lock(spot_id)
        if spot is None:
            raise NotFoundError("未找到该盲区。")
        if not spot.verification_version or not spot.verification_after:
            raise AppError("补录内容尚未发布或已撤回。", error_code="blind_spot_not_published", status_code=409)

        # Only logs issued by the visitor answer pipeline carry completion metadata.
        # Keep cached turns out of the verdict: they can neither prove a fix nor
        # replace an already recorded independent answer.
        logs = (await self.session.scalars(select(ChatLog).where(
            ChatLog.normalized_query == spot.normalized_query,
            ChatLog.created_at >= spot.verification_after,
            ChatLog.answer_completion.is_not(None),
            ChatLog.hit_level != "cache",
        ).order_by(ChatLog.created_at.desc(), ChatLog.id.desc()).limit(50))).all()
        log = next((row for row in logs if not synthetic_session(row.session_id)
                    and as_utc(row.created_at) - timedelta(milliseconds=row.latency_ms) >= as_utc(spot.verification_after)), None)
        if log is None:
            await self.session.commit()
            return spot, None

        result = await self._check_answer(spot, log, demo=demo)
        if spot.verification_log_id != log.id or spot.verification_result != result:
            spot.verification_log_id = log.id
            spot.verification_result = result
            spot.status = "resolved" if result == "passed" else "open"
            spot.resolved_at = datetime.now(UTC) if result == "passed" else None
        await self.session.commit()
        return spot, log

    async def _check_answer(self, spot: KnowledgeBlindSpot, log: ChatLog, *, demo: bool) -> str:
        if log.answer_completion != "complete" or not log.answer.strip():
            return "incomplete"
        try:
            parsed = json.loads(log.sources)
        except (TypeError, ValueError):
            parsed = []
        sources = [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []

        if spot.resolution_type == "faq":
            current = await self.session.get(FAQEntryRecord, spot.resolved_faq_id)
            if current is None or faq_version(current.category, json.loads(current.aliases_json), current.answer,
                                              json.loads(current.sources_json)) != spot.verification_version:
                return "version_changed"
            if log.hit_level in {"faq_exact", "faq_fuzzy", "faq_semantic"} and any(
                item.get("faq_id") == current.id and item.get("faq_version") == spot.verification_version
                and item.get("source") in json.loads(current.sources_json) for item in sources
            ):
                return "passed"
            return "missing_evidence"

        entry = await self.session.get(KnowledgeEntry, spot.resolved_knowledge_id)
        if entry is None or entry.withdrawn_at is not None or entry.published_revision_id != spot.verification_version:
            return "version_changed"
        if log.hit_level != "rag" and not (demo and log.hit_level == "rag_llm_fallback" and log.answer_provider == "stub"):
            return "answer_failed"
        # The chat source list contains candidates. A document can only qualify
        # if the answer explicitly cited the candidate and its exact chunk is
        # still visible under the linked, currently published revision.
        cited = set(_CITATIONS.findall(log.answer))
        references = [
            (item["chunk_id"], entry.id, entry.published_revision_id) for item in sources
            if item.get("entry_id") == entry.id and item.get("revision_id") == entry.published_revision_id
            and isinstance(item.get("chunk_id"), str) and f"[{item.get('evidence_id')}]" in cited
            and isinstance(item.get("source"), str) and item["source"].strip()
        ]
        if await VisibilityService(self.session).filter_published_chunks(references):
            return "passed"
        return "missing_evidence"
