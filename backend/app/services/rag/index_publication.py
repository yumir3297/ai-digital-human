"""Generation-checked RAG publication shared by the admin API and CLI."""
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.knowledge_generation import KnowledgeGeneration
from app.repositories.knowledge_chunk import KnowledgeChunkRepository
from app.repositories.knowledge_generation import KnowledgeGenerationRepository
from app.services.rag.embedder import SentenceTransformerEmbedder
from app.services.rag.index_builder import RAGIndexBuilder, RAGIndexBuildReport
from app.services.rag.vector_store import ChromaVectorStore


async def rebuild_managed_index(session: AsyncSession, settings: Settings) -> RAGIndexBuildReport:
    """Own the transaction and keep the writer guard through post-commit validation."""
    generation_repository = KnowledgeGenerationRepository(session)
    vector_store = ChromaVectorStore(settings.chroma_persist_root, settings.rag_collection_name)
    builder = RAGIndexBuilder(
        KnowledgeChunkRepository(session),
        SentenceTransformerEmbedder(settings.embedding_model_name, cache_dir=settings.model_cache_root),
        vector_store,
        batch_size=settings.rag_index_batch_size,
    )
    async with vector_store.write_guard():
        building_generation = (await generation_repository.get()).generation
        report = await builder.build_locked(activate=False)
        prepared = report.prepared_generation_name
        if not prepared:
            raise AppError("RAG index builder returned no prepared collection.", error_code="rag_preparation_missing")
        try:
            if not await generation_repository.mark_indexed(building_generation):
                raise AppError(
                    "Knowledge changed during index build; retry the rebuild.",
                    error_code="rag_generation_conflict", status_code=409,
                )
            vector_store.fence_publication(prepared, building_generation)
            await session.commit()
            # Reacquire the generation row after commit, including a write lock on
            # SQLite where SELECT FOR UPDATE would not serialize competing bumps.
            result = await session.execute(
                update(KnowledgeGeneration)
                .where(
                    KnowledgeGeneration.id == generation_repository.SINGLETON_ID,
                    KnowledgeGeneration.generation == building_generation,
                    KnowledgeGeneration.indexed_generation == building_generation,
                )
                .values(indexed_generation=KnowledgeGeneration.indexed_generation)
            )
            if result.rowcount != 1:
                raise AppError(
                    "Knowledge changed after commit; rebuild required.",
                    error_code="rag_generation_conflict", status_code=409,
                )
            vector_store.publish_committed(prepared, building_generation)
            await session.rollback()  # release the validation lock; no further DB changes
        except BaseException:
            try:
                await session.rollback()
            finally:
                vector_store.discard_prepared(prepared)
            raise
        return report
