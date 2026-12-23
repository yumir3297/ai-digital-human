from dataclasses import dataclass

from app.services.qa.answer_styler import no_evidence_reply
from app.services.qa.stream_answer import INLINE_EVIDENCE
from app.services.qa.stream_finalization import resolve_final_answer
from app.services.qa.stream_terminal_policy import (
    StreamTerminalPolicy,
    resolve_terminal_policy,
)


@dataclass(frozen=True)
class FinalizedStreamGeneration:
    answer: str
    policy: StreamTerminalPolicy
    sources: list[dict]
    evidence_gap: bool = False


def finalize_stream_generation(
    *,
    generated_answer: str,
    finish_reason: str | None,
    faq_documents_present: bool,
    cache_allowed: bool,
    llm_hit_level: str,
    fallback_hit_level: str,
    llm_provider: str,
    faq_answer: str,
    persona: str | None,
    faq_sources: list[dict],
    sources: list[dict],
) -> FinalizedStreamGeneration:
    """Resolve the canonical answer and its terminal metadata as one decision."""
    valid_ids = {source["evidence_id"] for source in sources}
    generated_answer = INLINE_EVIDENCE.sub(
        lambda match: match[0] if match[1] in valid_ids else "", generated_answer
    )
    cited_ids = set(INLINE_EVIDENCE.findall(generated_answer))
    if faq_documents_present and not cited_ids and not (
        finish_reason and finish_reason.startswith(("fallback_", "interrupted_"))
    ):
        finish_reason = "fallback_missing_citation"

    policy = resolve_terminal_policy(
        finish_reason=finish_reason,
        faq_documents_present=faq_documents_present,
        cache_allowed=cache_allowed,
        llm_hit_level=llm_hit_level,
        fallback_hit_level=fallback_hit_level,
        llm_provider=llm_provider,
    )
    answer = resolve_final_answer(
        generated_answer=generated_answer,
        degraded=policy.degraded,
        faq_documents_present=faq_documents_present,
        faq_answer=faq_answer,
        persona=persona,
        faq_sources=faq_sources,
    )
    if faq_documents_present and policy.degraded:
        return FinalizedStreamGeneration(answer=answer, policy=policy, sources=faq_sources)
    if not cited_ids:
        return FinalizedStreamGeneration(
            answer=no_evidence_reply(persona) if policy.degraded else "",
            policy=policy,
            sources=[],
            evidence_gap=not policy.degraded,
        )
    return FinalizedStreamGeneration(
        answer=answer,
        policy=policy,
        sources=[source for source in sources if source["evidence_id"] in cited_ids],
    )
