from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(slots=True)
class RetrievedDocument:
    title: str
    content: str = ""
    snippet: str = ""
    source: str = ""
    score: float = 0.0
    entry_id: int | None = None
    revision_id: str | None = None
    chunk_id: str | None = None


@dataclass(frozen=True, slots=True)
class RetrievalScope:
    source_entry_id: int | None = None
    subject_entry_id: int | None = None
    category: str | None = None
    source_entry_ids: tuple[int, ...] = ()
    reject_cross_scope: bool = True

    def __post_init__(self) -> None:
        ids = self.source_entry_ids
        if not isinstance(ids, tuple):
            raise ValueError("source_entry_ids must be a tuple")
        if self.source_entry_id is not None and ids:
            raise ValueError("single and multiple entry scopes cannot be combined")
        if self.source_entry_id is not None and self.subject_entry_id is not None:
            raise ValueError("single and subject entry scopes cannot be combined")
        if ids and self.subject_entry_id is not None:
            raise ValueError("multiple and subject entry scopes cannot be combined")
        if any(type(item) is not int or item <= 0 for item in ids):
            raise ValueError("entry IDs must be positive integers")
        if self.source_entry_id is not None and (
            type(self.source_entry_id) is not int or self.source_entry_id <= 0
        ):
            raise ValueError("entry ID must be a positive integer")
        if self.subject_entry_id is not None and (
            type(self.subject_entry_id) is not int or self.subject_entry_id <= 0
        ):
            raise ValueError("subject entry ID must be a positive integer")
        normalized = tuple(sorted(set(ids)))
        if len(normalized) == 1:
            object.__setattr__(self, "source_entry_id", normalized[0])
            normalized = ()
        object.__setattr__(self, "source_entry_ids", normalized)

    @property
    def entry_ids(self) -> frozenset[int]:
        if self.source_entry_id is not None:
            return frozenset((self.source_entry_id,))
        return frozenset(self.source_entry_ids)

    def is_empty(self) -> bool:
        return not self.entry_ids and self.subject_entry_id is None and self.category is None


class BaseRAGService(ABC):
    @abstractmethod
    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        """Retrieve the most relevant knowledge snippets."""
