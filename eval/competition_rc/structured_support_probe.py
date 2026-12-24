"""Offline support-contract probe; NOT a production fact or question classifier.

The caller must supply independently reviewed subject/attribute/condition slots
for BOTH requests and claims. Exact matching only tests whether those slots can
be bound to a currently retrieved revision and a literal quote. It cannot tell
whether a quote entails a claim, whether review happened, or whether a model's
eventual answer is faithful. Do not feed fixture labels into production QA.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.services.rag.base import RetrievedDocument


@dataclass(frozen=True)
class Need:
    subject_id: int
    attribute: str
    conditions: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Claim:
    subject_id: int
    attribute: str
    conditions: tuple[tuple[str, str], ...]
    entry_id: int
    revision_id: str
    quote: str


def supporting_documents(
    documents: list[RetrievedDocument], claims: list[Claim], needs: list[Need],
) -> list[RetrievedDocument]:
    """Return only bound documents if *every* reviewed need has a bound claim.

    This is deliberately an exact-schema feasibility test, not a proposed
    natural-language inference gate or a substitute for human fact review.
    """
    if not needs:
        return []
    selected: dict[Need, RetrievedDocument] = {}
    for need in needs:
        if need.subject_id <= 0 or not need.attribute or need in selected:
            return []
        for document in documents:
            if not document.entry_id or not document.revision_id or not document.content:
                continue
            if any(
                claim.subject_id == need.subject_id
                and claim.attribute == need.attribute
                and claim.conditions == need.conditions
                and claim.entry_id == document.entry_id
                and claim.revision_id == document.revision_id
                and bool(claim.quote and claim.quote.strip())
                and claim.quote in document.content
                for claim in claims
            ):
                selected[need] = document
                break
        if need not in selected:
            return []
    # Preserve retrieval rank, and never pass unrelated candidates to generation.
    selected_ids = {id(document) for document in selected.values()}
    return [document for document in documents if id(document) in selected_ids]
