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
_PLACE = r"(?:哪里|哪儿|哪边|哪|何处|什么地方|什么位置)"
_STORE = r"(?:寄存|存放|存|搁|放)"
_MODAL = r"(?:可以|能|要|该|应该|得)"
_CARRY_TO = r"(?:送到|拿到|带到)"
_BAG_BEFORE_TOUR = rf"把{_BAG}放下再(?:逛|游览|参观)"
_LOCKER = re.compile(
    rf"寄存|存包|{_BAG}(?:可以|能)?(?:先)?{_STORE}|{_STORE}(?:个|一下)?{_BAG}|{_BAG_BEFORE_TOUR}"
    rf"|{_BAG}(?:{_MODAL})?(?:先)?(?:到|{_CARRY_TO}){_PLACE}存放"
)
_WHERE = re.compile(
    rf"在哪|哪儿|哪里|哪边|何处|什么地方|位置|地点|哪存包|哪寄存|去哪|到哪|"
    rf"{_STORE}哪|哪个(?:行李)?寄存(?:点|处|柜)|哪(?:走|办|找|能|可以|先|把|[？?。！!，,；;\r\n]|$)"
)
_WEEKDAYS = dict(zip("一二三四五六日天", (
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "sunday",
)))
_DAY = r"(?:周|星期|礼拜)(?P<day>[一二三四五六日天])"
_ASK_INTRO = re.compile(r"^(?:请问|想问)(?:一下|下(?=[，,]))?[，,]?")
_FACILITY = rf"(?:(?:{_BAG})?(?:寄存点|寄存处|寄存柜台|寄存柜)|存包处|(?:{_STORE}{_BAG}的)(?:柜台|地方))"
_LOCATION_QUESTION = rf"(?:在|设在|位于)?{_PLACE}"
_STORE_BAG = rf"(?:存包|{_STORE}(?:个|一下)?{_BAG}|把{_BAG}{_STORE}(?:一下)?)"
_VISIT = r"(?:(?:想|要|打算|准备)?(?:去|到|逛))"
_LOCKER_QUESTION = (
    rf"(?:的)?(?:{_FACILITY}(?:是)?{_LOCATION_QUESTION}|"
    rf"{_BAG}(?:可以|能|要)?(?:先)?{_STORE}(?:在)?{_PLACE}|"
    rf"(?:要)?(?:去|到)?{_PLACE}(?:可以|能)?(?:存包|{_STORE}{_BAG})|"
    rf"(?:我(?:带|拖)着{_BAG}[，,])?(?:去|到)?{_PLACE}(?:可以|能)把{_BAG}(?:先)?{_STORE}(?:一下)?)"
)
_LOCKER_REQUEST = re.compile(
    rf"(?:我|我们)?(?:先)?(?:{_MODAL})?(?:先)?(?:去|到|上|往|在)?{_PLACE}"
    rf"(?:可以|能)?(?:先)?(?:{_STORE_BAG}|找{_FACILITY})"
    rf"|(?:我|我们)?(?:先)?(?:{_MODAL})?(?:先)?把{_BAG}{_STORE}(?:到|在)?{_PLACE}"
    rf"|(?:我|我们)?(?:把)?{_BAG}(?:{_MODAL})?(?:先)?{_STORE}(?:到|在)?哪个{_FACILITY}"
    rf"|(?:我|我们)?{_BAG}(?:{_MODAL})?(?:先)?{_LOCATION_QUESTION}(?:可以|能)?(?:先)?{_STORE}"
    rf"|(?:我|我们)?{_BAG}(?:{_MODAL})?(?:先)?(?:{_STORE}|到|拿到|带到){_PLACE}(?:寄存|存放)"
    rf"|(?:我|我们)?(?:{_MODAL})?(?:先)?把{_BAG}{_CARRY_TO}{_PLACE}(?:寄存|存放)"
    rf"|{_PLACE}(?:是|有){_FACILITY}|{_FACILITY}的位置(?:在|是)?{_PLACE}"
)
_LOCKER_INTENT = re.compile(
    rf"(?:我|我们)?(?:想|打算|准备|要)(?:先)?{_STORE_BAG}(?:一下)?"
)
_BEFORE_TOUR = re.compile(rf"(?:我|我们)?(?:想|打算|准备|要)?(?:先)?{_BAG_BEFORE_TOUR}")
_AFTER_LOCKER_INTENT = re.compile(rf"(?:我|我们)?(?:{_MODAL})?(?:去|到|上|往)?{_PLACE}(?:找柜台|走|办)?")
_WHERE_TO_STORE = re.compile(rf"(?:我|我们)?(?:{_MODAL})?(?:去|到|上|往|在)?{_PLACE}(?:寄存|存放)")
_LOCKER_CONTEXT = re.compile(
    rf"^(?:我|我们)?(?:◇|(?:{_VISIT}|(?:想|要|打算|准备)?在)?◆(?:这边|那边|这里|那里|的)?)+"
)
_VISIT_TARGET = re.compile(rf"{_VISIT}◆")
_VISIT_CONDITION = re.compile(rf"(?:我们|我)?◇?{_VISIT}◆◇?的话")
_STORAGE_AT_SUBJECT = re.compile(rf"(?:想|要|打算|准备)?在◆(?:这边|那边|这里|那里)?(?:◇)?(?:先)?{_STORE_BAG}")
_DATED_FACILITY_QUESTION = re.compile(rf"(?:的)?{_FACILITY}◇(?:的)?{_LOCATION_QUESTION}")
_TRAILING_VISIT = re.compile(
    r"(?P<request>[^？?]+)[？?][\r\n]*(?P<visitor>我们|我)?"
    r"(?:(?:想|要|打算|准备)◇|◇(?:想|要|打算|准备)?)(?:去|(?:去|到)(?:的是)?(?P<destination>◆))[。！!]?"
)
_TRAILING_WEEKDAY = re.compile(
    r"◆(?P<request>[^？?]+?)[啊呀呢]?[？?][\r\n]*(?:(?:我|我们)?(?:想)?问的|指的)是◇[。！!]?"
)
_REQUEST_PARTY = re.compile(r"我们|我")


