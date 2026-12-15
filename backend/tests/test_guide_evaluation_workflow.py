import asyncio
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_chunk import KnowledgeChunk
from app.models.knowledge_workspace import KnowledgeRevision
from app.schemas.chat import ChatRequest
from app.services.qa.guide_evaluation_runner import EvaluationCase
from app.services.qa.guide_evaluation_snapshot import EvidenceReference
from app.services.qa.guide_evaluation_workflow import attach_human_reviews, evaluate_published_cases
from app.services.qa.guide_evaluation_isolated import build_isolated_evaluation_pipeline
from app.services.qa.guide_quality_review import TurnReview


def test_snapshot_pipeline_and_human_review_workflow():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as conn:
            for table in (KnowledgeRevision.__table__, KnowledgeEntry.__table__, KnowledgeChunk.__table__):
                await conn.run_sync(table.create)
        async def respond(request):
            return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"合成回答。"},"finish_reason":null}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n', headers={"content-type": "text/event-stream"})
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                session.add_all([
                    KnowledgeEntry(id=1, title="示例", category="景点信息", content="合成资料", source="来源", aliases="", published_revision_id="r1"),
                    KnowledgeRevision(id="r1", knowledge_entry_id=1, title="示例", category="景点信息", content="合成资料", source="来源", aliases=""),
                    KnowledgeChunk(chunk_id="c1", source_entry_id=1, revision_id="r1", chunk_index=0, title="示例", category="景点信息", content="合成资料", source="来源"),
                ])
                await session.flush()
                calls = []
                async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
                    def factory(snapshots):
                        calls.append(True)
                        return build_isolated_evaluation_pipeline(snapshots, client=client,
                            settings=Settings(llm_provider="openai", llm_api_key="test", llm_base_url="https://example.test", llm_model="test"))
                    kwargs = dict(references=[EvidenceReference(entry_id=1, revision_id="r1", chunk_id="c1")],
                        captured_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
                        cases=[EvaluationCase(case_id="case", turns=[ChatRequest(query="介绍示例", session_id="eval", text_only=True)])],
                        run_id="run", model_label="mock", pipeline_factory=factory)
                    result = await evaluate_published_cases(session, **kwargs)
                    row = result["results"][0]
                    assert row["prompt_observations"][0]["evidence"][0]["status"] == "rendered_content_matches"
                    assert result["evidence_manifest"]["usage_verified"] is False
                    answer = next(e["data"]["text"] for e in row["events"] if e["type"] == "text" and e["data"].get("is_complete"))
                    review = TurnReview(run_id="run", case_id="case", reviewer_id="人工", answer=answer, claims=[],
                        topic="pass", directness="pass", ordering="pass", repetition="not_applicable", interaction="not_applicable", notes="合成测试")
                    assert len(attach_human_reviews(result, [review])["human_reviews"]) == 1
                    with pytest.raises(ValueError):
                        attach_human_reviews(result, [review.model_copy(update={"answer": "错误回答"})])
                    with pytest.raises(ValueError):
                        attach_human_reviews(result, [review, review])
                    entry = await session.get(KnowledgeEntry, 1)
                    entry.withdrawn_at = kwargs["captured_at"]
                    await session.flush()
                    with pytest.raises(ValueError):
                        await evaluate_published_cases(session, **kwargs)
                    assert len(calls) == 1
        finally:
            await engine.dispose()
    asyncio.run(scenario())
