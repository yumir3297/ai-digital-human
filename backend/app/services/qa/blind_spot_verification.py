from __future__ import annotations

import json
import re
from datetime import UTC, datetime

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError, NotFoundError
from app.models.chat_log import ChatLog
from app.models.faq import FAQEntryRecord
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_blind_spot import KnowledgeBlindSpot
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.schemas.blind_spot import ConfirmBlindSpotVerification
from app.services.knowledge.visibility import VisibilityService
from app.services.operations import SYNTHETIC_PREFIXES
from app.services.qa.blind_spot_tracker import BlindSpotTracker
from app.services.qa.faq_matcher import faq_version


_CITATIONS = re.compile(r"\[证据[1-9][0-9]*\]")


async def update_document_target(session: AsyncSession, entry_id: int, revision_id: str | None) -> None:
    await session.execute(update(KnowledgeBlindSpot).where(
        KnowledgeBlindSpot.resolution_type == "document",
        KnowledgeBlindSpot.resolved_knowledge_id == entry_id,
    ).values(
        status="open", resolved_at=None, verification_version=revision_id,
        verification_after=datetime.now(UTC) if revision_id else None,
        verification_result=None if revision_id else "withdrawn", verification_log_id=None,
    ))


class BlindSpotVerificationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = KnowledgeBlindSpotRepository(session)

    async def recheck(
        self, spot_id: int, *, demo: bool = False, confirmation: ConfirmBlindSpotVerification | None = None,
    ) -> tuple[KnowledgeBlindSpot, ChatLog | None, str | None, list[str]]:
        spot = await self.repository.lock(spot_id)
        if spot is None:
            raise NotFoundError("未找到该盲区。")
        if not spot.verification_version or not spot.verification_after:
            raise AppError("补录内容尚未发布或已撤回。", error_code="blind_spot_not_published", status_code=409)

        # Only logs issued by the visitor answer pipeline carry completion metadata.
        # Keep cached turns out of the verdict: they can neither prove a fix nor
        # replace an already recorded independent answer.
        normalized_query = spot.normalized_query
        if len(normalized_query) == 499 and normalized_query[434] == ":" and re.fullmatch(r"[0-9a-f]{64}", normalized_query[435:]):
            # Long normalized questions are stored as bounded keys on the spot,
            # while the visitor log retains the full question.
            bound_query = func.substr(ChatLog.normalized_query, 1, 434) == normalized_query[:434]
        else:
            bound_query = ChatLog.normalized_query == normalized_query
        logs = await self.session.scalars(select(ChatLog).where(
            bound_query,
            ChatLog.answer_started_at >= spot.verification_after,
            ChatLog.answer_completion.is_not(None),
            ChatLog.hit_level != "cache",
            ~or_(*(func.substr(ChatLog.session_id, 1, len(prefix)) == prefix for prefix in SYNTHETIC_PREFIXES)),
        ).order_by(ChatLog.id.desc()).limit(50))
        log = next((row for row in logs if row.normalized_query == normalized_query or
                    (len(row.normalized_query) > 500 and BlindSpotTracker._bounded_key(row.normalized_query) == normalized_query)), None)
        if confirmation and (log is None or log.id != confirmation.log_id or spot.verification_version != confirmation.version):
            raise AppError("游客问答或发布版本已变化，请重新核对。", error_code="blind_spot_verification_changed", status_code=409)
        if log is None:
            await self.session.commit()
            return spot, None, None, []

        result, cited_sources = await self._check_answer(spot, log, demo=demo)
        if confirmation and result != "passed":
            raise AppError("这条回答没有通过当前发布版本的证据核验。", error_code="blind_spot_evidence_required", status_code=409)
        if (result != "passed" or confirmation) and (spot.verification_log_id != log.id or spot.verification_result != result):
            spot.verification_log_id = log.id
            spot.verification_result = result
            spot.status = "resolved" if result == "passed" else "open"
            spot.resolved_at = datetime.now(UTC) if result == "passed" else None
        await self.session.commit()
        return spot, log, result, cited_sources

    async def _check_answer(self, spot: KnowledgeBlindSpot, log: ChatLog, *, demo: bool) -> tuple[str, list[str]]:
        if log.answer_completion != "complete" or not log.answer.strip():
            return "incomplete", []
        try:
            parsed = json.loads(log.sources)
        except (TypeError, ValueError):
            parsed = []
        sources = [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []

        if spot.resolution_type == "faq":
            current = await self.session.get(FAQEntryRecord, spot.resolved_faq_id)
            if current is None:
                return "version_changed", []
            current_sources = json.loads(current.sources_json)
            if faq_version(current.category, json.loads(current.aliases_json), current.answer, current_sources) != spot.verification_version:
                return "version_changed", []
            cited_sources = [item["source"] for item in sources
                             if item.get("faq_id") == current.id and item.get("faq_version") == spot.verification_version
                             and item.get("source") in current_sources]
            if log.hit_level in {"faq_exact", "faq_fuzzy", "faq_semantic"} and cited_sources:
                return "passed", cited_sources
            return "missing_evidence", []

        entry = await self.session.get(KnowledgeEntry, spot.resolved_knowledge_id)
        if entry is None or entry.withdrawn_at is not None or entry.published_revision_id != spot.verification_version:
            return "version_changed", []
        if log.hit_level != "rag" and not (demo and log.hit_level == "rag_llm_fallback" and log.answer_provider == "stub"):
            return "answer_failed", []
        # The chat source list contains candidates. A document can only qualify
        # if the answer explicitly cited the candidate and its exact chunk is
        # still visible under the linked, currently published revision.
        cited = set(_CITATIONS.findall(log.answer))
        cited_items = [
            item for item in sources
            if item.get("entry_id") == entry.id and item.get("revision_id") == entry.published_revision_id
            and f"[{item.get('evidence_id')}]" in cited
            and isinstance(item.get("source"), str) and item["source"].strip()
        ]
        references = [(item["chunk_id"], entry.id, entry.published_revision_id) for item in cited_items
                      if isinstance(item.get("chunk_id"), str)]
        chunks = await VisibilityService(self.session).get_published_chunks(references)
        if chunks:
            return "passed", list(dict.fromkeys(chunk.source for chunk in chunks.values()))
        # SQL retrieval may use the whole immutable revision instead of a
        # vector chunk. Require the exact source and revision snippet it sent;
        # an arbitrary candidate with only the same revision ID is insufficient.
        revision = await self.session.get(KnowledgeRevision, entry.published_revision_id)
        if (revision is not None and revision.knowledge_entry_id == entry.id and revision.content.strip()
                and any("chunk_id" in item and item["chunk_id"] is None and item.get("source") == revision.source
                        and item.get("snippet") == revision.content[:160] for item in cited_items)):
            return "passed", [revision.source]
        return "missing_evidence", []
