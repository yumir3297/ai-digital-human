import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import admin, chat
from app.core.config import Settings


def test_budget_mode_blocks_admin_audio_before_any_service_or_database():
    async def run():
        settings = Settings(provider_budget_enabled=True)
        with pytest.raises(HTTPException) as preview:
            await admin.preview_avatar_voice(SimpleNamespace(voice_type="unused"), settings=settings)
        assert preview.value.status_code == 503
        with pytest.raises(HTTPException) as regenerate:
            await admin.regenerate_welcome_audio(session=None, settings=settings)
        assert regenerate.value.status_code == 503
    asyncio.run(run())


def test_budget_mode_does_not_generate_uncached_welcome(monkeypatch):
    async def run():
        class Session:
            async def execute(self, _query):
                return SimpleNamespace(scalar_one_or_none=lambda: SimpleNamespace(model_path="test.glb", voice_type="test"))

        async def forbidden(**_kwargs):
            raise AssertionError("unexpected provider generation")

        monkeypatch.setattr(chat, "get_cached", lambda *_args: None)
        monkeypatch.setattr(chat, "generate_and_cache", forbidden)
        settings = SimpleNamespace(tts_ready=True, provider_budget_enabled=True)
        response = await chat.get_welcome_audio(session=Session(), settings=settings)
        assert response["provider"] == "budget_generation_disabled"
    asyncio.run(run())
