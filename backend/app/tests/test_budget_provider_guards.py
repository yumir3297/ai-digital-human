import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.voice import get_asr_service
from app.core.config import Settings
from app.services.itinerary.intent import IntentUnavailable, ItineraryIntentService
from app.services.tool_execution import handlers
from app.services.tool_execution.registry import ToolStepError
from app.services.tts.factory import build_streaming_tts_service, build_tts_service


def test_budget_mode_rejects_uncontrolled_bailian_factories():
    settings = Settings(provider_budget_enabled=True, tts_provider="bailian", asr_provider="bailian")
    with pytest.raises(ValueError, match="百炼"):
        build_tts_service(settings)
    assert build_streaming_tts_service(settings) is None
    with pytest.raises(HTTPException) as exc:
        get_asr_service(settings)
    assert exc.value.status_code == 503


def test_volcengine_factories_propagate_budget_requirement():
    settings = Settings(provider_budget_enabled=True, tts_provider="volcengine",
                        volcengine_tts_api_key="test-key")
    assert build_tts_service(settings)._require_budget_scope is True
    assert build_streaming_tts_service(settings).create_session()._require_budget_scope is True


def test_budget_mode_blocks_itinerary_before_network_or_worker_mark(monkeypatch):
    async def run():
        settings = Settings(provider_budget_enabled=True)
        with pytest.raises(IntentUnavailable):
            await ItineraryIntentService().propose("text", None, None, settings)
        monkeypatch.setattr(handlers, "get_settings", lambda: settings)
        with pytest.raises(ToolStepError) as exc:
            await handlers._generate_itinerary_proposal(None, SimpleNamespace())
        assert exc.value.external_outcome == "not_started"
    asyncio.run(run())
