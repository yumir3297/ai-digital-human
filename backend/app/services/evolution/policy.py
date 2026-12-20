from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_workspace import KnowledgeState
from app.models.dynamic_evolution import EvolutionPolicy
from app.services.rag.base import RetrievalScope


DEFAULT_RUNTIME_RULES: dict[str, Any] = {
    "query_aliases": {},
    "query_rewrites": {},
    "retrieval": {"top_k": 5, "candidate_k": 20},
    "scope_mode": "preserve_explicit",
    "reject_cross_scope": True,
    "reranker_mode": "resilient",
    "chunk_profile": "current",
}

_ALLOWED_RUNTIME_VALUES = {
    "scope_mode": {"preserve_explicit", "append_subject"},
    "reranker_mode": {"resilient", "stable_order"},
    "chunk_profile": {"current", "balanced"},
}


def _decode_json(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback
    return value


def normalize_runtime_rules(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Keep only bounded, runtime-safe controls from an approved proposal."""

    source = raw if isinstance(raw, dict) else {}
    rules = json.loads(json.dumps(DEFAULT_RUNTIME_RULES, ensure_ascii=False))
    for key in ("scope_mode", "reranker_mode", "chunk_profile"):
        value = source.get(key)
        if isinstance(value, str) and value in _ALLOWED_RUNTIME_VALUES[key]:
            rules[key] = value
    if isinstance(source.get("reject_cross_scope"), bool):
        rules["reject_cross_scope"] = source["reject_cross_scope"]

    for key in ("query_aliases", "query_rewrites"):
        values = source.get(key)
        if not isinstance(values, dict):
            continue
        rules[key] = {
            str(left)[:120]: str(right)[:120]
            for left, right in values.items()
            if str(left).strip() and str(right).strip()
        }

    retrieval = source.get("retrieval")
    if isinstance(retrieval, dict):
        for key, minimum, maximum in (("top_k", 1, 10), ("candidate_k", 1, 50)):
            value = retrieval.get(key)
            if isinstance(value, int):
                rules["retrieval"][key] = min(max(value, minimum), maximum)
    return rules


@dataclass(frozen=True, slots=True)
class EvolutionRuntimePolicy:
    version: int = 1
    knowledge_epoch: int = 1
    index_generation: int = 1
    candidate_id: str | None = None
    rules: dict[str, Any] = field(default_factory=lambda: normalize_runtime_rules(None))

    def rewrite_query(self, query: str, *, active_subject: str | None = None) -> str:
        value = query.strip()
        aliases = self.rules.get("query_aliases", {})
        rewrites = self.rules.get("query_rewrites", {})
        for mapping in (aliases, rewrites):
            if not isinstance(mapping, dict):
                continue
            for source, target in sorted(mapping.items(), key=lambda item: len(str(item[0])), reverse=True):
                source_text = str(source).strip()
                target_text = str(target).strip()
                if source_text and target_text:
                    value = value.replace(source_text, target_text)

        if self.rules.get("scope_mode") == "append_subject" and active_subject:
            if active_subject not in value:
                value = f"{active_subject} {value}".strip()
        return value or query.strip()

    def top_k(self, default: int = 5) -> int:
        retrieval = self.rules.get("retrieval", {})
        value = retrieval.get("top_k") if isinstance(retrieval, dict) else None
        return min(max(int(value), 1), 10) if isinstance(value, int) else default

    def candidate_k(self, default: int = 20) -> int:
        retrieval = self.rules.get("retrieval", {})
        value = retrieval.get("candidate_k") if isinstance(retrieval, dict) else None
        return min(max(int(value), 1), 50) if isinstance(value, int) else default

    def reranker_mode(self, default: str = "resilient") -> str:
        value = self.rules.get("reranker_mode")
        return value if value in _ALLOWED_RUNTIME_VALUES["reranker_mode"] else default

    def chunk_profile(self, default: str = "current") -> str:
        value = self.rules.get("chunk_profile")
        return value if value in _ALLOWED_RUNTIME_VALUES["chunk_profile"] else default

    def scope(
        self,
        current: RetrievalScope | None,
        *,
        subject_entry_id: int | None = None,
    ) -> RetrievalScope | None:
        # Dynamic policies may narrow an already explicit scope.  They never
        # replace a visitor's explicit subject with a policy-provided subject,
        # and no policy can disable the cross-scope guard for a subject-bound
        # request.  A false reject_cross_scope value is therefore only
        # meaningful for an unbound category/source scope; it cannot widen a
        # visitor's selected attraction.
        reject_cross_scope = bool(self.rules.get("reject_cross_scope", True))
        scope_mode = self.rules.get("scope_mode")
        if current is None:
            if scope_mode == "append_subject" and subject_entry_id is not None:
                return RetrievalScope(
                    subject_entry_id=subject_entry_id,
                    reject_cross_scope=True,
                )
            return None

        effective_subject_id = current.subject_entry_id
        effective_source_id = current.source_entry_id
        if (
            effective_subject_id is None
            and not current.entry_ids
            and scope_mode == "append_subject"
        ):
            effective_subject_id = subject_entry_id

        return RetrievalScope(
            source_entry_id=effective_source_id,
            subject_entry_id=effective_subject_id,
            category=current.category,
            source_entry_ids=current.source_entry_ids,
            reject_cross_scope=True if effective_subject_id is not None else reject_cross_scope,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "candidate_id": self.candidate_id,
            "knowledge_epoch": self.knowledge_epoch,
            "index_generation": self.index_generation,
            "rules": self.rules,
        }


class EvolutionPolicyService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_runtime_policy(self, policy_key: str = "default") -> EvolutionRuntimePolicy:
        policy = await self.session.scalar(
            select(EvolutionPolicy).where(EvolutionPolicy.policy_key == policy_key)
        )
        state = await self.session.get(KnowledgeState, 1)
        epoch = state.epoch if state is not None else 1
        generation = state.index_generation if state is not None else 1
        if policy is None:
            rules = normalize_runtime_rules(None)
            if state is not None and state.index_profile in _ALLOWED_RUNTIME_VALUES["chunk_profile"]:
                rules["chunk_profile"] = state.index_profile
            return EvolutionRuntimePolicy(
                knowledge_epoch=epoch,
                index_generation=generation,
                rules=rules,
            )
        rules = normalize_runtime_rules(_decode_json(policy.rules_json, {}))
        if state is not None and state.index_profile in _ALLOWED_RUNTIME_VALUES["chunk_profile"]:
            rules["chunk_profile"] = state.index_profile
        return EvolutionRuntimePolicy(
            version=policy.version,
            # KnowledgeState is the durable visibility boundary shared by
            # publication, retrieval and answer-cache invalidation.  A policy
            # row may predate a knowledge publication, so never let its old
            # snapshot move a request back to an earlier epoch.
            knowledge_epoch=epoch,
            index_generation=generation,
            candidate_id=policy.candidate_id,
            rules=rules,
        )

    async def get_policy_row(self, policy_key: str = "default") -> EvolutionPolicy | None:
        return await self.session.scalar(
            select(EvolutionPolicy).where(EvolutionPolicy.policy_key == policy_key)
        )
