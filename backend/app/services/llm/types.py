from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True, slots=True)
class LLMUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0

    def estimated_cost_micros(self, *, prompt_rate: int, completion_rate: int) -> int:
        """Estimate spend from configured per-million-token rates."""

        prompt_tokens = max(self.prompt_tokens - self.cached_tokens, 0)
        return max(
            round((prompt_tokens * prompt_rate + self.completion_tokens * completion_rate) / 1_000_000),
            0,
        )


@dataclass(frozen=True, slots=True)
class LLMStreamEvent:
    type: Literal["content", "usage", "finish"]
    text: str = ""
    usage: LLMUsage = field(default_factory=LLMUsage)
    finish_reason: str | None = None
