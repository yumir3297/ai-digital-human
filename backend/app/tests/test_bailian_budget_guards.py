import asyncio

import pytest

from app.core.config import Settings
from app.services.asr.bailian import BailianASRService
from app.services.provider_budget import ProviderBudget, ProviderBudgetExceeded, provider_budget_scope
from app.services.tts.bailian import BailianTTSService
from app.services.tts.streaming import StreamingTTSSession


def test_bailian_adapters_reject_enabled_budget_before_network(monkeypatch):
    def unexpected_network(*args, **kwargs):
        pytest.fail("unsupported provider attempted network access")

    monkeypatch.setattr("app.services.tts.bailian.httpx.AsyncClient", unexpected_network)
    monkeypatch.setattr("app.services.tts.streaming.websockets.connect", unexpected_network)
    budget = ProviderBudget(enabled=True)

    async def run():
        with provider_budget_scope(budget):
            for compatible in (False, True):
                service = BailianTTSService("test", use_compatible_api=compatible)
                with pytest.raises(ProviderBudgetExceeded):
                    await service.synthesize("测试")
            with pytest.raises(ProviderBudgetExceeded):
                await StreamingTTSSession("test").connect()
            with pytest.raises(ProviderBudgetExceeded):
                await BailianASRService(Settings()).transcribe("https://example.invalid/audio")

        # A session opened outside the scope must not send new text inside it.
        session = StreamingTTSSession("test")
        session._connected = session._task_started = True
        with provider_budget_scope(budget), pytest.raises(ProviderBudgetExceeded):
            await session.send_text("测试")
        with pytest.raises(ProviderBudgetExceeded):
            await BailianASRService(Settings(provider_budget_enabled=True)).transcribe("https://example.invalid/audio")

    asyncio.run(run())
