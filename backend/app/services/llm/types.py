from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

EvidenceGap = Literal[
    "no_results", "insufficient_evidence", "retrieval_unavailable", "retrieval_not_run"
]


@dataclass(frozen=True, slots=True)
class LLMUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cached_tokens: int = 0


@dataclass(frozen=True, slots=True)
class LLMStreamEvent:
    type: Literal["content", "usage", "finish"]
    text: str = ""
    usage: LLMUsage = field(default_factory=LLMUsage)
    finish_reason: str | None = None


@dataclass(frozen=True, slots=True)
class EvidenceGapReply:
    text: str
    clarify: bool = False
    usage: LLMUsage | None = None
    generated: bool = False