def _has_conflicting_party(request: str, visitor: str | None) -> bool:
    party = _REQUEST_PARTY.match(request)
    return bool(party and visitor and party[0] != visitor)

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


def _locker_conditions(text: str, title: str) -> tuple[tuple[str, str], ...] | None:
    conditions = _QUESTIONS["locker_location"].conditions(text, title)
    if conditions is not None or not title or "◇" in text or "◆" in text:
        return conditions

    # Mask only a uniquely resolved title and exactly one weekday. Nothing
    # else may be discarded as context: each remaining clause must be an
    # allowed visit introduction, storage intent, or location request.
    marked, subjects = re.subn(title, "◆", text)
    if subjects > 1:
        return None
    day_matches = list(re.finditer(_DAY, marked))
    if len(day_matches) != 1:
        return None
    marked = re.sub(_DAY, "◇", marked)
    marked = _ASK_INTRO.sub("", marked, count=1)
    day = (("day", _WEEKDAYS[day_matches[0]["day"]]),)
    # A weekday-only follow-up must refer to an explicit, scoped request.
    trailing_weekday = _TRAILING_WEEKDAY.fullmatch(marked)
    if trailing_weekday:
        request = trailing_weekday["request"]
        if _LOCKER_REQUEST.fullmatch(request) or re.fullmatch(_LOCKER_QUESTION, request):
            return day
        return None

    # A trailing visit declaration can supply the subject and day, but only
    # to an explicit storage-location question, never a bare route question.
    trailing_visit = _TRAILING_VISIT.fullmatch(marked)
    if trailing_visit:
        request = trailing_visit["request"]
        if not trailing_visit["destination"]:
            if not request.startswith("◆"):
                return None
            request = request.removeprefix("◆")
        if _has_conflicting_party(request, trailing_visit["visitor"]):
            return None
        if _LOCKER_REQUEST.fullmatch(request) or re.fullmatch(_LOCKER_QUESTION, request):
            return day
        return None

    marked = re.sub(r"[啊呀呢]?[？?。！!]$", "", marked)
    clauses = re.split(r"[，,。；;\r\n]+", marked)
    topic = None
    context_party = None
    for clause in clauses[:-1]:
        visit = _VISIT_CONDITION.fullmatch(clause)
        context = _LOCKER_CONTEXT.match(clause)
        remainder = clause[context.end():] if context else clause
        if visit or not remainder:
            party = _REQUEST_PARTY.match(clause)
            if party:
                if context_party and party[0] != context_party:
                    return None
                context_party = party[0]
        if visit:
            topic = None
            continue
        if not remainder:
            # A new movement target can make a bare “往哪儿走” refer to the
            # attraction, rather than to storage mentioned earlier.
            if _VISIT_TARGET.search(clause):
                topic = None
            continue
        if topic is not None:
            return None
        if _LOCKER_INTENT.fullmatch(remainder) or _STORAGE_AT_SUBJECT.fullmatch(clause.lstrip("◇")):
            topic = "storage"
        elif _BEFORE_TOUR.fullmatch(remainder):
            topic = "before_tour"
        elif re.fullmatch(rf"(?:的)?{_FACILITY}", remainder):
            topic = "facility"
        else:
            return None

    last_clause = clauses[-1]
    context = _LOCKER_CONTEXT.match(last_clause)
    request = re.sub(r"^那天(?:的)?", "", last_clause[context.end():] if context else last_clause)
    if (_has_conflicting_party(last_clause, context_party)
            or _has_conflicting_party(request, context_party)):
        return None
    if context and _VISIT_TARGET.search(context[0]):
        topic = None
    if (_LOCKER_REQUEST.fullmatch(request) or re.fullmatch(_LOCKER_QUESTION, request)
            or _DATED_FACILITY_QUESTION.fullmatch(request)
            or (topic in {"storage", "before_tour"} and _WHERE_TO_STORE.fullmatch(request))
            or (topic == "storage" and _AFTER_LOCKER_INTENT.fullmatch(request))
            or (topic == "facility" and re.fullmatch(_LOCATION_QUESTION, request))):
        return day
    return None


def is_single_locker_question(query: str, subject_title: str) -> bool:
    """Recognize a complete one-subject clause, including its optional commas."""
    text = re.sub(r"[ \t]+", "", query.strip())
    title = re.sub(r"[ \t]+", "", subject_title)
    return title in text and _locker_conditions(text, re.escape(title)) is not None


def may_ask_locker_location(query: str) -> bool:
    text = re.sub(r"[ \t]+", "", query.strip())
    return bool(_LOCKER.search(text) and _WHERE.search(text))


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
        conditions = _locker_conditions(text, title) if attribute == "locker_location" else question.conditions(text, title)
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
