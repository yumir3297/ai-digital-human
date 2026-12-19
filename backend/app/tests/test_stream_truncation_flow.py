from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import httpx

from app.core.config import Settings
from app.services.llm.openai_compatible import OpenAICompatibleLLMService
from app.services.qa.stream_answer_completion_factory import StreamAnswerCompletionFactory
from app.services.qa.stream_completion import StreamCompletionCoordinator
from app.services.qa.stream_events import StreamEvent
from app.services.qa.stream_generation_run import StreamGenerationRun
from app.services.qa.stream_turn import StreamTurn
from app.services.rag.base import RetrievedDocument


def documents() -> list[RetrievedDocument]:
    return [
        RetrievedDocument(
            title="灵山大佛",
            content="灵山大佛高88米，位于祥符禅寺北侧。",
            snippet="灵山大佛高88米。",
            source="官方景点资料.docx",
            score=0.98,
        )
    ]


def llm_settings() -> Settings:
    return Settings(
        llm_provider="deepseek",
        llm_api_key="test-key",
        llm_base_url="https://api.deepseek.com",
        llm_model="deepseek-v4-pro",
        llm_first_token_timeout_seconds=1,
        llm_read_timeout_seconds=1,
        llm_total_timeout_seconds=3,
    )


def sse_with(finish_reason: str | None) -> str:
    def payload(data: dict) -> str:
        return f"data: {json.dumps(data, ensure_ascii=False)}"

    frames = [
        payload({"choices": [{"delta": {"content": "灵山大佛高"}, "finish_reason": None}]}),
        "",
    ]
    if finish_reason is not None:
        frames.extend(
            [
                payload({"choices": [{"delta": {}, "finish_reason": finish_reason}]}),
                "",
            ]
        )
    frames.extend(["data: [DONE]", ""])
    return "\n".join(frames)


