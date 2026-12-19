"""Experimental process-local reservation counter; not a monetary safety boundary."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import math
from threading import Lock
from typing import Iterator


class ProviderBudgetExceeded(RuntimeError):
    """The controlled provider allowance is exhausted before network I/O."""


@dataclass(frozen=True, slots=True)
class ProviderBudgetSnapshot:
    enabled: bool
    stopped: bool
    provider_calls: int
    provider_call_limit: int
    llm_output_reserved: int
    llm_output_limit: int
    llm_output_actual: int
    vision_requests: int
    vision_request_limit: int
    vision_output_reserved: int
    vision_output_limit: int
    vision_output_actual: int
    tts_chars: int
    tts_chars_limit: int
    asr_seconds: float
    asr_seconds_limit: float


class ProviderBudget:
    def __init__(
        self,
        *,
        enabled: bool = False,
        provider_call_limit: int = 0,
        llm_output_limit: int = 0,
        vision_request_limit: int = 0,
        vision_output_limit: int = 0,
        tts_chars_limit: int = 0,
        asr_seconds_limit: float = 0.0,
    ) -> None:
        self.enabled = enabled
        self.provider_call_limit = provider_call_limit
        self.llm_output_limit = llm_output_limit
        self.vision_request_limit = vision_request_limit
        self.vision_output_limit = vision_output_limit
        self.tts_chars_limit = tts_chars_limit
        self.asr_seconds_limit = asr_seconds_limit
        self._lock = Lock()
        self._stopped = False
        self._provider_calls = 0
        self._llm_output_reserved = 0
        self._llm_output_actual = 0
        self._vision_requests = 0
        self._vision_output_reserved = 0
        self._vision_output_actual = 0
        self._tts_chars = 0
        self._asr_seconds = 0.0

    @classmethod
    def from_settings(cls, settings) -> "ProviderBudget":
        return cls(
            enabled=settings.provider_budget_enabled,
            provider_call_limit=settings.provider_budget_max_provider_calls,
            llm_output_limit=settings.provider_budget_max_llm_output_tokens,
            vision_request_limit=settings.provider_budget_max_vision_requests,
            vision_output_limit=settings.provider_budget_max_vision_output_tokens,
            tts_chars_limit=settings.provider_budget_max_tts_chars,
            asr_seconds_limit=settings.provider_budget_max_asr_seconds,
        )

    def _check_positive_limit(self, current: float, amount: float, limit: float, label: str) -> None:
        if self._stopped:
            raise ProviderBudgetExceeded("provider budget stopped")
        if (type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0
                or type(limit) not in (int, float) or not math.isfinite(limit)
                or limit <= 0 or current + amount > limit):
            self._stopped = True
            raise ProviderBudgetExceeded(f"provider budget exhausted: {label}")

    def reserve_llm(self, max_output_tokens: int) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._check_positive_limit(self._provider_calls, 1, self.provider_call_limit, "provider_calls")
            self._check_positive_limit(self._llm_output_reserved, max_output_tokens, self.llm_output_limit, "llm_output_tokens")
            self._provider_calls += 1
            self._llm_output_reserved += max_output_tokens

    def record_llm_usage(self, completion_tokens: int) -> None:
        if self.enabled:
            with self._lock:
                if (type(completion_tokens) is not int or completion_tokens < 0
                        or self._stopped
                        or self._llm_output_actual + completion_tokens > self._llm_output_reserved):
                    self._stopped = True
                    raise ProviderBudgetExceeded("provider budget usage exceeded: llm_output_tokens")
                self._llm_output_actual += completion_tokens

    def reserve_vision(self, max_output_tokens: int) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._check_positive_limit(self._provider_calls, 1, self.provider_call_limit, "provider_calls")
            self._check_positive_limit(self._vision_requests, 1, self.vision_request_limit, "vision_requests")
            self._check_positive_limit(self._vision_output_reserved, max_output_tokens, self.vision_output_limit, "vision_output_tokens")
            self._provider_calls += 1
            self._vision_requests += 1
            self._vision_output_reserved += max_output_tokens

    def record_vision_usage(self, completion_tokens: int) -> None:
        if self.enabled:
            with self._lock:
                if (type(completion_tokens) is not int or completion_tokens < 0
                        or self._stopped
                        or self._vision_output_actual + completion_tokens > self._vision_output_reserved):
                    self._stopped = True
                    raise ProviderBudgetExceeded("provider budget usage exceeded: vision_output_tokens")
                self._vision_output_actual += completion_tokens

    def stop(self) -> None:
        """Permanently stop this process-local run when an outcome is uncertain."""
        if self.enabled:
            with self._lock:
                self._stopped = True

    def reserve_tts(self, chars: int) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._check_positive_limit(self._tts_chars, chars, self.tts_chars_limit, "tts_chars")
            self._check_positive_limit(self._provider_calls, 1, self.provider_call_limit, "provider_calls")
            self._provider_calls += 1
            self._tts_chars += chars

    def reserve_asr(self, seconds: float) -> None:
        if not self.enabled:
            return
        with self._lock:
            self._check_positive_limit(self._asr_seconds, seconds, self.asr_seconds_limit, "asr_seconds")
            self._check_positive_limit(self._provider_calls, 1, self.provider_call_limit, "provider_calls")
            self._provider_calls += 1
            self._asr_seconds += seconds

    def snapshot(self) -> ProviderBudgetSnapshot:
        with self._lock:
            return ProviderBudgetSnapshot(
                enabled=self.enabled,
                stopped=self._stopped,
                provider_calls=self._provider_calls,
                provider_call_limit=self.provider_call_limit,
                llm_output_reserved=self._llm_output_reserved,
                llm_output_limit=self.llm_output_limit,
                llm_output_actual=self._llm_output_actual,
                vision_requests=self._vision_requests,
                vision_request_limit=self.vision_request_limit,
                vision_output_reserved=self._vision_output_reserved,
                vision_output_limit=self.vision_output_limit,
                vision_output_actual=self._vision_output_actual,
                tts_chars=self._tts_chars,
                tts_chars_limit=self.tts_chars_limit,
                asr_seconds=self._asr_seconds,
                asr_seconds_limit=self.asr_seconds_limit,
            )


_active_budget: ContextVar[ProviderBudget | None] = ContextVar("active_provider_budget", default=None)


def get_active_provider_budget() -> ProviderBudget | None:
    return _active_budget.get()


@contextmanager
def provider_budget_scope(budget: ProviderBudget | None) -> Iterator[None]:
    current = _active_budget.get()
    if current is not None and current.enabled and budget is not current:
        raise ProviderBudgetExceeded("cannot replace an active enabled provider budget scope")
    token = _active_budget.set(budget)
    try:
        yield
    finally:
        _active_budget.reset(token)
