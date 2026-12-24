from __future__ import annotations

import asyncio
import json

import httpx
from sqlalchemy import select

from app.core.config import Settings
from app.models.knowledge import KnowledgeEntry
from app.models.knowledge_workspace import (
    DocumentBlock,
    KnowledgeRevision,
    RevisionEvidence,
    RevisionSubjectLink,
    SourceDocument,
    SourceDocumentVersion,
)
from app.services.knowledge.parsers import DOCXKnowledgeParser, XLSXKnowledgeParser
from app.services.knowledge.understanding import KnowledgeUnderstandingService
from app.services.rag.base import RetrievalScope
from app.services.rag.retriever import RepositoryBackedRAGService
from app.tests.async_db import open_test_session


def test_docx_parser_keeps_heading_and_body(tmp_path) -> None:
    docx = __import__("pytest").importorskip("docx")
    path = tmp_path / "guide.docx"
    document = docx.Document()
    document.add_heading("灵山大佛", level=1)
    document.add_paragraph("灵山大佛是景区地标。")
    document.add_paragraph("游客可从观景平台远眺。")
    document.save(path)

    sections = DOCXKnowledgeParser().parse(path)
    assert len(sections) == 1
    assert sections[0].title == "灵山大佛"
    assert "观景平台" in sections[0].content
    assert sections[0].locator["section_path"].startswith("段落")


def test_xlsx_parser_preserves_headers_with_each_row(tmp_path) -> None:
    openpyxl = __import__("pytest").importorskip("openpyxl")
    path = tmp_path / "schedule.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "演出安排"
    sheet.append(["项目", "适用日期", "时间"])
    sheet.append(["吉祥颂", "周末", "10:00"])
    workbook.save(path)
    workbook.close()

    sections = XLSXKnowledgeParser().parse(path)
    assert len(sections) == 1
    assert sections[0].content_type == "table_row"
    assert sections[0].content == "项目: 吉祥颂\n适用日期: 周末\n时间: 10:00"
    assert sections[0].locator["sheet"] == "演出安排"


def test_understanding_validates_evidence_and_reuses_successful_result(tmp_path) -> None:
    db_path = str(tmp_path / "understanding.db")

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            attraction = KnowledgeEntry(title="灵山大佛", category="景点信息", content="介绍", source="official", aliases="", lock_version=1)
            session.add(attraction)
            await session.flush()
            source = SourceDocument(id="source-1", name="guide.docx")
            version = SourceDocumentVersion(
                id="version-1", document_id=source.id, sha256="a" * 64, storage_path="guide.docx", original_filename="guide.docx", mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
            block = DocumentBlock(
                id="block-1", document_version_id=version.id, block_index=1, block_type="text", title="灵山大佛",
                content="灵山大佛是景区地标。", locator_json="{}", content_hash="b" * 64,
            )
            session.add_all([source, version, block])
            await session.commit()
            response = {
                "choices": [{"message": {"content": json.dumps({"cards": [{
                    "title": "灵山大佛", "category": "景点信息", "content": "灵山大佛是景区地标。",
                    "subject_entry_ids": [attraction.id], "topic_tags": ["地标"], "answerable_questions": ["灵山大佛是什么？"],
                    "evidence": [{"block_id": "block-1", "quote": "灵山大佛是景区地标。"}], "warnings": [],
                }]}, ensure_ascii=False)}}]
            }
            client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response)))
            settings = Settings(knowledge_understanding_enabled=True, llm_api_key="key", llm_base_url="https://example.invalid/v1", llm_model="deepseek-chat")
            service = KnowledgeUnderstandingService(session, settings, client=client)
            first = await service.understand_document(version.id)
            second = await service.understand_document(version.id)
            assert first.state == "succeeded"
            assert first.id == second.id
            assert json.loads(first.output_json or "{}")["cards"][0]["subject_entry_ids"] == [attraction.id]
            drafts = await service.create_drafts(first.id)
            assert len(drafts) == 1
            created_entry = await session.get(KnowledgeEntry, drafts[0].knowledge_entry_id)
            assert created_entry is not None and created_entry.draft_revision_id == drafts[0].id
            assert await session.scalar(select(RevisionEvidence.id).where(RevisionEvidence.revision_id == drafts[0].id))
            assert await session.scalar(select(RevisionSubjectLink.id).where(RevisionSubjectLink.revision_id == drafts[0].id))
            await client.aclose()
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())


def test_subject_scoped_repository_retrieval_includes_linked_published_entry(tmp_path) -> None:
    db_path = str(tmp_path / "scoped-retrieval.db")

    class QueryRewriter:
        def rewrite(self, query: str) -> str:
            return query

    class Reranker:
        def rerank(self, query, documents, *, top_k):
            from types import SimpleNamespace

            return [SimpleNamespace(document=document, score=document.score) for document in documents[:top_k]]

    async def scenario() -> None:
        engine, session = await open_test_session(db_path)
        try:
            attraction = KnowledgeEntry(title="灵山大佛", category="景点信息", content="主条目", source="official", aliases="", lock_version=1)
            material = KnowledgeEntry(title="展牌材料", category="历史文化", content="灵山大佛是景区地标。", source="sign", aliases="", lock_version=1)
            session.add_all([attraction, material])
            await session.flush()
            attraction_revision = KnowledgeRevision(
                id="rev-attraction", knowledge_entry_id=attraction.id, base_revision_id=None,
                title=attraction.title, category=attraction.category, content=attraction.content,
                source=attraction.source, aliases="",
            )
            material_revision = KnowledgeRevision(
                id="rev-material", knowledge_entry_id=material.id, base_revision_id=None,
                title=material.title, category=material.category, content=material.content,
                source=material.source, aliases="",
            )
            session.add_all([attraction_revision, material_revision])
            await session.flush()
            attraction.published_revision_id = attraction_revision.id
            material.published_revision_id = material_revision.id
            session.add(RevisionSubjectLink(id="link-1", revision_id="rev-material", subject_entry_id=attraction.id))
            await session.commit()
            service = RepositoryBackedRAGService(__import__("app.repositories.knowledge", fromlist=["KnowledgeRepository"]).KnowledgeRepository(session), QueryRewriter(), Reranker())
            documents = await service.retrieve("地标", scope=RetrievalScope(subject_entry_id=attraction.id))
            assert [document.entry_id for document in documents] == [material.id, attraction.id]
        finally:
            await session.close()
            await engine.dispose()

    asyncio.run(scenario())
