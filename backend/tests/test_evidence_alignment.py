from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx

from app.core.config import Settings
from app.schemas.chat import ChatRequest
from app.schemas.selection import SelectionContext
from app.services.avatar.stub import StubAvatarService
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.llm.prompt_builder import EvidencePromptBuilder
from app.services.llm.types import LLMStreamEvent
from app.services.qa.answer_fast_paths import resolve_faq_path
from app.services.qa.cache import QACache
from app.services.qa.faq_matcher import FAQEntry, FAQMatchResult, FAQMatcher
from app.services.qa.followup_suggestions import FollowUpSuggestionService
from app.services.qa.guided_selector import ResolvedInteraction
from app.services.qa.pipeline import QAPipeline
from app.services.qa.stream_evidence_run import StreamEvidenceRun
from app.services.rag.base import RetrievalScope, RetrievedDocument
from app.services.tts.stub import StubTTSService


def _documents(count: int) -> list[RetrievedDocument]:
    return [
        RetrievedDocument(
            title=f"资料{index}",
            content=f"第{index}条景区资料正文。",
            snippet=f"第{index}条资料摘要。",
            source=f"来源{index}.docx",
            score=1.0 - index / 100,
            entry_id=index,
            chunk_id=f"chunk-{index}",
        )
        for index in range(1, count + 1)
    ]


class _RecordingRAG:
    def __init__(self, documents: list[RetrievedDocument]) -> None:
        self.documents = documents
        self.calls: list[dict] = []

    async def retrieve(self, query, normalized_query=None, top_k=5, scope=None):
        self.calls.append(
            {
                "query": query,
                "normalized_query": normalized_query,
                "top_k": top_k,
                "scope": scope,
            }
        )
        return list(self.documents)


async def _always_true() -> bool:
    return True


async def _run_evidence(
    *,
    rag: _RecordingRAG | None = None,
    faq_documents: list[RetrievedDocument] | None = None,
    faq_sources: list[dict] | None = None,
    max_documents: int | None = None,
):
    run = StreamEvidenceRun(
        rag_service=rag or _RecordingRAG([]),
        query="介绍五明桥",
        normalized_query="介绍五明桥",
        scope=None,
        faq_documents=faq_documents,
        faq_sources=faq_sources or [],
        epoch_is_current=_always_true,
        max_documents=max_documents,
    )
    events = [event async for event in run.events()]
    assert run.outcome is not None
    return events, run.outcome


def _sources_event(events) -> list[dict]:
    source_events = [event for event in events if event.type == "sources"]
    assert len(source_events) == 1
    return source_events[0].data["docs"]


def _assert_prompt_ids_match_sources(prompt, sources: list[dict]) -> None:
    assert len(prompt.evidence) == len(sources)
    assert [item.evidence_id for item in prompt.evidence] == [
        source["evidence_id"] for source in sources
    ]


def test_rag_six_documents_are_truncated_with_prompt_to_two_sources() -> None:
    rag = _RecordingRAG(_documents(6))

    events, outcome = asyncio.run(
        _run_evidence(rag=rag, max_documents=2)
    )
    sources = _sources_event(events)

    assert [document.title for document in outcome.documents] == ["资料1", "资料2"]
    assert [source["evidence_id"] for source in sources] == ["证据1", "证据2"]
    assert [source["title"] for source in sources] == ["资料1", "资料2"]

    prompt = EvidencePromptBuilder(max_documents=2).build("介绍五明桥", outcome.documents)
    _assert_prompt_ids_match_sources(prompt, sources)
    for item, source, document in zip(prompt.evidence, sources, outcome.documents):
        assert item.evidence_id == source["evidence_id"]
        assert item.title == source["title"]
        assert item.source == source["source"]
        assert item.content == document.content
        assert source["chunk_id"] == document.chunk_id


def test_rag_without_prompt_builder_limit_does_not_invent_truncation() -> None:
    rag = _RecordingRAG(_documents(6))

    events, outcome = asyncio.run(_run_evidence(rag=rag, max_documents=None))
    sources = _sources_event(events)

    assert len(outcome.documents) == 6
    assert [source["evidence_id"] for source in sources] == [
        "证据1",
        "证据2",
        "证据3",
        "证据4",
        "证据5",
        "证据6",
    ]


def _faq_match(*, answer: str, sources: list[str]) -> FAQMatchResult:
    entry = FAQEntry(
        id="faq-1",
        category="游览",
        aliases=["怎么入园"],
        answer=answer,
        sources=sources,
    )
    return FAQMatchResult(is_hit=True, level="exact", entry=entry)


