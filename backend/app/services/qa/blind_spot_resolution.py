from __future__ import annotations

import json

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.exceptions import NotFoundError
from app.models.knowledge_blind_spot import KnowledgeBlindSpot
from app.models.knowledge_workspace import KnowledgeState
from app.models.qa_cache import QACacheEntry
from app.repositories.faq import FAQRepository
from app.repositories.knowledge_blind_spot import KnowledgeBlindSpotRepository
from app.schemas.blind_spot import ResolveBlindSpotWithFAQRequest
from app.services.qa.faq_matcher import faq_version


class BlindSpotResolutionService:
    def __init__(
        self,
        blind_spot_repository: KnowledgeBlindSpotRepository,
        faq_repository: FAQRepository,
    ) -> None:
        self.blind_spot_repository = blind_spot_repository
        self.faq_repository = faq_repository
        self.session = blind_spot_repository.session

    async def resolve_with_faq(
        self,
        blind_spot_id: int,
        payload: ResolveBlindSpotWithFAQRequest,
    ) -> KnowledgeBlindSpot:
        # Lock in the same order as publication and withdrawal (state, then spot).
        await self.lock_knowledge_state()
        blind_spot = await self.blind_spot_repository.lock(blind_spot_id)
        if blind_spot is None:
            raise NotFoundError("Knowledge blind spot not found.")

        current = await self.faq_repository.get(payload.faq_id)
        linked_samples = await self.session.scalars(select(KnowledgeBlindSpot.raw_query_samples_json).where(
            KnowledgeBlindSpot.resolution_type == "faq",
            KnowledgeBlindSpot.resolved_faq_id == payload.faq_id,
            KnowledgeBlindSpot.id != blind_spot.id,
        ).order_by(KnowledgeBlindSpot.id))
        aliases = self._merge_aliases(
            payload.aliases,
            self.blind_spot_repository.load_samples(blind_spot.raw_query_samples_json),
            *(self.blind_spot_repository.load_samples(samples) for samples in linked_samples),
        )
        current_version = (faq_version(current.category, json.loads(current.aliases_json), current.answer,
                                       json.loads(current.sources_json)) if current is not None else None)
        version = faq_version(payload.category, aliases, payload.answer, payload.sources)
        if (blind_spot.resolution_type == "faq" and blind_spot.resolved_faq_id == payload.faq_id
                and blind_spot.verification_version == version == current_version):
            await self.session.commit()
            return blind_spot
        await self.faq_repository.upsert(
            faq_id=payload.faq_id,
            category=payload.category,
            aliases_json=json.dumps(aliases, ensure_ascii=False),
            answer=payload.answer,
            sources_json=json.dumps(payload.sources, ensure_ascii=False),
        )
        await self.blind_spot_repository.mark_resolved_with_faq(
            blind_spot,
            faq_id=payload.faq_id,
            category=payload.category,
            version=version,
        )
        # Different questions may share one FAQ; a content change retires the
        # previous answer for every question bound to that ID.
        if current_version != version:
            await self.session.execute(update(KnowledgeBlindSpot).where(
                KnowledgeBlindSpot.id != blind_spot.id,
                KnowledgeBlindSpot.resolution_type == "faq",
                KnowledgeBlindSpot.resolved_faq_id == payload.faq_id,
            ).values(
                status="open", category=payload.category, resolved_at=None, verification_version=version,
                verification_after=blind_spot.verification_after, verification_result=None, verification_log_id=None,
            ))
        await self.session.execute(
            update(KnowledgeState).where(KnowledgeState.id == 1).values(epoch=KnowledgeState.epoch + 1)
        )
        await self.session.execute(delete(QACacheEntry))
        await self.session.commit()
        await self.session.refresh(blind_spot)
        return blind_spot

    async def lock_knowledge_state(self) -> None:
        insert = sqlite_insert if self.session.get_bind().dialect.name == "sqlite" else pg_insert
        await self.session.execute(insert(KnowledgeState).values(id=1, epoch=1).on_conflict_do_nothing())
        await self.session.execute(update(KnowledgeState).where(KnowledgeState.id == 1).values(epoch=KnowledgeState.epoch))

    @staticmethod
    def _merge_aliases(*groups: list[str]) -> list[str]:
        merged: list[str] = []
        seen: set[str] = set()
        for group in groups:
            for value in group:
                stripped = value.strip()
                key = "".join(stripped.lower().split())
                if stripped and key not in seen:
                    seen.add(key)
                    merged.append(stripped)
        return merged
