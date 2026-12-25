"""Opt-in evidence policy for exact single-attraction facts."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from app.services.knowledge.claim_review import visible_fact_reviews
from app.services.rag.base import RetrievedDocument

if TYPE_CHECKING:
    from app.services.qa.guided_selector import ResolvedInteraction


_BAG = r"(?:行李箱|旅行箱|箱子|行李|背包|包)"
_PLACE = r"(?:哪里|哪儿|哪边|哪|何处|什么地方)"
_STORE = r"(?:寄存|存放|存|搁|放)"
_LOCKER = re.compile(rf"寄存|存包|{_BAG}(?:可以|能)?(?:先)?{_STORE}|{_STORE}{_BAG}")
_WHERE = re.compile(
    rf"在哪|哪儿|哪里|哪边|何处|什么地方|位置|地点|哪存包|哪寄存|去哪|到哪|"
    rf"{_STORE}哪|哪个(?:行李)?寄存(?:点|处|柜)|哪[？?。]?$"
)
_WEEKDAYS = dict(zip("一二三四五六日天", (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "sunday",
)))
_DAY = r"(?:周|星期|礼拜)(?P<day>[一二三四五六日天])"
_LOCKER_QUESTION = (
    r"(?:的)?(?:(?:寄存柜|寄存点|寄存处|行李寄存点|行李寄存处|存包处)"
    rf"(?:在)?{_PLACE}|"
    rf"{_BAG}(?:可以|能|要)?(?:先)?{_STORE}(?:在)?{_PLACE}|"
    rf"(?:要)?(?:去|到)?{_PLACE}(?:可以|能)?(?:存包|{_STORE}{_BAG})|"
    rf"(?:我(?:带|拖)着{_BAG}[，,])?(?:去|到)?{_PLACE}(?:可以|能)把{_BAG}(?:先)?{_STORE}(?:一下)?)"
)

_WEATHER = {"雨天": "rain", "下雨": "rain", "晴天": "clear"}
_WEATHER_CONDITION = r"(?P<weather>雨天|下雨|晴天)"
_OUTDOOR_ACTIVITY = re.compile(r"室外活动|户外活动")
_OPERATING = re.compile(r"开放|举行|举办|取消|开展")
_ACTIVITY_ADMISSION = re.compile(r"室外活动|户外活动|活动报名|报名参加活动")
_AGE = re.compile(r"年龄|岁|多大")


@dataclass(frozen=True, slots=True)
class _FactQuestion:
    signals: tuple[re.Pattern[str], re.Pattern[str]]
    patterns: tuple[str, ...]
    condition_values: dict[str, str]
    clarification: str

    def conditions(self, text: str, title: str) -> tuple[tuple[str, str], ...] | None:
        if not title:
            return None
        for pattern in self.patterns:
            match = re.fullmatch(rf"(?:请问[，,]?)?{pattern.replace('{title}', title)}[？?。]?", text)
            if match:
                return tuple((key, self.condition_values[value]) for key, value in match.groupdict().items())
        return None


_QUESTIONS = {
    "locker_location": _FactQuestion(
        (_LOCKER, _WHERE),
        (rf"(?:{{title}}(?:的)?)?{_DAY}[，,]?{_LOCKER_QUESTION}",
         rf"(?:我|我们)?{_DAY}[，,]?(?:去|到|在)?{{title}}[，,]?{_LOCKER_QUESTION}"),
        _WEEKDAYS,
        "请确认一个景点和星期几。如果还涉及节假日、临时安排或多个景点，现有资料暂无法一起核实。",
    ),
    "outdoor_activity_availability": _FactQuestion(
        (_OUTDOOR_ACTIVITY, _OPERATING),
        (rf"(?:{{title}}(?:的)?)?{_WEATHER_CONDITION}(?:的)?(?:室外|户外)活动"
         r"(?:还|仍)?(?:开放|举行|举办)(?:吗|么)?",
         rf"{_WEATHER_CONDITION}(?:在)?{{title}}(?:的)?(?:室外|户外)活动"
         r"(?:还|仍)?(?:开放|举行|举办)(?:吗|么)?"),
        _WEATHER,
        "请确认一个景点，并说明是晴天还是雨天；现有资料暂无法核实多个地点或额外条件。",
    ),
    "activity_minimum_age": _FactQuestion(
        (_ACTIVITY_ADMISSION, _AGE),
        (r"(?:{title}(?:的)?)?(?:参加)?(?:室外|户外)活动(?:报名)?"
         r"(?:最低年龄(?:是)?多少|最低(?:是)?几岁|至少几岁(?:才能|才可以)?(?:报名|参加)?)",),
        {},
        "请确认一个景点，并单独询问户外活动报名最低年龄；现有资料暂无法核实额外条件。",
    ),
}


def is_single_locker_question(query: str, subject_title: str) -> bool:
    """Recognize a complete one-subject clause, including its optional commas."""
    text = re.sub(r"[ \t]+", "", query.strip())
    title = re.sub(r"[ \t]+", "", subject_title)
    return title in text and _QUESTIONS["locker_location"].conditions(text, re.escape(title)) is not None


@dataclass(frozen=True, slots=True)
class ReviewedFactNeed:
    subject_id: int
    attribute: str
    conditions: tuple[tuple[str, str], ...]

    async def excerpts(self, session, candidates: list[RetrievedDocument]) -> list[RetrievedDocument]:
        reviews = await visible_fact_reviews(session, subject_entry_id=self.subject_id,
                                             attribute=self.attribute, conditions=dict(self.conditions))
        for doc in candidates:
            quotes = sorted({
                row.quote for row, _revision in reviews
                if row.entry_id == doc.entry_id and row.revision_id == doc.revision_id and row.quote in doc.content
            })
            if quotes:
                return [replace(doc, content=quotes[0], snippet=quotes[0])]

        # A checked review can supply its exact excerpt even if unrelated
        # passages displaced its publication from the generic ranking window.
        for row, revision in sorted(reviews, key=lambda item: (item[0].entry_id, item[0].quote)):
            if row.quote in revision.content:
                return [RetrievedDocument(title=revision.title, content=row.quote, snippet=row.quote,
                                          source=revision.source, entry_id=row.entry_id, revision_id=row.revision_id)]
        return []


def resolve_reviewed_fact(
    query: str, resolved: ResolvedInteraction, managed_attributes: dict[str, frozenset[int]],
) -> ReviewedFactNeed | str | None:
    """Return a complete fact, a clarification, or no policy for this turn."""
    if not managed_attributes:
        return None
    scope = resolved.scope
    subject_id = (scope.source_entry_id or scope.subject_entry_id) if scope else None
    subject_title = resolved.active_subject or ""
    title = re.escape(re.sub(r"[ \t]+", "", subject_title))
    text = re.sub(r"[ \t]+", "", query.strip())
    matched = []
    for attribute, entry_ids in managed_attributes.items():
        if not entry_ids or (scope and not scope.is_empty() and subject_id not in entry_ids
                             and entry_ids.isdisjoint(scope.entry_ids)):
            continue
        question = _QUESTIONS[attribute]
        conditions = question.conditions(text, title)
        # Any fully parsed question enters the policy, even if a new
        # paraphrase did not match the broader clarification signals.
        if conditions is not None or all(signal.search(text) for signal in question.signals):
            matched.append((attribute, conditions, question.clarification))

    if not matched:
        return None
    if len(matched) > 1:
        return "请确认一个景点，并一次询问一项活动或设施信息。"
    attribute, conditions, clarification = matched[0]
    if (conditions is None or subject_id is None or resolved.selection.mode != "attraction"
            or subject_id != resolved.selection.attraction_id):
        return clarification
    return ReviewedFactNeed(subject_id, attribute, conditions)
