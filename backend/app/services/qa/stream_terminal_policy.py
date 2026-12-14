from dataclasses import dataclass


@dataclass(frozen=True)
class StreamTerminalPolicy:
    degraded: bool
    incomplete: bool
    completion: str
    hit_level: str
    provider: str
    should_cache: bool


_NORMAL_FINISH_REASON = "stop"
_DEGRADED_FINISH_PREFIXES = ("fallback_", "interrupted_")


def resolve_terminal_policy(
    *,
    finish_reason: str | None,
    faq_documents_present: bool,
    cache_allowed: bool,
    llm_hit_level: str,
    fallback_hit_level: str,
    llm_provider: str,
) -> StreamTerminalPolicy:
    reason = (finish_reason or "").strip().lower()
    degraded = reason.startswith(_DEGRADED_FINISH_PREFIXES)
    if degraded:
        incomplete = reason.startswith("interrupted_") and not faq_documents_present
    else:
        # Only an explicit provider "stop" is a trustworthy complete terminal.
        # Missing, truncated, filtered, or vendor-specific reasons stay incomplete.
        incomplete = reason != _NORMAL_FINISH_REASON
    return StreamTerminalPolicy(
        degraded=degraded,
        incomplete=incomplete,
        completion="incomplete" if incomplete else "complete",
        hit_level=fallback_hit_level if degraded else llm_hit_level,
        provider="evidence_fallback" if degraded else llm_provider,
        should_cache=cache_allowed and not degraded and not incomplete,
    )
