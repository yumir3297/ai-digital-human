"""Clarify unscoped homonymous places only when publication links prove a conflict."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import RevisionSubjectLink
from app.services.rag.base import RetrievalScope


class AmbiguousSubjectResolver:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def clarification(self, query: str, scope: RetrievalScope | None) -> str | None:
        if scope is not None and not scope.is_empty():
            return None
        # Only consider current, published revisions. Never infer a site's
        # identity from its prose or a similarity score.
        rows = (await self.session.execute(
            select(KnowledgeEntry.id, KnowledgeEntry.title,
                   RevisionSubjectLink.subject_entry_id)
            .outerjoin(RevisionSubjectLink,
                       RevisionSubjectLink.revision_id == KnowledgeEntry.published_revision_id)
            .where(KnowledgeEntry.category == "景点信息",
                   KnowledgeEntry.published_revision_id.is_not(None),
                   KnowledgeEntry.withdrawn_at.is_(None))
        )).all()
        if not rows:
            return None
        titles = {row.id: row.title for row in rows}
        # A homonym must be present in the question and name published entries
        # bound to two distinct subjects, not just two chunks of one subject.
        targets: dict[str, set[int]] = {}
        for row in rows:
            if row.subject_entry_id not in titles:
                continue
            title = row.title.strip()
            # Prefixes correspond to published venue names at the start of
            # titles such as "观云台夜场安排". Do not derive entities from prose.
            for length in range(3, len(title) + 1):
                prefix = title[:length]
                if prefix not in query:
                    break
                targets.setdefault(prefix, set()).add(row.subject_entry_id)
        names = [name for name, subjects in targets.items() if len(subjects) > 1]
        if not names:
            return None
        # A request about both sites is not an unresolved single-site request.
        if any(marker in query for marker in ("两个景区", "两处景区", "两个园区", "两处园区")):
            return None
        name = max(names, key=len)
        subjects = targets[name]
        # A title qualifier naming just one published document disambiguates
        # that activity even when the base venue name exists at both sites.
        if any(row.subject_entry_id in subjects and row.title.startswith(name)
               and len(row.title) > len(name) and row.title[len(name):] in query
               for row in rows):
            return None
        # If the visitor explicitly names one (or all) of the bound subjects,
        # let ordinary scoped retrieval/comparison handle the question.
        for subject in subjects:
            anchor = titles.get(subject, "")
            if any(anchor[:length] in query for length in range(2, len(anchor) + 1)):
                return None
        return f"“{name}”在多个景区都有资料。请确认您要问的是哪个景区的{name}？"
