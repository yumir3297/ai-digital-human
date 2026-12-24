from __future__ import annotations

import json
from hashlib import sha256
from time import perf_counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.faq import FAQRepository
from app.services.qa.faq_semantic_index import FAQSemanticIndex, FAQSemanticMatch
from app.services.qa.faq_semantic_gate import FAQSemanticGate
from app.services.rag.embedder import BaseEmbedder


@dataclass(slots=True)
class FAQEntry:
    id: str
    category: str
    aliases: list[str]
    answer: str
    sources: list[str]

    @property
    def version(self) -> str:
        return faq_version(self.category, self.aliases, self.answer, self.sources)


def faq_version(category: str, aliases: list[str], answer: str, sources: list[str]) -> str:
    payload = json.dumps([category, aliases, answer, sources], ensure_ascii=False)
    return sha256(payload.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class FAQMatchResult:
    is_hit: bool
    level: str = "none"
    entry: FAQEntry | None = None
    matched_alias: str | None = None

    @property
    def answer(self) -> str:
        return self.entry.answer if self.entry else ""

    @property
    def sources(self) -> list[str]:
        return self.entry.sources if self.entry else []


class FAQMatcher:
    def __init__(self) -> None:
        self.entries: list[FAQEntry] = []
        self.exact_index: dict[str, FAQEntry] = {}
        self.semantic_index: FAQSemanticIndex | None = None
        self.semantic_gate = FAQSemanticGate()

    def clear(self) -> None:
        self.entries.clear()
        self.exact_index.clear()
        if self.semantic_index is not None:
            self.semantic_index.clear()
        self.semantic_gate.build([])

    def add(self, faq_entries: list[FAQEntry]) -> None:
        self.entries.extend(faq_entries)
        for entry in faq_entries:
            for alias in entry.aliases:
                self.exact_index[self._normalize(alias)] = entry
        self.semantic_gate.build(self.entries)

    def load_from_file(self, path: Path) -> None:
        if not path.exists():
            return
        raw_data = json.loads(path.read_text(encoding="utf-8"))
        entries = [
            FAQEntry(
                id=item["id"],
                category=item["category"],
                aliases=item["aliases"],
                answer=item["answer"],
                sources=item.get("sources", []),
            )
            for item in raw_data
        ]
        self.add(entries)

    async def load_from_db(self, session: AsyncSession) -> None:
        records = await FAQRepository(session).list_all()
        entries = [
            FAQEntry(
                id=record.id,
                category=record.category,
                aliases=json.loads(record.aliases_json),
                answer=record.answer,
                sources=json.loads(record.sources_json),
            )
            for record in records
        ]
        self.add(entries)

    async def reload(self, session: AsyncSession) -> float:
        start = perf_counter()
        self.clear()
        await self.load_from_db(session)
        if self.semantic_index is not None:
            try:
                self.semantic_index.build(self.entries)
            except Exception:
                self.semantic_index = None
                raise
        return (perf_counter() - start) * 1000

    def ensure_semantic_index(self, embedder: BaseEmbedder, threshold: float) -> float:
        alias_count = sum(len(entry.aliases) for entry in self.entries)
        if (
            self.semantic_index is not None
            and self.semantic_index.model_name == embedder.model_name
            and self.semantic_index.threshold == threshold
            and self.semantic_index.alias_count == alias_count
        ):
            return 0.0

        candidate = FAQSemanticIndex(embedder, threshold)
        elapsed = candidate.build(self.entries)
        self.semantic_index = candidate
        return elapsed

    def match_exact(self, query: str) -> FAQEntry | None:
        return self.exact_index.get(self._normalize(query))

    def match_fuzzy(self, query: str) -> FAQEntry | None:
        return self._match_fuzzy(query, self.semantic_gate.decide(query).allowed_entry_ids)

    def _match_fuzzy(self, query: str, allowed_ids: frozenset[str]) -> FAQEntry | None:
        normalized = self._normalize(query)
        if not allowed_ids:
            # Generic aliases lack entity metadata. Allow only a trailing
            # question particle, still as a non-exact candidate for GuideMatch.
            stem = normalized.rstrip("呢吗呀啊？?")
            entry = self.exact_index.get(stem) if stem and stem != normalized else None
            return entry if entry and entry.category == "general" else None
        best_score = 0.0
        best_entry: FAQEntry | None = None
        for entry in self.entries:
            if entry.id not in allowed_ids:
                continue
            for alias in entry.aliases:
                score = SequenceMatcher(None, normalized, self._normalize(alias)).ratio()
                if score > best_score:
                    best_score = score
                    best_entry = entry
        return best_entry if best_score >= 0.72 else None

    def match_semantic(self, query: str, embedding_fn=None) -> FAQSemanticMatch | None:
        del embedding_fn
        if self.semantic_index is None:
            return None
        return self._match_semantic(query, self.semantic_gate.decide(query).allowed_entry_ids)

    def _match_semantic(self, query: str, allowed_ids: frozenset[str]) -> FAQSemanticMatch | None:
        if self.semantic_index is None or not allowed_ids:
            return None
        return self.semantic_index.match(query, allowed_entry_ids=allowed_ids)

    def match(self, query: str, embedding_fn=None) -> FAQMatchResult:
        exact = self.match_exact(query)
        if exact:
            return FAQMatchResult(is_hit=True, level="exact", entry=exact)
        allowed_ids = self.semantic_gate.decide(query).allowed_entry_ids
        fuzzy = self._match_fuzzy(query, allowed_ids)
        if fuzzy:
            return FAQMatchResult(is_hit=True, level="fuzzy", entry=fuzzy)
        semantic = self._match_semantic(query, allowed_ids)
        if semantic:
            return FAQMatchResult(is_hit=True, level="semantic", entry=semantic.entry, matched_alias=semantic.alias)
        return FAQMatchResult(is_hit=False)

    @staticmethod
    def _normalize(text: str) -> str:
        return "".join(text.strip().lower().split())
