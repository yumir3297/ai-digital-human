import asyncio

import pytest
from httpx import ASGITransport, AsyncClient


def test_experimental_budget_mode_refuses_start_before_side_effects(monkeypatch, tmp_path):
    import main
    from app.core.config import Settings

    settings = Settings(provider_budget_enabled=True, knowledge_upload_dir=str(tmp_path / "knowledge"),
                        ui_asset_upload_dir=str(tmp_path / "assets"))
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    async def forbidden(*args, **kwargs):
        raise AssertionError("startup must stop before database or workers")
    monkeypatch.setattr(main, "prepare_startup_database", forbidden)

    async def scenario():
        with pytest.raises(RuntimeError, match="durable budget control is not available"):
            async with main.lifespan(main.create_app()):
                pytest.fail("unsafe startup succeeded")
    asyncio.run(scenario())
    assert not (tmp_path / "knowledge").exists()
    assert not (tmp_path / "assets").exists()


@pytest.mark.parametrize("failure", ["embedding_model_unavailable", "faq_semantic_index_unavailable"])
def test_missing_model_or_semantic_index_allows_startup_but_is_not_ready(monkeypatch, tmp_path, failure):
    import main
    from app.api import chat
    from app.core.config import Settings
    from app.services.qa import runtime

    settings = Settings(model_cache_dir=str(tmp_path / "models"),
                        knowledge_upload_dir=str(tmp_path / "knowledge"),
                        ui_asset_upload_dir=str(tmp_path / "assets"),
                        ui_asset_manifest_path=str(tmp_path / "manifest.json"))
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "_run_migrations", lambda: None)

    async def noop(*args, **kwargs):
        return None

    async def worker(*args, **kwargs):
        await asyncio.Event().wait()

    for name in ("bootstrap_quick_topics", "bootstrap_avatar_configs", "bootstrap_sample_data",
                 "bootstrap_experience_demo_feedback", "close_cached_llm_service", "close_cached_vision_service"):
        monkeypatch.setattr(main, name, noop)
    monkeypatch.setattr(main, "run_publication_worker", worker)
    monkeypatch.setattr(main, "run_import_worker", worker)
    async def faq(_session, *, embedder=None, **_kwargs):
        if embedder is not None and failure == "faq_semantic_index_unavailable":
            raise RuntimeError("semantic index failed")
    monkeypatch.setattr(runtime, "get_runtime_faq_matcher", faq)
    monkeypatch.setattr(chat, "get_cached_reranker", lambda *args: None)

    def missing(*args):
        if failure == "embedding_model_unavailable":
            raise RuntimeError("embedding model unavailable")
        return object()
    monkeypatch.setattr(chat, "get_cached_embedder", missing)

    class Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def execute(self, _query):
            class Result:
                def scalar_one(self): return 1
            return Result()
    monkeypatch.setattr(main, "AsyncSessionLocal", Session)

    async def scenario():
        app = main.create_app()
        async with main.lifespan(app):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                assert (await client.get("/health")).status_code == 200
                ready = await client.get("/ready")
                assert ready.status_code == 503
                assert failure in ready.json()["failures"]
                monkeypatch.setattr(runtime, "_faq_reload_failed", True)
                assert "faq_reload_failed" in (await client.get("/ready")).json()["failures"]
                monkeypatch.setattr(runtime, "_faq_reload_failed", False)
                assert "faq_reload_failed" not in (await client.get("/ready")).json()["failures"]
                if failure == "faq_semantic_index_unavailable":
                    runtime.set_faq_semantic_index_failed(False)
                    assert failure not in (await client.get("/ready")).json()["failures"]
    asyncio.run(scenario())


def test_competition_readiness_rejects_stub_language_model(monkeypatch):
    import main
    from app.core.config import Settings
    monkeypatch.setattr(main, "get_settings", lambda: Settings(competition_mode=True, llm_provider="stub"))
    class Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def execute(self, _query):
            class Result:
                def scalar_one(self): return 1
            return Result()
    monkeypatch.setattr(main, "AsyncSessionLocal", Session)

    async def scenario():
        async with AsyncClient(transport=ASGITransport(app=main.create_app()), base_url="http://test") as client:
            response = await client.get("/ready")
            assert response.status_code == 503
            assert "llm_stub_not_competition_ready" in response.json()["failures"]
    asyncio.run(scenario())


def test_readiness_checks_voice_credentials_for_selected_provider(monkeypatch):
    import main
    from app.core.config import Settings
    settings = Settings(llm_provider="stub", asr_provider="local_sensevoice",
                        tts_provider="volcengine", tts_api_key="",
                        volcengine_tts_api_key="test-credential")
    monkeypatch.setattr(main, "get_settings", lambda: settings)

    class Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def execute(self, _query):
            class Result:
                def scalar_one(self): return 1
            return Result()
    monkeypatch.setattr(main, "AsyncSessionLocal", Session)

    async def scenario():
        async with AsyncClient(transport=ASGITransport(app=main.create_app()), base_url="http://test") as client:
            failures = (await client.get("/ready")).json()["failures"]
            assert "volcengine_api_key_missing" not in failures
            assert "local_sensevoice_api_key_missing" not in failures
            settings.volcengine_tts_api_key = ""
            failures = (await client.get("/ready")).json()["failures"]
            assert "volcengine_api_key_missing" in failures
    asyncio.run(scenario())


def test_readiness_checks_volcengine_asr_auth_and_resource(monkeypatch):
    import main
    from app.core.config import Settings

    settings = Settings(
        llm_provider="stub",
        asr_provider="volcengine",
        tts_provider="stub",
        volcengine_asr_api_key="",
        volcengine_tts_api_key="test-credential",
        volcengine_asr_resource_id="volc.seedasr.sauc.duration",
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)

    class Session:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def execute(self, _query):
            class Result:
                def scalar_one(self): return 1
            return Result()

    monkeypatch.setattr(main, "AsyncSessionLocal", Session)

    async def scenario():
        async with AsyncClient(transport=ASGITransport(app=main.create_app()), base_url="http://test") as client:
            failures = (await client.get("/ready")).json()["failures"]
            assert "volcengine_asr_api_key_missing" not in failures

            settings.volcengine_tts_api_key = ""
            failures = (await client.get("/ready")).json()["failures"]
            assert "volcengine_asr_api_key_missing" in failures

            settings.volcengine_asr_api_key = "test-asr-key"
            settings.volcengine_asr_resource_id = ""
            failures = (await client.get("/ready")).json()["failures"]
            assert "volcengine_asr_api_key_missing" in failures

    asyncio.run(scenario())
