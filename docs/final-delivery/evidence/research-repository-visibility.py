"""Real repository retrieval with isolated in-memory SQLite; synthetic records."""
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'backend'))
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge import KnowledgeRepository
from app.services.rag.base import RetrievalScope
from app.services.rag.query_rewriter import QueryRewriter
from app.services.rag.reranker import Reranker
from app.services.rag.retriever import RepositoryBackedRAGService
from app.tests.async_db import open_test_session

# Hand-authored facts and labels are fictional. Each relevant set is frozen
# independently of the retrieved results; source_entry scope expresses the
# visitor's selection, not a relevance guarantee.
ENTRIES = [
    (1, '甲景区莲花池', '莲花池位于甲景区东门。', '莲花池', 'r1'),
    (2, '乙景区莲花池', '莲花池位于乙景区西门。', '莲花池', 'r2'),
    (3, '甲景区钟楼', '钟楼位于甲景区北门。', '钟楼', None),
]
CASES = [
    ('published_unscoped', '莲花池', None, [1], [2]),
    ('published_scope_1', '莲花池', 1, [1], []),
    ('wrong_selection', '莲花池', 2, [1], [2]),
    ('literal_miss', '莲花池在哪里', None, [1], []),
    ('scope_ignores_query', '钟楼', 1, [], [1]),
    ('unpublished_entry', '钟楼', None, [], []),
    ('withdrawn_unscoped', '莲花池', None, [], [2]),
    ('withdrawn_scoped', '莲花池', 1, [], []),
]

async def run():
    engine, session = await open_test_session()
    try:
        entries = {}
        for ident, title, content, alias, revision_id in ENTRIES:
            entry = KnowledgeEntry(id=ident, title=title, category='景点信息', content=content,
                                   source='synthetic-fixture', aliases=alias)
            entries[ident] = entry
            session.add(entry)
            await session.flush()
            if revision_id:
                session.add(KnowledgeRevision(id=revision_id, knowledge_entry_id=ident, title=title,
                                              category=entry.category, content=content,
                                              source=entry.source, aliases=alias))
                await session.flush()
                entry.published_revision_id = revision_id
        await session.commit()
        service = RepositoryBackedRAGService(KnowledgeRepository(session), QueryRewriter(), Reranker())
        results = []
        for ident, query, scope_id, relevant, irrelevant in CASES:
            if ident == 'withdrawn_unscoped':
                entries[1].withdrawn_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
                await session.commit()
            start = time.perf_counter_ns()
            docs = await service.retrieve(query, normalized_query=query, top_k=5,
                                          scope=RetrievalScope(source_entry_id=scope_id) if scope_id else None)
            elapsed = round((time.perf_counter_ns() - start) / 1_000_000, 3)
            ids = [d.entry_id for d in docs]
            results.append({'id': ident, 'query': query, 'scope_entry_id': scope_id,
                            'expected_relevant_ids': relevant, 'expected_irrelevant_ids': irrelevant,
                            'documents': [{'entry_id': d.entry_id, 'revision_id': d.revision_id,
                                           'title': d.title, 'content': d.content, 'score': d.score} for d in docs],
                            'returned_relevant_ids': [i for i in ids if i in relevant],
                            'returned_irrelevant_ids': [i for i in ids if i in irrelevant],
                            'unclassified_ids': [i for i in ids if i not in relevant and i not in irrelevant],
                            'missing_relevant_ids': [i for i in relevant if i not in ids],
                            'elapsed_ms_single_run': elapsed})
        print(json.dumps({'fixture': 'synthetic; directly seeded publication state, not publication service',
                          'backend': 'SQLite in-memory; RepositoryBackedRAGService; stable_order reranker',
                          'entries': ENTRIES, 'cases': results}, ensure_ascii=False, indent=2))
    finally:
        await session.close()
        await engine.dispose()

asyncio.run(run())