def test_styled_faq_two_sources_create_two_aligned_prompt_evidence_items() -> None:
    answer = "您可以从东门入园，沿途经过五明桥。"
    match = _faq_match(answer=answer, sources=["官方FAQ", "导览手册"])

    decision = resolve_faq_path(match, audience="child", persona="hanfu")
    assert decision is not None
    assert decision.answer is None
    assert decision.documents is not None
    assert len(decision.documents) == 2
    assert len(decision.sources) == 2
    assert [document.source for document in decision.documents] == ["官方FAQ", "导览手册"]

    events, outcome = asyncio.run(
        _run_evidence(
            faq_documents=decision.documents,
            faq_sources=decision.sources,
            max_documents=5,
        )
    )
    sources = _sources_event(events)
    prompt = EvidencePromptBuilder(max_documents=5).build("怎么入园", outcome.documents)

    _assert_prompt_ids_match_sources(prompt, sources)
    assert [item.evidence_id for item in prompt.evidence] == ["证据1", "证据2"]
    assert [source["source"] for source in sources] == ["官方FAQ", "导览手册"]
    for item, source, document in zip(prompt.evidence, sources, outcome.documents):
        assert item.source == source["source"] == document.source
        assert item.content == answer == document.content
        assert source["snippet"] == answer[:80]


def test_styled_faq_single_source_creates_one_prompt_evidence_item() -> None:
    answer = "您可以从东门入园。"
    match = _faq_match(answer=answer, sources=["官方FAQ"])

    decision = resolve_faq_path(match, audience="expert", persona="monk")
    assert decision is not None
    assert decision.answer is None
    assert decision.documents is not None
    assert len(decision.documents) == 1
    assert len(decision.sources) == 1

    events, outcome = asyncio.run(
        _run_evidence(
            faq_documents=decision.documents,
            faq_sources=decision.sources,
            max_documents=5,
        )
    )
    sources = _sources_event(events)
    prompt = EvidencePromptBuilder(max_documents=5).build("怎么入园", outcome.documents)

    _assert_prompt_ids_match_sources(prompt, sources)
    assert [item.evidence_id for item in prompt.evidence] == ["证据1"]
    assert sources[0]["evidence_id"] == "证据1"
    assert sources[0]["source"] == "官方FAQ"


def test_styled_faq_without_sources_names_its_single_unannotated_evidence() -> None:
    answer = "您可以从东门入园。"
    match = _faq_match(answer=answer, sources=[])

    decision = resolve_faq_path(match, audience="child", persona="hanfu")
    assert decision is not None
    assert decision.documents is not None
    assert len(decision.documents) == 1
    assert len(decision.sources) == 1
    assert decision.sources[0]["evidence_id"] == "证据1"
    assert decision.sources[0]["source"] == "常见问题资料（未标注来源）"

    events, outcome = asyncio.run(
        _run_evidence(
            faq_documents=decision.documents,
            faq_sources=decision.sources,
            max_documents=5,
        )
    )
    sources = _sources_event(events)
    prompt = EvidencePromptBuilder(max_documents=5).build("怎么入园", outcome.documents)

    _assert_prompt_ids_match_sources(prompt, sources)
    assert prompt.evidence[0].source == "常见问题资料（未标注来源）"
    assert sources[0]["source"] == "常见问题资料（未标注来源）"


def test_styled_faq_blank_source_is_labelled_without_gaining_evidence_items() -> None:
    answer = "您可以从东门入园。"
    match = _faq_match(answer=answer, sources=["   "])

    decision = resolve_faq_path(match, audience="child", persona="hanfu")
    assert decision is not None
    assert decision.documents is not None
    assert len(decision.documents) == 1
    assert len(decision.sources) == 1
    assert decision.sources[0]["source"] == "未标注来源"
    assert decision.documents[0].source == "未标注来源"


def test_styled_faq_sources_follow_prompt_truncation() -> None:
    answer = "您可以从东门入园，沿途经过五明桥。"
    match = _faq_match(answer=answer, sources=["官方FAQ", "导览手册"])

    decision = resolve_faq_path(match, audience="child", persona="hanfu")
    assert decision is not None
    assert decision.documents is not None

    events, outcome = asyncio.run(
        _run_evidence(
            faq_documents=decision.documents,
            faq_sources=decision.sources,
            max_documents=1,
        )
    )
    sources = _sources_event(events)
    prompt = EvidencePromptBuilder(max_documents=1).build("怎么入园", outcome.documents)

    assert len(outcome.documents) == 1
    assert len(sources) == 1
    _assert_prompt_ids_match_sources(prompt, sources)
    assert sources[0]["source"] == "官方FAQ"


def test_direct_faq_keeps_no_documents_and_its_source_payload() -> None:
    answer = "您可以从东门入园。"
    match = _faq_match(answer=answer, sources=["官方FAQ", "导览手册"])

    decision = resolve_faq_path(match, audience=None, persona="hanfu")
    assert decision is not None
    assert decision.answer == answer
    assert decision.documents is None
    assert decision.hit_level == "faq_exact"
    assert [source["evidence_id"] for source in decision.sources] == ["证据1", "证据2"]
    assert [source["source"] for source in decision.sources] == ["官方FAQ", "导览手册"]


