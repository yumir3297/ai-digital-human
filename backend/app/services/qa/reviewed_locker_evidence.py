"""Opt-in evidence policy for single-attraction weekday locker locations."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace

from app.services.knowledge.claim_review import visible_claim_reviews
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.rag.base import RetrievedDocument


_LOCKER = re.compile(r"寄存|存包|(?:包|行李)(?:可以|能)?存")
_WHERE = re.compile(r"在哪|哪儿|哪里|哪边|何处|什么地方|位置|地点|哪存包|哪寄存|去哪|到哪|存哪|哪[？?。]?\s*$")
_WEEKDAYS = dict(zip("一二三四五六日天", (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "sunday",
)))
_DAY = r"(?:周|星期|礼拜)(?P<day>[一二三四五六日天])"
_QUESTION = (
    r"(?:的)?(?:(?:寄存柜|寄存点|寄存处|行李寄存点|行李寄存处|存包处)"
    r"(?:在)?(?:哪里|哪儿|哪|何处)|"
    r"(?:包|行李)(?:可以|能)?(?:存|寄存)(?:在)?(?:哪里|哪儿|哪|何处)|"
    r"(?:去|到)?(?:哪里|哪儿|哪)(?:存包|寄存行李))"
)

LOCKER_CLARIFICATION = "请确认一个景点和星期几。如果还涉及节假日、临时安排或多个景点，现有资料暂无法一起核实。"


def requires_locker_review(
    query: str, resolved: ResolvedInteraction, managed_entries: frozenset[int],
) -> bool:
    if not managed_entries or not (_LOCKER.search(query) and _WHERE.search(query)):
        return False
    if resolved.scope is None or resolved.scope.is_empty():
        return True
    return (
        resolved.scope.subject_entry_id in managed_entries
        or not managed_entries.isdisjoint(resolved.scope.entry_ids)
    )


@dataclass(frozen=True, slots=True)
class ReviewedLockerNeed:
    subject_id: int
    weekday: str

    @classmethod
    def parse(cls, query: str, resolved: ResolvedInteraction) -> ReviewedLockerNeed | None:
        scope = resolved.scope
        subject_title = resolved.active_subject
        if not scope or not subject_title or resolved.selection.mode != "attraction":
            return None
        subject_id = scope.source_entry_id or scope.subject_entry_id
        if subject_id is None or subject_id != resolved.selection.attraction_id:
            return None

        # Full matches are deliberate: prefixes, extra facts or conditions must
        # not be stripped and then answered using a simpler reviewed claim.
        title = re.escape(re.sub(r"[ \t]+", "", subject_title))
        text = re.sub(r"[ \t]+", "", query.strip())
        prefix = r"(?:请问[，,]?)?"
        for target_and_day in (
            rf"(?:{title}(?:的)?)?{_DAY}",
            rf"{_DAY}(?:去|到|在)?{title}[，,]?",
        ):
            match = re.fullmatch(rf"{prefix}{target_and_day}{_QUESTION}[？?。]?", text)
            if match:
                return cls(subject_id, _WEEKDAYS[match["day"]])
        return None

    async def excerpts(self, session, candidates: list[RetrievedDocument]) -> list[RetrievedDocument]:
        # Only direct, exact-version evidence is used for this small fact domain.
        # Multiple chunks from the same revision must share one review snapshot.
        reviews_by_revision = {}
        conditions = {"day": self.weekday}
        for doc in candidates:
            if doc.entry_id != self.subject_id or not doc.revision_id:
                continue
            if doc.revision_id not in reviews_by_revision:
                reviews_by_revision[doc.revision_id] = await visible_claim_reviews(
                    session, revision_id=doc.revision_id,
                )
            quotes = sorted({
                row.quote for row in reviews_by_revision[doc.revision_id]
                if row.entry_id == row.subject_entry_id == self.subject_id
                and row.attribute == "locker_location"
                and json.loads(row.conditions_json) == conditions
                and row.quote in doc.content
            })
            if quotes:
                return [replace(doc, content=quotes[0], snippet=quotes[0])]
        return []
