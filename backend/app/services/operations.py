from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import String, and_, cast, distinct, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_log import ChatLog
from app.models.knowledge_blind_spot import KnowledgeBlindSpot
from app.models.visitor_feedback import VisitorFeedback

BUSINESS_ZONE = ZoneInfo("Asia/Shanghai")
RANGE_DAYS = {"today": 1, "week": 7, "month": 30}
DEMO_PREFIX = "ops-demo:"
SYNTHETIC_PREFIXES = (DEMO_PREFIX, "demo-visitor-", "showcase-visitor-")
REASON_LABELS = {"accuracy": "回答不准确", "detail": "内容不够详细", "recommendation": "推荐不符合需求", "latency": "回复等待较久", "other": "其他建议"}


@dataclass(frozen=True)
class ReportWindow:
    now: datetime
    start: datetime
    end: datetime
    dates: tuple[str, ...]

    @classmethod
    def for_range(cls, key: str, now: datetime | None = None) -> ReportWindow:
        now = (now or datetime.now(UTC)).astimezone(BUSINESS_ZONE)
        start_date = now.date() - timedelta(days=RANGE_DAYS[key] - 1)
        start = datetime.combine(start_date, time.min, BUSINESS_ZONE)
        end = datetime.combine(now.date() + timedelta(days=1), time.min, BUSINESS_ZONE)
        dates = tuple((start_date + timedelta(days=index)).isoformat() for index in range(RANGE_DAYS[key]))
        return cls(now, start, end, dates)


def parse_sources(payload: str) -> list[dict[str, str | int]]:
    try:
        values = json.loads(payload)
    except (TypeError, ValueError):
        return []
    if not isinstance(values, list):
        return []
    sources = []
    for value in values:
        if isinstance(value, str) and value.strip():
            sources.append({"title": value.strip()})
        elif isinstance(value, dict):
            title = value.get("title") or value.get("name") or value.get("source")
            if isinstance(title, str) and title.strip():
                source = {"title": title.strip()}
                for field in ("source", "snippet", "evidence_id", "revision_id", "chunk_id"):
                    if isinstance(value.get(field), str):
                        source[field] = value[field]
                if type(value.get("entry_id")) is int:
                    source["entry_id"] = value["entry_id"]
                sources.append(source)
    return sources


def synthetic_session(session_id: str) -> bool:
    return session_id.startswith(SYNTHETIC_PREFIXES)


def _synthetic_session_sql(column):
    return or_(*(func.substr(column, 1, len(prefix)) == prefix for prefix in SYNTHETIC_PREFIXES))


def operations_session_scope(column, demo: bool):
    return True if demo else ~_synthetic_session_sql(column)


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _percent(numerator: int, denominator: int) -> float | None:
    return round(100 * numerator / denominator, 1) if denominator else None


