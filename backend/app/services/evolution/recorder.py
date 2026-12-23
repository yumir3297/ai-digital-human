from __future__ import annotations

import json
import re
from hashlib import sha256
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chat_log import ChatLog
from app.models.dynamic_evolution import EvolutionSample


_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|access[_-]?token|password|secret|authorization)\s*[:=]\s*(?:bearer\s+)?[^\s,;]+"
)
_SENSITIVE_KEY_PATTERN = re.compile(
    r"(?i)(api[_-]?key|access[_-]?token|password|secret|authorization|cookie|credential)"
)


def _safe_text(value: str | None, limit: int) -> str:
    text = _SECRET_PATTERN.sub(r"\1=[REDACTED]", str(value or "")).replace("\x00", " ").strip()
    return text[:limit]


def _json(value: Any, fallback: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return json.dumps(fallback, ensure_ascii=False)


def _safe_json_value(value: Any, *, depth: int = 0) -> Any:
    """Keep telemetry JSON bounded and redact values before persistence."""

    if depth > 3:
        return "[TRUNCATED]"
    if isinstance(value, str):
        return _safe_text(value, 1000)
    if isinstance(value, dict):
        safe_values: dict[str, Any] = {}
        for key, item in list(value.items())[:40]:
            safe_key = _safe_text(str(key), 120)
            safe_values[safe_key] = (
                "[REDACTED]"
                if _SENSITIVE_KEY_PATTERN.search(str(key))
                else _safe_json_value(item, depth=depth + 1)
            )
        return safe_values
    if isinstance(value, (list, tuple)):
        return [_safe_json_value(item, depth=depth + 1) for item in list(value)[:40]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return _safe_text(str(value), 500)


def _load_json(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback
    return value


class EvolutionSampleRecorder:
    """Persist bounded signals without allowing telemetry failures to break chat."""

    def __init__(self, session: AsyncSession, *, max_query_chars: int = 500, max_answer_chars: int = 4000) -> None:
        self.session = session
        self.max_query_chars = max(80, max_query_chars)
        self.max_answer_chars = max(200, max_answer_chars)

    async def record_interaction(
        self,
        *,
        chat_log_id: int | None,
        session_id: str,
        raw_query: str,
        normalized_query: str,
        answer: str,
        sources: list[dict[str, Any]],
        hit_level: str,
        latency_ms: int,
        guide_runtime: dict[str, Any] | None = None,
        retrieval_runtime: dict[str, Any] | None = None,
        scope: dict[str, Any] | None = None,
        knowledge_epoch: int | None = None,
        cost_micros: int = 0,
        cache_hit: bool = False,
        fallback_used: bool = False,
    ) -> EvolutionSample:
        guide_data = guide_runtime if isinstance(guide_runtime, dict) else {}
        retrieval_data = retrieval_runtime if isinstance(retrieval_runtime, dict) else {}
        triggers = self._trigger_codes(
            hit_level,
            guide_data,
            retrieval_runtime=retrieval_data,
            fallback_used=fallback_used,
        )
        sample = EvolutionSample(
            chat_log_id=chat_log_id,
            session_id=self._session_key(session_id),
            raw_query=_safe_text(raw_query, self.max_query_chars),
            normalized_query=_safe_text(normalized_query, self.max_query_chars),
            signal_type=self._signal_type(triggers, hit_level),
            status="observed",
            trigger_codes_json=_json(triggers, []),
            scope_json=_json(_safe_json_value(scope or {}), {}),
            evidence_json=_json(_safe_json_value(sources[:20]), []),
            answer_snapshot=_safe_text(answer, self.max_answer_chars),
            hit_level=_safe_text(hit_level, 60) or "unknown",
            guide_runtime_json=_json(_safe_json_value(guide_data), {}),
            retrieval_runtime_json=_json(_safe_json_value(retrieval_data), {}),
            knowledge_epoch=knowledge_epoch,
            latency_ms=max(int(latency_ms), 0),
            cost_micros=max(int(cost_micros), 0),
            cache_hit=bool(cache_hit),
            fallback_used=bool(fallback_used),
        )
        self.session.add(sample)
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    async def record_failure(
        self,
        *,
        session_id: str,
        raw_query: str,
        normalized_query: str | None = None,
        latency_ms: int = 0,
        retrieval_runtime: dict[str, Any] | None = None,
        knowledge_epoch: int | None = None,
    ) -> EvolutionSample:
        runtime = retrieval_runtime if isinstance(retrieval_runtime, dict) else {
            "path": "pipeline_error",
            "retrieval_executed": False,
            "cache_lookup": False,
            "cache_hit": False,
        }
        safe_runtime = _safe_json_value(runtime)
        sample = EvolutionSample(
            session_id=self._session_key(session_id),
            raw_query=_safe_text(raw_query, self.max_query_chars),
            normalized_query=_safe_text(normalized_query or raw_query, self.max_query_chars),
            signal_type="failure",
            status="observed",
            trigger_codes_json=_json(["pipeline_error"], []),
            scope_json="{}",
            evidence_json="[]",
            answer_snapshot="",
            hit_level="pipeline_error",
            guide_runtime_json="{}",
            retrieval_runtime_json=_json(safe_runtime, {}),
            knowledge_epoch=knowledge_epoch,
            latency_ms=max(int(latency_ms), 0),
            cost_micros=0,
            cache_hit=False,
            fallback_used=True,
        )
        self.session.add(sample)
        await self.session.commit()
        await self.session.refresh(sample)
        return sample

    @classmethod
    async def attach_feedback(
        cls,
        session: AsyncSession,
        *,
        chat_log_id: int,
        rating: str,
        reason: str | None,
        comment: str | None,
        commit: bool = True,
    ) -> EvolutionSample | None:
        sample = await session.scalar(
            select(EvolutionSample)
            .where(EvolutionSample.chat_log_id == chat_log_id)
            .order_by(EvolutionSample.id.desc())
            .limit(1)
        )
        if sample is None:
            log = await session.get(ChatLog, chat_log_id)
            if log is None:
                return None
            sample = EvolutionSample(
                chat_log_id=log.id,
                session_id=cls._session_key(log.session_id),
                raw_query=_safe_text(log.raw_query, 500),
                normalized_query=_safe_text(log.normalized_query, 500),
                signal_type="negative_feedback" if rating == "negative" else "feedback",
                status="observed",
                trigger_codes_json="[]",
                scope_json="{}",
                evidence_json=_json(_safe_json_value(_load_json(log.sources, [])), []),
                answer_snapshot=_safe_text(log.answer, 4000),
                hit_level=log.hit_level,
                guide_runtime_json="{}",
                retrieval_runtime_json="{}",
                latency_ms=max(log.latency_ms, 0),
                cost_micros=0,
                cache_hit=log.hit_level == "cache",
                fallback_used="fallback" in log.hit_level or "insufficient" in log.hit_level,
            )
            session.add(sample)
        sample.feedback_rating = _safe_text(rating, 20)
        sample.feedback_reason = _safe_text(reason, 50) if reason else None
        sample.feedback_comment = _safe_text(comment, 500) if comment else None
        sample.status = "feedback_received"
        if rating == "negative":
            sample.signal_type = "negative_feedback"
            triggers = _load_json(sample.trigger_codes_json, [])
            if not isinstance(triggers, list):
                triggers = []
            if "negative_feedback" not in triggers:
                triggers.append("negative_feedback")
            if reason and f"negative_{reason}" not in triggers:
                triggers.append(f"negative_{reason}")
            sample.trigger_codes_json = _json(triggers[:12], [])
        if commit:
            await session.commit()
            await session.refresh(sample)
        return sample

    @staticmethod
    def _session_key(session_id: str) -> str:
        # Session identifiers are useful for aggregation but need not be
        # recoverable in the evolution workspace.
        return sha256(_safe_text(session_id, 120).encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _trigger_codes(
        hit_level: str,
        guide_runtime: dict[str, Any],
        *,
        retrieval_runtime: dict[str, Any],
        fallback_used: bool,
    ) -> list[str]:
        codes: list[str] = []
        if hit_level == "rag_insufficient":
            codes.append("no_evidence")
        if "error" in hit_level:
            codes.append("pipeline_error")
        if "_llm_fallback" in hit_level:
            codes.append("llm_fallback")
        retrieval_fallback = bool(retrieval_runtime.get("last_fallback_used")) or str(
            retrieval_runtime.get("last_mode", "")
        ).startswith(("fallback:", "vector+fallback"))
        # ``fallback_used`` is a legacy aggregate flag.  Preserve it as a
        # retrieval signal only when the hit level does not already identify
        # the LLM fallback path; otherwise the two causes remain separable.
        if fallback_used and not ("_llm_fallback" in hit_level or retrieval_fallback):
            retrieval_fallback = True
        if retrieval_fallback:
            codes.append("retrieval_fallback")
        guide_match = guide_runtime.get("guide_match")
        decision = guide_match.get("decision") if isinstance(guide_match, dict) else None
        if decision in {"distinct", "clarify"}:
            codes.append(f"guide_{decision}")
        if isinstance(guide_match, dict) and guide_runtime.get("action") in {"fallback_rag", "clarify"} and "guide_decision" not in codes:
            codes.append("guide_decision")
        return codes

    @staticmethod
    def _signal_type(triggers: list[str], hit_level: str) -> str:
        if any(code in {"no_evidence", "llm_fallback", "retrieval_fallback"} for code in triggers):
            return "blind_spot"
        if any(code.startswith("guide_") for code in triggers):
            return "guide_decision"
        if "error" in hit_level:
            return "failure"
        return "observed"
