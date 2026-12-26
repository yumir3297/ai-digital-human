"""Isolated synthetic A/B demonstration. No production wiring or frozen inputs."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from hashlib import sha256

from app.core.config import Settings
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import (
    DocumentBlock, KnowledgeRevision, RevisionEvidence, SourceDocument, SourceDocumentVersion,
)
from app.repositories.knowledge import KnowledgeRepository
from app.repositories.quick_topic import QuickTopicRepository
from app.repositories.route import RouteRepository
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.knowledge.claim_review import (
    ClaimReviewRequest, _record_claim_review_in_transaction, visible_claim_reviews,
)
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.guided_selector import GuidedSelectionResolver
from app.tests.async_db import open_test_session
from app.tests.test_guidematch_published_fallback import RecordingPublishedRAG, _observed
from app.tests.test_pipeline import _build_test_pipeline
from eval.competition_rc.structured_support_probe import Claim, Need, supporting_documents


ENTRY_ID = 231
TITLE = "雾湾观潮台"
OLD_QUOTE = "雾湾观潮台的寄存柜周三设在北廊。"
NEW_QUOTE = "雾湾观潮台的寄存柜周三改设在南廊。"
WEDNESDAY = (("day", "wednesday"),)
WEDNESDAY_NEED = Need(ENTRY_ID, "locker_location", WEDNESDAY)
WEDNESDAY_QUERY = "雾湾观潮台周三寄存柜在哪里？"


async def _stage_revision(session, entry, revision_id, quote, *, reuse_source_from=None, extra_text="观潮台设有步道和休息区。"):
    content = quote + extra_text
    digest = sha256(content.encode()).hexdigest()
    source_suffix = reuse_source_from or revision_id
    version_id = f"document-{source_suffix}"
    block_id = f"block-{source_suffix}"
    if reuse_source_from is None:
        session.add(SourceDocumentVersion(
            id=version_id, document_id="demo-source", sha256=digest, storage_path="synthetic",
            original_filename="demo.txt", mime_type="text/plain",
        ))
        await session.flush()
        session.add(DocumentBlock(id=block_id, document_version_id=version_id, block_index=0,
                                  content=content, content_hash=digest))
    session.add(KnowledgeRevision(
        id=revision_id, knowledge_entry_id=entry.id, title=entry.title, category=entry.category,
        content=content, source=entry.source, source_document_version_id=version_id, content_hash=digest,
    ))
    await session.flush()
    session.add(RevisionEvidence(id=f"evidence-{revision_id}", revision_id=revision_id,
                                 document_block_id=block_id, quote=quote))
    entry.draft_revision_id = revision_id
    await session.commit()
    return block_id


async def _review_fixture(session, revision_id, block_id, quote, need, *, value, decision):
    # A synthetic decision, independent of the frozen questions. The sandbox
    # uses the internal fixture helper and never provisions reviewer credentials.
    await _record_claim_review_in_transaction(
        session, reviewer_id="synthetic-display-fixture", confirmed_by_human=True,
        request=ClaimReviewRequest(
            revision_id=revision_id, subject_entry_id=need.subject_id, attribute=need.attribute,
            value=value, conditions=dict(need.conditions), document_block_id=block_id,
            quote=quote, decision=decision,
        ),
    )


async def _publish(session, entry):
    draft = await session.get(KnowledgeRevision, entry.draft_revision_id)
    entry.content = draft.content
    entry.published_revision_id = draft.id
    entry.draft_revision_id = None
    await session.commit()


def _refs(documents):
    return [[doc.entry_id, doc.revision_id] for doc in documents]


class DemoReviewRAG(RecordingPublishedRAG):
    """A single explicit need from the demonstration input, never parsed from text."""

    def __init__(self, repository, need):
        super().__init__(repository)
        self.need = need

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        candidates = await super().retrieve(query, normalized_query=normalized_query, top_k=top_k, scope=scope)
        claims = []
        for revision_id in dict.fromkeys(doc.revision_id for doc in candidates if doc.revision_id):
            for row in await visible_claim_reviews(self.session, revision_id=revision_id):
                claims.append(Claim(
                    row.subject_entry_id, row.attribute, tuple(sorted(json.loads(row.conditions_json).items())),
                    row.entry_id, row.revision_id, row.quote,
                ))
        selected = supporting_documents(candidates, claims, [self.need])
        excerpts = []
        for document in selected:
            # Keep the matched quote as both the generation input and SSE
            # excerpt, so the rest of the document cannot become collateral evidence.
            quote = next(claim.quote for claim in claims if (
                (claim.subject_id, claim.attribute, claim.conditions)
                == (self.need.subject_id, self.need.attribute, self.need.conditions)
                and (claim.entry_id, claim.revision_id) == (document.entry_id, document.revision_id)
                and claim.quote in document.content
            ))
            excerpts.append(replace(document, content=quote, snippet=quote))
        return excerpts


class RecordingStub(OpenAICompatibleLLMService):
    def __init__(self):
        super().__init__(Settings(_env_file=None, llm_provider="stub"))
        self.documents = []
        self.calls = 0

    async def stream_generate(self, query, documents, **kwargs):
        self.calls += 1
        self.documents = list(documents)
        async for event in super().stream_generate(query, documents, **kwargs):
            yield event


async def _arm(session, case_id, query, need):
    repository = KnowledgeRepository(session)
    rag = DemoReviewRAG(repository, need) if need else RecordingPublishedRAG(repository)
    llm = RecordingStub()
    pipeline = _build_test_pipeline(
        rag_service=rag, llm_service=llm, llm_provider_name="stub", knowledge_repository=repository,
        guided_selector=GuidedSelectionResolver(
            repository, QuickTopicRepository(session), RouteRepository(session),
        ),
    )
    events = [event async for event in pipeline.stream_chat(ChatRequest(
        query=query, session_id=f"claim-demo-{case_id}", text_only=True,
        selection=SelectionContext(mode="attraction", attraction_id=ENTRY_ID),
    ))]
    sources, text, done = _observed(events)
    assert len(rag.calls) == 1 and events[-1].type == "done"
    assert not any(event.type == "error" for event in events)
    if sources:
        assert next(i for i, event in enumerate(events) if event.type == "sources") < next(
            i for i, event in enumerate(events) if event.type == "text"
        )
    return {
        "retrieval": [list(pair) for pair in rag.calls[0]["references"]],
        "sse_sources": [[source["entry_id"], source["revision_id"]] for source in sources],
        "sse_snippets": [source["snippet"] for source in sources],
        "generation_input": _refs(llm.documents),
        "generation_input_texts": [doc.content for doc in llm.documents],
        "generation_calls": llm.calls,
        "citation_markers": re.findall(r"\[(证据[0-9]+)\]", text),
        "text": text,
        "hit_level": done["hit_level"],
        "sse_events": [{"type": event.type, "data": event.data} for event in events],
    }


async def _compare(session, results, case_id, query, need, revision_id, *, expected_quote=None):
    ordinary = await _arm(session, case_id, query, None)
    reviewed = await _arm(session, case_id, query, need)
    current = [[ENTRY_ID, revision_id]]
    assert ordinary["retrieval"] == reviewed["retrieval"] == current, case_id
    assert ordinary["sse_sources"] == ordinary["generation_input"] == current, case_id
    assert ordinary["generation_calls"] == 1 and ordinary["citation_markers"] == ["证据1"], case_id
    assert ordinary["hit_level"] == "rag_llm_fallback", case_id
    if expected_quote:
        assert reviewed["sse_sources"] == reviewed["generation_input"] == current, case_id
        assert reviewed["sse_snippets"] == reviewed["generation_input_texts"] == [expected_quote], case_id
        assert reviewed["generation_calls"] == 1 and reviewed["citation_markers"] == ["证据1"], case_id
        assert reviewed["hit_level"] == "rag_llm_fallback" and expected_quote in reviewed["text"], case_id
        assert "休息区" not in reviewed["text"], case_id
    else:
        assert reviewed["sse_sources"] == reviewed["generation_input"] == reviewed["citation_markers"] == [], case_id
        assert reviewed["generation_calls"] == 0 and reviewed["hit_level"] == "rag_insufficient", case_id
        assert "北廊" not in reviewed["text"] and "南廊" not in reviewed["text"], case_id
    results[case_id] = {"query": query, "ordinary_rag": ordinary, "review_demo": reviewed}


async def run():
    engine, session = await open_test_session()
    results = {}
    try:
        entry = KnowledgeEntry(id=ENTRY_ID, title=TITLE, category="景点信息", content="", source="合成演示公示")
        session.add_all([entry, SourceDocument(id="demo-source", name="合成演示公示")])
        await session.commit()
        block_id = await _stage_revision(session, entry, "demo-v1", OLD_QUOTE)
        await _review_fixture(session, "demo-v1", block_id, OLD_QUOTE, WEDNESDAY_NEED,
                              value="北廊", decision="approved")
        saturday_need = Need(ENTRY_ID, "locker_location", (("day", "saturday"),))
        await _review_fixture(session, "demo-v1", block_id, OLD_QUOTE, saturday_need,
                              value="北廊", decision="rejected")
        await _publish(session, entry)
        await _compare(session, results, "reviewed-v1", WEDNESDAY_QUERY, WEDNESDAY_NEED,
                       "demo-v1", expected_quote=OLD_QUOTE)
        await _compare(session, results, "rejected-condition", "雾湾观潮台周六寄存柜在哪里？",
                       saturday_need, "demo-v1")

        await _stage_revision(session, entry, "demo-v2", NEW_QUOTE)
        await _publish(session, entry)
        assert await visible_claim_reviews(session, revision_id="demo-v1") == []
        await _compare(session, results, "unreviewed-v2", WEDNESDAY_QUERY, WEDNESDAY_NEED, "demo-v2")

        # Bind approval to a fresh draft, following the same draft-only write
        # contract; no mutation or transplantation of receipts on published v2.
        block_id = await _stage_revision(session, entry, "demo-v3", NEW_QUOTE, reuse_source_from="demo-v2")
        await _review_fixture(session, "demo-v3", block_id, NEW_QUOTE, WEDNESDAY_NEED,
                              value="南廊", decision="approved")
        await _publish(session, entry)
        await _compare(session, results, "reviewed-v3", WEDNESDAY_QUERY, WEDNESDAY_NEED,
                       "demo-v3", expected_quote=NEW_QUOTE)
        assert results["unreviewed-v2"]["ordinary_rag"]["text"] == results["reviewed-v3"]["ordinary_rag"]["text"]
        return results
    finally:
        await session.close()
        await engine.dispose()


if __name__ == "__main__":
    print(json.dumps({"kind": "independent_synthetic_display_only", "cases": asyncio.run(run())},
                     ensure_ascii=False, indent=2))