class OperationsReport:
    def __init__(self, session: AsyncSession, demo: bool, *, now: datetime | None = None) -> None:
        self.session = session
        self.demo = demo
        self.now = now
        self.sqlite = session.get_bind().dialect.name == "sqlite"

    def _scope(self, window: ReportWindow | None = None):
        clauses = [operations_session_scope(ChatLog.session_id, self.demo)]
        if window:
            start = window.start.astimezone(UTC)
            end = window.end.astimezone(UTC)
            # Existing SQLite rows may omit the fractional seconds. Compare
            # midnight to the shortest equivalent value and keep the index usable.
            if self.sqlite:
                start = start.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
                end = end.replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
            clauses.extend((ChatLog.created_at >= start, ChatLog.created_at < end,
                            ChatLog.created_at <= window.now.astimezone(UTC)))
        return and_(True, *clauses)

    def _date(self):
        if self.sqlite:
            # SQLite stores naive UTC; the supported operational window uses UTC+08.
            return func.date(ChatLog.created_at, "+8 hours")
        return func.date(func.timezone(BUSINESS_ZONE.key, ChatLog.created_at))

    def _volume(self, scope):
        day = self._date()
        return (select(cast(day, String).label("day"), ChatLog.hit_level, func.count().label("count"))
                .where(scope).group_by(day, ChatLog.hit_level))

    @staticmethod
    def _hit_distribution(paths: Counter, total: int, label) -> list[dict]:
        return [dict(level=path or "unknown", label=label(path), count=count, ratio=round(count / total, 4))
                for path, count in sorted(paths.items(), key=lambda item: (-item[1], item[0]))]

    async def qa_trend(self, label) -> dict:
        window = ReportWindow.for_range("month", self.now)
        rows = (await self.session.execute(self._volume(self._scope(window)))).all()
        daily: Counter[str] = Counter()
        paths: Counter[str] = Counter()
        for day, path, count in rows:
            daily[day] += count
            paths[path] += count
        return dict(daily_trend=[dict(date=day, count=daily[day]) for day in window.dates],
                    hit_distribution=self._hit_distribution(paths, daily.total(), label))

    def _feedback(self, scope, cutoff: datetime):
        """Latest valid evaluation per answer, using question time for attribution."""
        submitted_at = VisitorFeedback.created_at
        answered_at = ChatLog.created_at
        if self.sqlite:
            submitted_at = func.substr(submitted_at.concat(".000000"), 1, 26)
            answered_at = func.substr(answered_at.concat(".000000"), 1, 26)
        position = func.row_number().over(
            partition_by=VisitorFeedback.chat_log_id,
            order_by=(submitted_at.desc(), VisitorFeedback.id.desc()),
        )
        ranked = (
            select(VisitorFeedback.chat_log_id, VisitorFeedback.rating, VisitorFeedback.reason_code,
                   position.label("position"))
            .join(ChatLog, and_(ChatLog.id == VisitorFeedback.chat_log_id,
                                ChatLog.session_id == VisitorFeedback.session_id))
            .where(scope, VisitorFeedback.rating.in_(("positive", "negative")),
                   submitted_at >= answered_at, VisitorFeedback.created_at <= cutoff,
                   VisitorFeedback.is_demo == _synthetic_session_sql(ChatLog.session_id))
        ).subquery()
        return select(ranked.c.chat_log_id, ranked.c.rating, ranked.c.reason_code).where(ranked.c.position == 1).subquery()

    async def build(self, range_key: str, label, *, extended: bool = True, view: str | None = None) -> dict:
        window = ReportWindow.for_range(range_key, self.now)
        scope = self._scope(window)
        day = self._date()
        feedback = self._feedback(scope, window.now.astimezone(UTC))
        # Keep all denominators and their breakdowns in a single database snapshot.
        volume = self._volume(scope).subquery()
        synthetic_count = func.count().filter(_synthetic_session_sql(ChatLog.session_id)) if self.demo else literal(0)
        rows = (await self.session.execute(union_all(
            select(literal("totals"), literal(""), literal(""), literal(""),
                   func.count(distinct(ChatLog.session_id)), synthetic_count).where(scope),
            select(literal("volume"), volume.c.day, volume.c.hit_level, literal(""), volume.c.count, literal(0)),
            select(literal("feedback"), cast(day, String), feedback.c.rating, feedback.c.reason_code, func.count(), literal(0))
            .select_from(feedback).join(ChatLog, ChatLog.id == feedback.c.chat_log_id)
            .group_by(day, feedback.c.rating, feedback.c.reason_code),
        ))).all()
        sessions = synthetic = 0
        daily: Counter[str] = Counter()
        paths: Counter[str] = Counter()
        by_day: dict[str, Counter] = {key: Counter() for key in window.dates}
        reasons: Counter[str] = Counter()
        for kind, key, value, reason, count, synthetic_rows in rows:
            if kind == "volume":
                daily[key] += count
                paths[value] += count
            elif kind == "feedback":
                by_day[key][value] += count
                if value == "negative":
                    reasons[REASON_LABELS.get(reason, REASON_LABELS["other"])] += count
            else:
                sessions, synthetic = count, synthetic_rows
        total = daily.total()
        positive = sum(bucket["positive"] for bucket in by_day.values())
        negative = sum(bucket["negative"] for bucket in by_day.values())
        trend = [dict(date=key, count=daily.get(key, 0), positive=bucket["positive"], negative=bucket["negative"],
                      satisfaction_rate=_percent(bucket["positive"], bucket.total())) for key, bucket in by_day.items()]
        result = dict(
            range=range_key, timezone=BUSINESS_ZONE.key, window_start=window.start, window_end=window.end,
            generated_at=window.now, data_mode="demo" if self.demo else ("real" if total else "empty"),
            interaction_count=total, service_sessions=sessions, feedback_count=positive + negative,
            feedback_coverage=_percent(positive + negative, total),
            satisfaction_rate=_percent(positive, positive + negative), positive_count=positive, negative_count=negative,
            comparison=None, trend=trend, synthetic_count=synthetic, live_count=total - synthetic,
            hit_distribution=self._hit_distribution(paths, total, label),
            negative_reasons=[dict(label=key, count=count) for key, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0]))],
        )
        if extended and view != "overview":
            result["top_sources"] = await self.sources(scope)
        if extended and view != "analysis":
            rows = (await self.session.execute(
                select(KnowledgeBlindSpot.id, KnowledgeBlindSpot.normalized_query, KnowledgeBlindSpot.hit_count,
                       KnowledgeBlindSpot.last_seen_at).where(KnowledgeBlindSpot.status == "open")
                .order_by(KnowledgeBlindSpot.hit_count.desc(), KnowledgeBlindSpot.last_seen_at.desc(), KnowledgeBlindSpot.id)
                .limit(8)
            )).mappings().all()
            result["open_issues"] = [dict(row, last_seen_at=as_utc(row.last_seen_at)) for row in rows]
        if view == "analysis":
            result["diagnostics"] = await self._diagnostics(scope)
        return result

    async def _diagnostics(self, scope) -> dict:
        groups = {
            "input_modes": ChatLog.input_mode,
            "emotions": ChatLog.fused_emotion,
            "strategies": ChatLog.response_strategy,
        }
        # Older logs carry default neutral values even without an emotion assessment.
        assessed = ChatLog.emotion_confidence > 0
        rows = (await self.session.execute(union_all(*(
            select(literal(name), column, func.count())
            .where(scope, True if name == "input_modes" else assessed).group_by(column)
            for name, column in groups.items()
        )))).all()
        counts = {name: Counter() for name in groups}
        for name, value, count in rows:
            counts[name][value] += count
        return {
            name: [dict(value=value, count=count) for value, count in
                   sorted(group.items(), key=lambda item: (-item[1], item[0]))]
            for name, group in counts.items()
        }

    async def sources(self, scope) -> list[dict]:
        counts: Counter[str] = Counter()
        # Group exact payloads before parsing, then deduplicate normalized titles
        # per answer and scale the result by the number of matching answers.
        stmt = (select(ChatLog.sources, func.count()).where(scope, ChatLog.sources != "[]")
                .group_by(ChatLog.sources))
        rows = await self.session.stream(stmt)
        try:
            async for batch in rows.partitions(512):
                for payload, occurrences in batch:
                    for title in {source["title"] for source in parse_sources(payload)}:
                        counts[title] += occurrences
        finally:
            await rows.close()
        total = counts.total()
        return [dict(name=name, count=count, ratio=round(count / total, 4))
                for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:10]]

    async def hot_questions(self, range_key: str) -> list[dict]:
        count = func.count()
        rows = (await self.session.execute(
            select(ChatLog.normalized_query, count)
            .where(self._scope(ReportWindow.for_range(range_key, self.now)), ChatLog.normalized_query != "")
            .group_by(ChatLog.normalized_query).order_by(count.desc(), ChatLog.normalized_query).limit(8)
        )).all()
        return [dict(label=question, count=frequency) for question, frequency in rows]

    async def questions(self, range_key: str, path: str | None, rating: str | None, before_id: int | None, limit: int) -> dict:
        window = ReportWindow.for_range(range_key, self.now)
        scope = self._scope(window)
        feedback = self._feedback(scope, window.now.astimezone(UTC))
        stmt = (
            select(ChatLog.id, ChatLog.session_id, ChatLog.raw_query, ChatLog.normalized_query, ChatLog.created_at,
                   ChatLog.hit_level, ChatLog.input_mode, KnowledgeBlindSpot.id.label("blind_spot_id"),
                   feedback.c.rating, feedback.c.reason_code)
            .outerjoin(KnowledgeBlindSpot, KnowledgeBlindSpot.normalized_query == ChatLog.normalized_query)
            .outerjoin(feedback, feedback.c.chat_log_id == ChatLog.id).where(scope)
            .order_by(ChatLog.id.desc()).limit(limit + 1)
        )
        if before_id is not None:
            stmt = stmt.where(ChatLog.id < before_id)
        if path is not None:
            stmt = stmt.where(ChatLog.hit_level == ("" if path == "unknown" else path))
        if rating is not None:
            stmt = stmt.where(feedback.c.rating == rating)
        rows = (await self.session.execute(stmt)).mappings().all()
        return dict(items=[self._question(row) for row in rows[:limit]],
                    next_before_id=rows[limit - 1].id if len(rows) > limit else None)

    async def detail(self, log_id: int) -> dict | None:
        scope = and_(self._scope(), ChatLog.id == log_id)
        feedback = self._feedback(scope, ReportWindow.for_range("today", self.now).now.astimezone(UTC))
        result = (await self.session.execute(
            select(ChatLog, KnowledgeBlindSpot.id, feedback.c.rating, feedback.c.reason_code)
            .outerjoin(KnowledgeBlindSpot, KnowledgeBlindSpot.normalized_query == ChatLog.normalized_query)
            .outerjoin(feedback, feedback.c.chat_log_id == ChatLog.id).where(scope)
        )).one_or_none()
        if result is None:
            return None
        log, issue_id, rating, reason_code = result
        fields = {field: getattr(log, field) for field in QUESTION_FIELDS + ("session_id",)}
        item = self._question(dict(fields, blind_spot_id=issue_id, rating=rating, reason_code=reason_code))
        return dict(item, answer=log.answer, sources=parse_sources(log.sources), latency_ms=log.latency_ms or None,
                    text_emotion=log.text_emotion if log.emotion_confidence else None, audio_emotion=log.audio_emotion,
                    fused_emotion=log.fused_emotion if log.emotion_confidence else None,
                    emotion_confidence=log.emotion_confidence or None, response_strategy=log.response_strategy,
                    degraded=True if log.hit_level.endswith("_fallback") or log.hit_level in {"blind", "rag_insufficient"} else None)

    @staticmethod
    def _question(row) -> dict:
        item = {field: row[field] for field in QUESTION_FIELDS + ("blind_spot_id",)}
        item["created_at"] = as_utc(item["created_at"])
        item["origin"] = "synthetic" if synthetic_session(row["session_id"]) else "live"
        item["feedback"] = dict(rating=row["rating"], reason_code=row["reason_code"]) if row["rating"] else None
        return item


QUESTION_FIELDS = ("id", "raw_query", "normalized_query", "created_at", "hit_level", "input_mode")
