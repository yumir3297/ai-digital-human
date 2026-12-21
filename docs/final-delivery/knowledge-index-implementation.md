# I7 managed index implementation evidence

Implementation base: `0998a4421b924f06687a99b4ba97cf14b3f30200`.

## Changes

- Moved the existing cached embedder factory into `services/rag/embedder.py`; chat, workers (through chat compatibility export), and managed rebuild now share it. Production model loads remain `local_files_only=True`; explicit `simple-dev-embedder` remains available.
- Documented initial explicit rebuild, offline model provisioning/model changes, and how to distinguish fallback from verified vector retrieval in `docs/knowledge-workspace-operations.md`.
- Kept managed rebuild writer guard, generation CAS, fence, post-commit validation, and failure rollback paths unchanged.

## Targeted checks

- `PYTHONPATH=backend /Users/yumir/RuanJianBei/backend/.venv/bin/python -m pytest backend/app/tests/test_embedder.py backend/app/tests/test_knowledge_index_admin.py backend/app/tests/test_vector_store_generations.py backend/app/tests/test_chroma_retriever_freshness.py` — 31 passed.
- `PYTHONPATH=backend /Users/yumir/RuanJianBei/backend/.venv/bin/python -m pytest backend/app/tests/test_knowledge_generation.py backend/app/tests/test_vector_store_p0_regressions.py backend/app/tests/test_vector_store_pointer_recovery.py` — 36 passed.

Both commands used the existing backend venv, without a Q3 overlay. The requested real PostgreSQL + Chroma isolated initial-publication/rebuild/incremental-publication/withdrawal scenario was not run: no disposable `GUIDE_TEST_POSTGRES_URL` or Q3 overlay was available in this worktree/session. No real-model retrieval is claimed; the test suite's development/fake embedders only verify plumbing. No production model was downloaded.
