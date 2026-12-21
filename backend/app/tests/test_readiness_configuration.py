import asyncio

import pytest

from app.core.config import Settings
from app.services.asr.bailian import BailianASRService
from app.services.asr.volcengine import VolcengineASRService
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
        asr_public_audio_base_url="https://public.example.com/api/asr/files",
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


def _volcengine_ready_settings(**overrides) -> Settings:
    values = {
        "llm_provider": "stub",
        "asr_provider": "volcengine",
        "asr_api_key": "",
        "tts_provider": "stub",
        "vision_provider": "stub",
        "volcengine_asr_api_key": "",
        "volcengine_asr_app_id": "",
        "volcengine_asr_access_key": "",
        "volcengine_tts_api_key": "",
        "volcengine_tts_app_id": "",
        "volcengine_tts_access_key": "",
    }
    values.update(overrides)
    return Settings(**values)


def _bailian_ready_settings(**overrides) -> Settings:
    values = {
        "llm_provider": "stub",
        "asr_provider": "bailian",
        "asr_api_key": "test-bailian-key",
        "asr_model": "fun-asr",
        "asr_base_url": "https://dashscope.example.com/api/v1/services/audio/asr/transcription",
        "asr_task_url": "https://dashscope.example.com/api/v1/tasks",
        "asr_public_audio_base_url": "https://public.example.com/api/asr/files",
        "tts_provider": "stub",
        "vision_provider": "stub",
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.parametrize(
    ("overrides", "ready"),
    [
        ({"volcengine_asr_api_key": "dedicated-key"}, True),
        ({"volcengine_asr_api_key": " dedicated-key "}, True),
        (
            {
                "volcengine_asr_app_id": "legacy-app-id",
                "volcengine_asr_access_key": "legacy-access-key",
            },
            True,
        ),
        (
            {
                "volcengine_asr_app_id": " legacy-app-id ",
                "volcengine_asr_access_key": " legacy-access-key ",
            },
            True,
        ),
        ({"volcengine_tts_api_key": "shared-volcengine-tts-key"}, True),
        ({"volcengine_tts_api_key": " shared-volcengine-tts-key "}, True),
        (
            {
                "volcengine_tts_app_id": "tts-app-id",
                "volcengine_tts_access_key": "tts-access-key",
            },
            True,
        ),
        (
            {
                "volcengine_asr_app_id": "asr-app-id",
                "volcengine_tts_access_key": "shared-access-key",
            },
            True,
        ),
        ({"asr_api_key": "unrelated-generic-key"}, False),
        ({"tts_api_key": "unrelated-bailian-tts-key"}, False),
        ({"volcengine_asr_api_key": "   ", "volcengine_tts_api_key": "\t"}, False),
        (
            {
                "volcengine_asr_app_id": "   ",
                "volcengine_asr_access_key": "  ",
                "asr_api_key": "unrelated-generic-key",
            },
            False,
        ),
        (
            {
                "volcengine_asr_api_key": "dedicated-key",
                "volcengine_asr_resource_id": "   ",
            },
            False,
        ),
        (
            {
                "volcengine_asr_api_key": "dedicated-key",
                "volcengine_asr_ws_url": "   ",
            },
            False,
        ),
    ],
)
def test_volcengine_readiness_matches_adapter_credentials(overrides, ready) -> None:
    settings = _volcengine_ready_settings(**overrides)
    failures = configuration_failures(settings)
    adapter = VolcengineASRService(settings)

    assert settings.volcengine_asr_ready is ready
    assert adapter._is_configured() is ready
    if ready:
        assert failures == []
    else:
        assert "volcengine_asr_api_key_missing" in failures
        assert "asr_api_key_missing" not in failures


def test_volcengine_adapter_keeps_explicit_override_precedence_and_strips() -> None:
    settings = _volcengine_ready_settings(volcengine_asr_api_key="settings-key")

    with_key = VolcengineASRService(settings, api_key=" override-key ")
    assert with_key._is_configured() is True
    assert with_key._build_headers()["X-Api-Key"] == "override-key"

    whitespace_override = VolcengineASRService(settings, api_key="   ")
    assert whitespace_override._is_configured() is True
    assert whitespace_override._build_headers()["X-Api-Key"] == "settings-key"

    unconfigured = VolcengineASRService(
        _volcengine_ready_settings(), api_key="   ", app_id="  ", access_key=" "
    )
    assert unconfigured._is_configured() is False


@pytest.mark.parametrize(
    ("overrides", "ready"),
    [
        ({}, True),
        ({"asr_api_key": "   "}, False),
        ({"asr_model": "   "}, False),
        ({"asr_base_url": "   "}, False),
        ({"asr_task_url": "   "}, False),
    ],
)
def test_bailian_readiness_matches_adapter_configuration(overrides, ready) -> None:
    settings = _bailian_ready_settings(**overrides)
    failures = configuration_failures(settings)
    adapter = BailianASRService(settings)

    assert settings.bailian_asr_ready is ready
    assert adapter._is_configured() is ready
    if ready:
        assert failures == []
    elif "asr_api_key" in overrides:
        assert "asr_api_key_missing" in failures
    else:
        assert "bailian_asr_configuration_incomplete" in failures


@pytest.mark.parametrize("public_audio_base_url", ["", "   "])
def test_bailian_adapter_keeps_four_field_readiness_but_app_requires_public_audio_base(
    public_audio_base_url: str,
) -> None:
    settings = _bailian_ready_settings(
        asr_public_audio_base_url=public_audio_base_url
    )
    adapter = BailianASRService(settings)

    assert settings.bailian_asr_ready is True
    assert adapter._is_configured() is True
    assert settings.bailian_asr_app_ready is False
    assert configuration_failures(settings) == [
        "bailian_asr_public_audio_base_url_missing"
    ]


def _ready_response(monkeypatch, settings: Settings):
    import main
    from httpx import ASGITransport, AsyncClient

    from app.services.qa import runtime

    monkeypatch.setattr(main, "get_settings", lambda: settings)
    # These cases exercise provider configuration with healthy unrelated dependencies.
    monkeypatch.setattr(runtime, "faq_reload_failed", lambda: False)
    monkeypatch.setattr(runtime, "faq_semantic_index_failed", lambda: False)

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
        async with AsyncClient(
            transport=ASGITransport(app=main.create_app()), base_url="http://test"
        ) as client:
            return await client.get("/ready")

    return asyncio.run(scenario())


@pytest.mark.parametrize(
    "overrides",
    [
        {"volcengine_asr_api_key": "dedicated-key"},
        {
            "volcengine_asr_app_id": "legacy-app-id",
            "volcengine_asr_access_key": "legacy-access-key",
        },
        {"volcengine_tts_api_key": "shared-volcengine-tts-key"},
        {
            "tts_provider": "volcengine",
            "volcengine_tts_api_key": "shared-volcengine-tts-key",
        },
    ],
)
def test_ready_endpoint_accepts_volcengine_credentials_without_generic_asr_key(
    monkeypatch, overrides
) -> None:
    settings = _volcengine_ready_settings(**overrides)
    assert settings.asr_api_key == ""

    response = _ready_response(monkeypatch, settings)

    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["failures"] == []


def test_ready_endpoint_rejects_volcengine_with_only_generic_asr_key(monkeypatch) -> None:
    settings = _volcengine_ready_settings(asr_api_key="unrelated-generic-key")

    response = _ready_response(monkeypatch, settings)

    assert response.status_code == 503
    assert "volcengine_asr_api_key_missing" in response.json()["failures"]


def test_ready_endpoint_requires_complete_bailian_configuration(monkeypatch) -> None:
    ready = _ready_response(monkeypatch, _bailian_ready_settings())
    assert ready.status_code == 200
    assert ready.json()["failures"] == []

    for field in ("asr_api_key", "asr_model", "asr_base_url", "asr_task_url"):
        incomplete = _ready_response(monkeypatch, _bailian_ready_settings(**{field: "   "}))
        assert incomplete.status_code == 503
        assert incomplete.json()["failures"]


def test_ready_endpoint_accepts_synthetic_bailian_configuration_with_fake_dependencies(
    monkeypatch,
) -> None:
    settings = _bailian_ready_settings()

    response = _ready_response(monkeypatch, settings)

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "failures": []}


@pytest.mark.parametrize("public_audio_base_url", ["", "   "])
def test_ready_endpoint_rejects_bailian_without_public_audio_base_url(
    monkeypatch, public_audio_base_url: str
) -> None:
    settings = _bailian_ready_settings(
        asr_public_audio_base_url=public_audio_base_url
    )

    response = _ready_response(monkeypatch, settings)

    assert response.status_code == 503
    assert response.json()["failures"] == [
        "bailian_asr_public_audio_base_url_missing"
    ]


def test_ready_endpoint_explicit_stub_unaffected_without_public_audio_base(monkeypatch) -> None:
    settings = Settings(
        llm_provider="stub",
        asr_provider="stub",
        tts_provider="stub",
        vision_provider="stub",
        asr_public_audio_base_url="",
    )

    assert configuration_failures(settings) == []
    response = _ready_response(monkeypatch, settings)
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "failures": []}
