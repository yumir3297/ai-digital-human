from app.core.config import Settings
from main import configuration_failures


def test_readiness_rejects_unsupported_asr_and_vision_without_calling_stub() -> None:
    failures = configuration_failures(
        Settings(
            asr_provider="volcengine",
            asr_api_key="present-but-unsupported",
            vision_provider="deepseek",
            vision_api_key="present-but-unsupported",
            vision_base_url="https://api.deepseek.com",
            vision_model="deepseek-flash",
        )
    )

    assert "asr_provider_unknown:volcengine" in failures
    assert "vision_provider_unknown:deepseek" in failures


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

    assert "llm_provider_unknown:" in failures
    assert "asr_provider_unknown:" in failures
    assert "tts_provider_unknown:" in failures
    assert "vision_provider_unknown:" in failures