def test_direct_faq_without_sources_stays_empty() -> None:
    match = _faq_match(answer="您可以从东门入园。", sources=[])

    decision = resolve_faq_path(match, audience="adult", persona="hanfu")
    assert decision is not None
    assert decision.answer == "您可以从东门入园。"
    assert decision.documents is None
    assert decision.sources == []


class _RecordingPromptBuilder(EvidencePromptBuilder):
    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.prompts = []

    def build(self, *args, **kwargs):
        prompt = super().build(*args, **kwargs)
        self.prompts.append(prompt)
        return prompt


class _DummyCacheRepo:
    async def get(self, _key):
        return None

    async def set(self, _key, _answer, _sources, _expires_at):
        return None

    async def invalidate(self, _key=None):
        return None


class _DummyChatLogRepo:
    async def create(self, **kwargs):
        return SimpleNamespace(id=1, **kwargs)


class _DummyGuidedSelector:
    async def resolve(self, _query, selection, _context):
        return ResolvedInteraction(
            selection=selection or SelectionContext(mode="free_chat"),
            scope=RetrievalScope(),
            resolution_source="selection",
            active_subject=None,
        )


class _RecordingLLM:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def stream_generate(self, query, _documents, *, persona=None, audience=None, memory=None):
        del persona, audience, memory
        self.queries.append(query)
        yield LLMStreamEvent(type="content", text="五明桥的讲解。")
        yield LLMStreamEvent(type="finish", finish_reason="stop")


def _pipeline(*, rag, llm) -> QAPipeline:
    return QAPipeline(
        query_rewriter=type("IdentityRewriter", (), {"rewrite": lambda self, text, _ctx=None: text})(),
        faq_matcher=FAQMatcher(),
        qa_cache=QACache(_DummyCacheRepo(), ttl_seconds=60),
        rag_service=rag,
        llm_service=llm,
        tts_service=StubTTSService(),
        avatar_service=StubAvatarService(),
        chat_log_repository=_DummyChatLogRepo(),
        guided_selector=_DummyGuidedSelector(),
        followup_suggestions=FollowUpSuggestionService(),
    )


async def _consume_pipeline(pipeline: QAPipeline) -> list:
    request = ChatRequest(
        query="介绍五明桥",
        session_id="evidence-alignment",
        text_only=True,
    )
    return [event async for event in pipeline.stream_chat(request)]


def _sse_answer() -> str:
    def payload(data: dict) -> str:
        return f"data: {json.dumps(data, ensure_ascii=False)}"

    return "\n".join(
        [
            payload({"choices": [{"delta": {"content": "五明桥的讲解。"}, "finish_reason": None}]}),
            "",
            payload({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
            "",
            "data: [DONE]",
            "",
        ]
    )


def test_pipeline_uses_injected_prompt_builder_limit_for_sources() -> None:
    rag = _RecordingRAG(_documents(6))
    builder = _RecordingPromptBuilder(max_documents=2)
    captured_payloads: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            text=_sse_answer(),
            headers={"Content-Type": "text/event-stream"},
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            llm = OpenAICompatibleLLMService(
                Settings(
                    llm_provider="deepseek",
                    llm_api_key="test-key",
                    llm_base_url="https://example.test",
                    llm_model="test-model",
                    llm_first_token_timeout_seconds=1,
                    llm_read_timeout_seconds=1,
                    llm_total_timeout_seconds=3,
                ),
                client=client,
                prompt_builder=builder,
            )
            pipeline = _pipeline(rag=rag, llm=llm)
            return await _consume_pipeline(pipeline)

    events = asyncio.run(run())
    sources = _sources_event(events)
    assert captured_payloads
    prompt = builder.prompts[-1]

    assert len(sources) == 2
    assert [source["evidence_id"] for source in sources] == ["证据1", "证据2"]
    _assert_prompt_ids_match_sources(prompt, sources)
    for item, source in zip(prompt.evidence, sources):
        assert item.title == source["title"]
        assert item.source == source["source"]


def test_pipeline_without_prompt_builder_does_not_invent_truncation() -> None:
    rag = _RecordingRAG(_documents(6))
    llm = _RecordingLLM()
    pipeline = _pipeline(rag=rag, llm=llm)

    events = asyncio.run(_consume_pipeline(pipeline))
    sources = _sources_event(events)

    assert len(sources) == 6
    assert [source["evidence_id"] for source in sources] == [
        "证据1",
        "证据2",
        "证据3",
        "证据4",
        "证据5",
        "证据6",
    ]
    assert llm.queries == ["介绍五明桥"]
