"""Offline BGE + real Chroma candidate ordering vs production BM25 reranking."""
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['ANONYMIZED_TELEMETRY'] = 'False'
sys.path.insert(0, str(Path.cwd() / 'backend'))
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.repositories.knowledge_chunk import KnowledgeChunkRepository
from app.services.rag.base import RetrievedDocument
from app.services.rag.bm25_reranker import BM25Reranker
from app.services.rag.embedder import SentenceTransformerEmbedder
from app.services.rag.index_builder import RAGIndexBuilder
from app.services.rag.reranker import Reranker
from app.services.rag.vector_store import ChromaVectorStore
from app.tests.async_db import open_test_session

BASE = Path('/private/var/folders/xj/5xnds6792gd7s77vmpz8hqtw0000gn/T/opencode')
MODEL = BASE / 'deploy-uv.3L107z/bge-small-zh-v15.d1J9Xi'
FIXTURE = Path('docs/final-delivery/evidence/research-vector-fixture.json')

async def main():
    raw = FIXTURE.read_bytes()
    fixture = json.loads(raw)
    by_id = {d['id']: d for d in fixture['documents']}
    engine, session = await open_test_session()
    try:
        for index, d in enumerate(fixture['documents'], 1):
            entry = KnowledgeEntry(id=index, title=d['title'], category='景点信息', content=d['text'],
                                   source='synthetic', aliases='')
            session.add(entry)
            await session.flush()
            rev = 'rev-' + d['id']
            session.add(KnowledgeRevision(id=rev, knowledge_entry_id=index, title=entry.title,
                                          category=entry.category, content=entry.content,
                                          source=entry.source, aliases=''))
            await session.flush()
            entry.published_revision_id = rev
            session.add(KnowledgeChunk(chunk_id=d['id'], source_entry_id=index, revision_id=rev,
                                       chunk_index=1, title=entry.title, category=entry.category,
                                       content=entry.content, source=entry.source))
        await session.commit()
        embedder = SentenceTransformerEmbedder(str(MODEL), local_files_only=True)
        with tempfile.TemporaryDirectory(prefix='research-vector-', dir=BASE) as temp:
            store = ChromaVectorStore(Path(temp), 'researchfixture')
            report = await RAGIndexBuilder(KnowledgeChunkRepository(session), embedder, store).build()
            stable, bm25 = Reranker(), BM25Reranker()
            rows = []
            for case in fixture['queries']:
                start = time.perf_counter_ns()
                vector = embedder.embed(case['query'])
                candidates = store.query(vector, top_k=fixture['candidate_k'])
                candidate_ms = (time.perf_counter_ns()-start)/1e6
                docs = [RetrievedDocument(title=by_id[item.id]['title'], content=item.document,
                                          snippet=item.document[:160], source='synthetic',
                                          score=item.score, chunk_id=item.id) for item in candidates]
                arms = {}
                for name, reranker in [('vector_stable', stable), ('vector_bm25', bm25)]:
                    start = time.perf_counter_ns()
                    ranked = reranker.rerank(case['query'], docs, top_k=fixture['top_k'])
                    elapsed = (time.perf_counter_ns()-start)/1e6
                    ids = [item.document.chunk_id for item in ranked]
                    arms[name] = {'ids': ids, 'scores': [round(item.score, 6) for item in ranked],
                                  'relevant_returned': [i for i in ids if i in case['relevant']],
                                  'irrelevant_returned': [i for i in ids if i not in case['relevant']],
                                  'missing_relevant': [i for i in case['relevant'] if i not in ids],
                                  'rerank_ms': round(elapsed, 3)}
                rows.append({'id': case['id'], 'query': case['query'], 'relevant': case['relevant'],
                             'candidate_ids': [x.id for x in candidates],
                             'candidate_vector_scores': [round(x.score, 6) for x in candidates],
                             'shared_embedding_and_chroma_ms': round(candidate_ms, 3), 'arms': arms})
            print(json.dumps({'fixture_sha256': hashlib.sha256(raw).hexdigest(),
                              'model': 'BAAI/bge-small-zh-v1.5',
                              'model_revision_provided': '7999e1d3359715c523056ef9478215996d62a620',
                              'model_revision_note': 'Provided by operator; local files loaded without independent revision verification.',
                              'index_count': report.indexed_chunks, 'rows': rows}, ensure_ascii=False, indent=2))
    finally:
        await session.close()
        await engine.dispose()

asyncio.run(main())
