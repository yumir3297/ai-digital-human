"""Fail-closed retrieval consumer for an approved guide knowledge package."""
from __future__ import annotations

from datetime import UTC, datetime
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.services.knowledge.guide_package_gate import GuidePackage, check_guide_package_for_use
from app.services.rag.base import BaseRAGService, RetrievedDocument, RetrievalScope


class ReviewedGuidePackageConsumer(BaseRAGService):
    """Expose only evidence bound to a package that passes the use-time gate.

    This is intentionally a narrow adapter: normal chat keeps using the
    existing RAG service unless a reviewed package is explicitly injected.
    A failed gate returns no evidence, so the pipeline cannot silently fall
    back to an unbound document for a package-scoped narration.
    """

    def __init__(self, *, session: AsyncSession, package: GuidePackage, upstream: BaseRAGService,
                 attestation=None, trusted_keys=None, current_packages=None) -> None:
        self.session = session
        self.package = package
        self.upstream = upstream
        self.attestation = attestation
        self.trusted_keys = trusted_keys
        self.current_packages = current_packages

    async def is_current(self) -> bool:
        """Recheck the package; a DB/check failure must not release content."""
        try:
            return not await check_guide_package_for_use(
                self.session, self.package, now=datetime.now(UTC),
                attestation=self.attestation, trusted_keys=self.trusted_keys,
                current_packages=self.current_packages,
            )
        except Exception:
            return False

    async def retrieve(
        self,
        query: str,
        normalized_query: str | None = None,
        top_k: int = 5,
        scope: RetrievalScope | None = None,
    ) -> list[RetrievedDocument]:
        if not await self.is_current():
            return []

        allowed = defaultdict(list)
        for item in self.package.facts:
            key = (
                item.binding.entry_id,
                item.binding.revision_id,
                item.binding.chunk_id,
                item.binding.source_ref,
            )
            allowed[key].append(item.binding)
        documents = await self.upstream.retrieve(
            query,
            normalized_query=normalized_query,
            top_k=top_k,
            scope=scope,
        )
        # Retrieval may involve external indexes and awaits. Recheck after it
        # returns; this narrows but does not eliminate concurrent change races.
        if not await self.is_current():
            return []

        result = []
        emitted = set()
        for document in documents:
            key = (
                document.entry_id,
                document.revision_id,
                document.chunk_id,
                document.source,
            )
            bindings = allowed.get(key)
            if not bindings or (scope and scope.source_entry_id is not None and document.entry_id != scope.source_entry_id):
                continue
            binding = bindings[0]
            row = (await self.session.execute(
                select(KnowledgeChunk.content, KnowledgeRevision.title)
                .join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeChunk.revision_id)
                .join(KnowledgeEntry, KnowledgeEntry.id == KnowledgeChunk.source_entry_id)
                .where(KnowledgeEntry.id == binding.entry_id,
                       KnowledgeEntry.withdrawn_at.is_(None),
                       KnowledgeEntry.published_revision_id == binding.revision_id,
                       KnowledgeRevision.knowledge_entry_id == binding.entry_id,
                       KnowledgeChunk.chunk_id == binding.chunk_id,
                       KnowledgeChunk.revision_id == binding.revision_id,
                       KnowledgeChunk.source == binding.source_ref,
                       KnowledgeRevision.source == binding.source_ref)
            )).first()
            if row is None:
                return []
            content, title = row
            # Never accept untrusted index text, including a forged snippet.
            if document.content != content or (document.snippet and document.snippet not in content):
                continue
            for binding in bindings:
                if binding.evidence_quote not in content:
                    return []
                quote_key = (key, binding.evidence_quote)
                if quote_key in emitted:
                    continue
                emitted.add(quote_key)
                result.append(RetrievedDocument(
                    title=title, content=binding.evidence_quote, snippet=binding.evidence_quote,
                    source=binding.source_ref, score=document.score,
                    entry_id=binding.entry_id, revision_id=binding.revision_id, chunk_id=binding.chunk_id,
                ))
        return result
