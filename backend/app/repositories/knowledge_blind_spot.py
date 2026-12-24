from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_blind_spot import KnowledgeBlindSpot


class KnowledgeBlindSpotRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, blind_spot_id: int) -> KnowledgeBlindSpot | None:
        return await self.session.get(KnowledgeBlindSpot, blind_spot_id)

    async def lock(self, blind_spot_id: int) -> KnowledgeBlindSpot | None:
        # A write lock also serializes SQLite writers. Refresh the ORM identity
        # after the lock so concurrent requests never work from a stale target.
        result = await self.session.execute(
            update(KnowledgeBlindSpot).where(KnowledgeBlindSpot.id == blind_spot_id)
            .values(status=KnowledgeBlindSpot.status)
        )
        if not result.rowcount:
            return None
        return await self.session.get(KnowledgeBlindSpot, blind_spot_id, populate_existing=True)

    async def get_by_normalized_query(self, normalized_query: str) -> KnowledgeBlindSpot | None:
        stmt = select(KnowledgeBlindSpot).where(
            KnowledgeBlindSpot.normalized_query == normalized_query
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        normalized_query: str | None = None,
    ) -> list[KnowledgeBlindSpot]:
        stmt = select(KnowledgeBlindSpot)
        if status is not None:
            stmt = stmt.where(KnowledgeBlindSpot.status == status)
        if normalized_query is not None:
            stmt = stmt.where(KnowledgeBlindSpot.normalized_query == normalized_query)
        stmt = stmt.order_by(
            KnowledgeBlindSpot.hit_count.desc(),
            KnowledgeBlindSpot.last_seen_at.desc(),
            KnowledgeBlindSpot.id.desc(),
        ).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_resolved_faq_ids(self) -> set[str]:
        stmt = select(KnowledgeBlindSpot.resolved_faq_id).where(
            KnowledgeBlindSpot.resolution_type == "faq",
            KnowledgeBlindSpot.resolved_faq_id.is_not(None),
        )
        result = await self.session.execute(stmt)
        return {faq_id for faq_id in result.scalars() if faq_id}

    async def record(
        self,
        *,
        normalized_query: str,
        raw_query: str,
        category: str = "unknown",
        sample_limit: int = 5,
    ) -> KnowledgeBlindSpot:
        # Serialize the read/modify/write of hit counters and query samples.
        await self.session.execute(update(KnowledgeBlindSpot).where(
            KnowledgeBlindSpot.normalized_query == normalized_query,
        ).values(status=KnowledgeBlindSpot.status))
        entry = await self.session.scalar(select(KnowledgeBlindSpot).where(
            KnowledgeBlindSpot.normalized_query == normalized_query,
        ).execution_options(populate_existing=True))
        now = datetime.now(timezone.utc)
        if entry is None:
            entry = KnowledgeBlindSpot(
                normalized_query=normalized_query,
                raw_query_samples_json=json.dumps([raw_query], ensure_ascii=False),
                hit_count=1,
                status="open",
                category=category,
                first_seen_at=now,
                last_seen_at=now,
            )
        else:
            samples = self.load_samples(entry.raw_query_samples_json)
            if raw_query not in samples:
                samples.append(raw_query)
                samples = samples[-sample_limit:]
            entry.raw_query_samples_json = json.dumps(samples, ensure_ascii=False)
            entry.hit_count += 1
            entry.last_seen_at = now

        self.session.add(entry)
        await self.session.flush()
        return entry

    async def mark_resolved_with_faq(
        self,
        entry: KnowledgeBlindSpot,
        *,
        faq_id: str,
        category: str,
        version: str,
    ) -> KnowledgeBlindSpot:
        entry.status = "open"
        entry.category = category
        entry.resolution_type = "faq"
        entry.resolved_faq_id = faq_id
        entry.resolved_knowledge_id = None
        entry.resolved_at = None
        entry.verification_version = version
        entry.verification_after = datetime.now(timezone.utc)
        entry.verification_log_id = None
        entry.verification_result = None
        self.session.add(entry)
        await self.session.flush()
        return entry

    @staticmethod
    def load_samples(payload: str) -> list[str]:
        try:
            samples = json.loads(payload)
        except (TypeError, json.JSONDecodeError):
            return []
        if not isinstance(samples, list):
            return []
        return [str(item) for item in samples if str(item).strip()]
