import asyncio
import hashlib
from datetime import datetime, timezone

import pytest

from app.schemas.chat import ChatRequest
from app.services.qa.guide_evaluation_runner import EvaluationCase, classify_terminal, compare_reported_sources, run_fixed_cases
from app.services.qa.stream_events import StreamEvent
from app.services.qa.guide_evaluation_snapshot import EvidenceReference, EvidenceSnapshot


def test_runner_records_multiturn_events_and_redacts_exception_details():
    class Pipeline:
        async def stream_chat(self, request):
            yield StreamEvent(type="text", data={"text": request.query})
            if request.query == "追问":
                raise RuntimeError("secret should not appear")
            yield StreamEvent(type="done", data={"provider": "stub", "degraded": True})

    async def run():
        cases = [EvaluationCase(case_id="case", turns=[
            ChatRequest(query="介绍", session_id="session", text_only=True),
            ChatRequest(query="追问", session_id="session", text_only=True, context={"last_subject": "景点"}),
        ])]
        result = await run_fixed_cases(Pipeline(), cases, run_id="run", model_label="stub")
        assert len(result["case_sha256"]) == 64
        assert len(result["results"]) == 2
        assert result["results"][0]["events"][-1]["data"]["degraded"] is True
        assert result["results"][0]["terminal_class"] == "degraded"
        assert result["results"][1]["request"]["context"]["last_subject"] == "景点"
        assert result["results"][1]["failure_type"] == "RuntimeError"
        assert result["results"][1]["terminal_class"] == "error"
        assert "secret should not appear" not in str(result)
        again = await run_fixed_cases(Pipeline(), cases, run_id="other", model_label="stub")
        assert result["case_sha256"] == again["case_sha256"]
        with pytest.raises(ValueError):
            await run_fixed_cases(Pipeline(), cases * 2, run_id="run", model_label="stub")
    asyncio.run(run())


def test_reported_source_comparison_does_not_prove_provider_input():
    snapshot = EvidenceSnapshot(reference=EvidenceReference(entry_id=1, revision_id="r", chunk_id="c"),
        title="示例", source="来源", content="合成资料正文", captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        content_sha256=hashlib.sha256("合成资料正文".encode()).hexdigest())
    base = {"entry_id": 1, "revision_id": "r", "chunk_id": "c", "source": "来源", "snippet": "资料"}
    events = [{"type": "sources", "data": {"docs": [base, {**base, "snippet": "伪造"},
        {**base, "source": "错误"}, {**base, "chunk_id": "other"},
        {**base, "snippet": ""}, {**base, "entry_id": None}]}}]
    result = compare_reported_sources(events, [snapshot])
    assert [item["status"] for item in result["comparisons"]] == [
        "reported_snippet_matches", "snippet_mismatch", "source_mismatch", "reference_not_in_snapshot",
        "snippet_unavailable", "missing_reference"]
    assert result["provider_input_verified"] is False
    assert compare_reported_sources([], [snapshot])["comparisons"] == []


@pytest.mark.parametrize(("events", "failure", "expected"), [
    ([{"type": "done", "data": {"provider": "local", "degraded": False, "completion": "complete"}}], None, "local_or_stub"),
    ([{"type": "done", "data": {"provider": "stub", "degraded": False, "completion": "complete"}}], None, "local_or_stub"),
    ([{"type": "done", "data": {"provider": "example", "degraded": False, "completion": "complete"}}], None, "reported_model_complete"),
    ([{"type": "done", "data": {"provider": "example", "degraded": False, "completion": "incomplete"}}], None, "incomplete_or_unknown"),
    ([{"type": "done", "data": {"provider": "example", "completion": "complete"}}], None, "incomplete_or_unknown"),
    ([{"type": "done", "data": {"provider": "example", "degraded": True}}], None, "degraded"),
    ([], None, "invalid_terminal"),
    ([{"type": "done", "data": {}}, {"type": "done", "data": {}}], None, "invalid_terminal"),
    ([{"type": "error", "data": {}}, {"type": "done", "data": {}}], None, "error"),
    ([{"type": "done", "data": {}}], "RuntimeError", "error"),
])
def test_terminal_classification_fails_closed(events, failure, expected):
    assert classify_terminal(events, failure) == expected


def test_manifest_links_exact_snapshot_without_claiming_pipeline_usage():
    class Pipeline:
        calls = 0
        async def stream_chat(self, request):
            self.calls += 1
            yield StreamEvent(type="done", data={"provider": "stub", "degraded": False, "completion": "complete"})

    async def run():
        snapshot = EvidenceSnapshot(reference=EvidenceReference(entry_id=1, revision_id="r", chunk_id="c"),
            title="示例", source="合成资料", content="合成正文", captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            content_sha256=hashlib.sha256("合成正文".encode()).hexdigest())
        cases = [EvaluationCase(case_id="case", turns=[ChatRequest(query="介绍", session_id="test")])]
        pipeline = Pipeline()
        first = await run_fixed_cases(pipeline, cases, run_id="one", model_label="stub", snapshots=[snapshot])
        second = await run_fixed_cases(pipeline, cases, run_id="two", model_label="stub", snapshots=[snapshot])
        manifest = first["evidence_manifest"]
        assert manifest["sha256"] == second["evidence_manifest"]["sha256"]
        assert manifest["snapshots"][0]["reference"]["chunk_id"] == "c"
        assert manifest["usage_verified"] is False
        altered = snapshot.model_copy(update={"source": "另一来源"})
        third = await run_fixed_cases(pipeline, cases, run_id="three", model_label="stub", snapshots=[altered])
        assert third["evidence_manifest"]["sha256"] != manifest["sha256"]
        before = pipeline.calls
        for invalid in ([], [snapshot, snapshot], [snapshot.model_copy(update={"content": "篡改"})]):
            with pytest.raises(ValueError):
                await run_fixed_cases(pipeline, cases, run_id="bad", model_label="stub", snapshots=invalid)
        assert pipeline.calls == before
    asyncio.run(run())