async def _run_flow(
    *,
    finish_reason: str | None,
    faq_documents_present: bool,
    provider_error: Exception | None = None,
) -> dict:
    cache_calls: list[tuple] = []
    persisted: list[dict] = []

    async def cache_writer(*args, **kwargs) -> None:
        cache_calls.append((args, kwargs))

    async def persist_interaction(**kwargs):
        persisted.append(kwargs)
        return 42

    async def handler(_: httpx.Request) -> httpx.Response:
        if provider_error is not None:
            raise provider_error
        return httpx.Response(
            200,
            text=sse_with(finish_reason),
            headers={"Content-Type": "text/event-stream"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = OpenAICompatibleLLMService(llm_settings(), client=client)
        turn = StreamTurn(
            llm_source=service.stream_generate("大佛有多高", documents()),
            tts_session=None,
            streaming_requested=False,
            text_only=True,
            faq_documents_present=faq_documents_present,
            epoch_is_current=_epoch_is_current,
            audio_worker=lambda *args, **kwargs: None,
            adapt_tts_event=lambda _event: (),
            coerce_llm_event=lambda item: item,
        )
        generation_run = StreamGenerationRun(
            turn_factory=SimpleNamespace(create=lambda **_: (turn, False)),
            turn_kwargs={},
            finalization_kwargs={
                "faq_documents_present": faq_documents_present,
                "cache_allowed": True,
                "llm_hit_level": "rag",
                "fallback_hit_level": "rag_llm_fallback",
                "llm_provider": "deepseek",
                "faq_answer": "完整 FAQ 回答。",
                "persona": "monk",
                "faq_sources": [],
            },
        )
        stream_events = [event async for event in generation_run.events()]

    outcome = generation_run.outcome
    assert outcome is not None
    assert outcome.error_event is None
    assert outcome.finalized is not None

    factory = StreamAnswerCompletionFactory(
        completion=StreamCompletionCoordinator(),
        cache_writer=cache_writer,
        persist_interaction=persist_interaction,
        blind_spot_tracker=None,
        request=SimpleNamespace(session_id="stream-truncation", query="大佛有多高", text_only=True),
        normalized_query="大佛有多高",
        sources=[],
        expected_epoch=None,
        start=0.0,
        active_subject=None,
        followup_event=lambda: StreamEvent(type="followups", data={"items": []}),
        done_event_builder=lambda **kwargs: StreamEvent(type="done", data=kwargs),
        faq_documents_present=faq_documents_present,
        text_only=True,
        epoch_is_current=_epoch_is_current,
    )
    completion_events = [event async for event in factory.build(outcome)]

    return {
        "stream_events": stream_events,
        "outcome": outcome,
        "completion_events": completion_events,
        "cache_calls": cache_calls,
        "persisted": persisted,
    }


async def _epoch_is_current() -> bool:
    return True


def test_openai_length_finish_keeps_partial_answer_and_marks_stream_incomplete():
    result = asyncio.run(_run_flow(finish_reason="length", faq_documents_present=False))

    outcome = result["outcome"]
    policy = outcome.finalized.policy
    assert "".join(
        event.data["token"] for event in result["stream_events"] if event.type == "text_chunk"
    ) == "灵山大佛高"
    assert outcome.finalized.answer == "灵山大佛高"
    assert policy.incomplete is True
    assert policy.completion == "incomplete"
    assert policy.degraded is False
    assert policy.provider == "deepseek"
    assert policy.hit_level == "rag"
    assert policy.should_cache is False

    text_event = next(event for event in result["completion_events"] if event.type == "text")
    done_event = next(event for event in result["completion_events"] if event.type == "done")
    assert text_event.data == {"text": "灵山大佛高", "is_complete": False}
    assert done_event.data["completion"] == "incomplete"
    assert done_event.data["degraded"] is False
    assert done_event.data["provider"] == "deepseek"
    assert done_event.data["hit_level"] == "rag"
    assert result["cache_calls"] == []
    assert result["persisted"][0]["answer"] == "灵山大佛高"


def test_openai_length_with_faq_evidence_does_not_claim_complete_text():
    result = asyncio.run(_run_flow(finish_reason="length", faq_documents_present=True))

    outcome = result["outcome"]
    assert outcome.finalized.answer == "灵山大佛高"
    assert outcome.finalized.policy.incomplete is True
    assert result["cache_calls"] == []

    text_event = next(event for event in result["completion_events"] if event.type == "text")
    done_event = next(event for event in result["completion_events"] if event.type == "done")
    assert text_event.data == {"text": "灵山大佛高", "is_complete": False}
    assert done_event.data["completion"] == "incomplete"


def test_openai_done_without_finish_reason_is_conservatively_incomplete():
    result = asyncio.run(_run_flow(finish_reason=None, faq_documents_present=False))

    outcome = result["outcome"]
    policy = outcome.finalized.policy
    assert outcome.stream_turn.llm_finish_reason is None
    assert outcome.finalized.answer == "灵山大佛高"
    assert policy.incomplete is True
    assert policy.completion == "incomplete"
    assert policy.degraded is False
    assert policy.provider == "deepseek"
    assert policy.should_cache is False

    text_event = next(event for event in result["completion_events"] if event.type == "text")
    done_event = next(event for event in result["completion_events"] if event.type == "done")
    assert text_event.data == {"text": "灵山大佛高", "is_complete": False}
    assert done_event.data["completion"] == "incomplete"
    assert done_event.data["degraded"] is False
    assert result["cache_calls"] == []


def test_openai_unknown_finish_reasons_are_conservatively_incomplete():
    for finish_reason in ("content_filter", "vendor_specific_end"):
        result = asyncio.run(_run_flow(finish_reason=finish_reason, faq_documents_present=False))

        outcome = result["outcome"]
        policy = outcome.finalized.policy
        assert outcome.stream_turn.llm_finish_reason == finish_reason
        assert outcome.finalized.answer == "灵山大佛高"
        assert policy.incomplete is True
        assert policy.completion == "incomplete"
        assert policy.degraded is False
        assert policy.provider == "deepseek"
        assert policy.should_cache is False

        text_event = next(event for event in result["completion_events"] if event.type == "text")
        done_event = next(event for event in result["completion_events"] if event.type == "done")
        assert text_event.data == {"text": "灵山大佛高", "is_complete": False}
        assert done_event.data["completion"] == "incomplete"
        assert done_event.data["degraded"] is False
        assert result["cache_calls"] == []


def test_openai_normal_stop_finishes_complete_and_caches():
    result = asyncio.run(_run_flow(finish_reason="stop", faq_documents_present=False))

    outcome = result["outcome"]
    policy = outcome.finalized.policy
    assert outcome.finalized.answer == "灵山大佛高"
    assert policy.incomplete is False
    assert policy.completion == "complete"
    assert policy.should_cache is True

    text_event = next(event for event in result["completion_events"] if event.type == "text")
    done_event = next(event for event in result["completion_events"] if event.type == "done")
    assert text_event.data == {"text": "灵山大佛高", "is_complete": True}
    assert done_event.data["completion"] == "complete"
    assert result["cache_calls"] == [(("灵山大佛高", [], None), {})]


def test_openai_provider_exception_falls_back_degraded_and_disables_cache():
    result = asyncio.run(
        _run_flow(
            finish_reason=None,
            faq_documents_present=False,
            provider_error=RuntimeError("provider unavailable"),
        )
    )

    outcome = result["outcome"]
    policy = outcome.finalized.policy
    assert outcome.stream_turn.llm_finish_reason == "fallback_provider_error"
    assert policy.degraded is True
    assert policy.incomplete is False
    assert policy.completion == "complete"
    assert policy.provider == "evidence_fallback"
    assert policy.hit_level == "rag_llm_fallback"
    assert policy.should_cache is False
    assert result["cache_calls"] == []
    assert "AI讲解服务暂时不可用" in outcome.finalized.answer

    done_event = next(event for event in result["completion_events"] if event.type == "done")
    assert done_event.data["completion"] == "complete"
    assert done_event.data["degraded"] is True
    assert done_event.data["provider"] == "evidence_fallback"
    assert done_event.data["hit_level"] == "rag_llm_fallback"
