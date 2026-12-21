import asyncio

from app.core.config import Settings
from main import configuration_failures


def test_readiness_accepts_supported_vision_and_rejects_removed_providers() -> None:
    settings = Settings(
        llm_provider="stub",
        asr_provider="volcengine",
        asr_api_key="present-but-unsupported",
        tts_provider="stub",
        vision_provider="deepseek",
        vision_api_key="present-but-unsupported",
        vision_base_url="https://api.deepseek.com",
        vision_model="deepseek-flash",
    )

    failures = configuration_failures(settings)
    assert "volcengine_asr_api_key_missing" in failures
    assert "vision_provider_unknown" not in failures

    stale_vision = settings.model_copy(update={"vision_provider": "qwen"})
    assert "vision_provider_unknown" in configuration_failures(stale_vision)

    stale_asr = settings.model_copy(update={"asr_provider": "qwen"})
    assert "asr_provider_unknown" in configuration_failures(stale_asr)


def test_readiness_accepts_valid_cloud_and_local_provider_choices() -> None:
    valid = Settings(
        llm_provider="stub",
        asr_provider="bailian",
        asr_api_key="test-key",
        tts_provider="stub",
        vision_provider="deepseek",
        vision_api_key="test-key",
        vision_base_url="https://api.deepseek.com",
        vision_model="deepseek-flash",
    )
    assert configuration_failures(valid) == []

    volcengine = Settings(
        llm_provider="stub",
        asr_provider="volcengine",
        asr_api_key="test-key",
        volcengine_asr_api_key="test-key",
        tts_provider="stub",
        vision_provider="stub",
    )
    failures = configuration_failures(volcengine)
    assert "asr_provider_unknown" not in failures
    assert "volcengine_asr_api_key_missing" not in failures

    local = Settings(
        llm_provider="stub",
        asr_provider="local_sensevoice",
        asr_api_key="",
        tts_provider="stub",
        vision_provider="stub",
    )
    assert configuration_failures(local) == []

    stub = Settings(
        llm_provider="stub",
        asr_provider="stub",
        tts_provider="stub",
        vision_provider="stub",
    )
    assert configuration_failures(stub) == []


def test_readiness_normalizes_case_and_whitespace_provider_choices() -> None:
    settings = Settings(
        llm_provider=" STUB ",
        asr_provider=" LOCAL_SENSEVOICE ",
        tts_provider=" STUB ",
        vision_provider=" DEEPSEEK ",
        vision_api_key="test-key",
        vision_base_url="https://api.deepseek.com",
        vision_model="deepseek-flash",
    )

    assert configuration_failures(settings) == []


def test_readiness_uses_volcengine_tts_credentials_not_bailian_key() -> None:
    settings = Settings(
        tts_provider="volcengine",
        tts_api_key="unrelated-bailian-key",
        volcengine_tts_api_key="",
    )

    assert "tts_credential_missing" in configuration_failures(settings)


def test_readiness_accepts_local_asr_without_cloud_key() -> None:
    settings = Settings(
        asr_provider="local_sensevoice",
        asr_api_key="",
        vision_provider="stub",
        tts_provider="stub",
        llm_provider="stub",
    )

    assert configuration_failures(settings) == []


def test_readiness_rejects_empty_provider_values() -> None:
    settings = Settings(
        llm_provider="",
        asr_provider="",
        tts_provider="",
        vision_provider="",
    )

    failures = configuration_failures(settings)

    assert "llm_provider_unknown" in failures
    assert "asr_provider_unknown" in failures
    assert "tts_provider_unknown" in failures
    assert "vision_provider_unknown" in failures


def test_readiness_does_not_echo_arbitrary_configuration_values() -> None:
    sentinel = "unknown-<sentinel>-provider"
    failures = configuration_failures(
        Settings(
            llm_provider="",
            asr_provider=sentinel,
            tts_provider=sentinel,
            vision_provider=sentinel,
        )
    )

    assert "llm_provider_unknown" in failures
    assert "asr_provider_unknown" in failures
    assert "tts_provider_unknown" in failures
    assert "vision_provider_unknown" in failures
    assert all(sentinel not in failure for failure in failures)

    llm_failures = configuration_failures(
        Settings(
            llm_provider=sentinel,
            llm_api_key="",
            asr_provider="stub",
            tts_provider="stub",
            vision_provider="stub",
        )
    )
    assert "llm_api_key_missing" in llm_failures
    assert all(sentinel not in failure for failure in llm_failures)


def test_ready_response_does_not_echo_provider_configuration(monkeypatch) -> None:
    import main
    from httpx import ASGITransport, AsyncClient

    sentinel = "unknown-<sentinel>-provider"
    settings = Settings(
        llm_provider="stub",
        asr_provider=sentinel,
        tts_provider=sentinel,
        vision_provider=sentinel,
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def execute(self, _query):
            class Result:
                def scalar_one(self):
                    return 1

            return Result()

    monkeypatch.setattr(main, "AsyncSessionLocal", Session)

    async def scenario():
        async with AsyncClient(transport=ASGITransport(app=main.create_app()), base_url="http://test") as client:
            health = await client.get("/health")
            ready = await client.get("/ready")
        return health, ready

    health, ready = asyncio.run(scenario())

    assert health.status_code == 200
    assert sentinel not in health.text
    assert ready.status_code == 503
    assert sentinel not in ready.text
    failures = ready.json()["failures"]
    assert "asr_provider_unknown" in failures
    assert "tts_provider_unknown" in failures
    assert "vision_provider_unknown" in failures
