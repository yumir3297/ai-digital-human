from app.services.qa.stream_terminal_policy import resolve_terminal_policy


def policy_for(
    finish_reason: str | None,
    *,
    faq_documents_present: bool = False,
    cache_allowed: bool = True,
):
    return resolve_terminal_policy(
        finish_reason=finish_reason,
        faq_documents_present=faq_documents_present,
        cache_allowed=cache_allowed,
        llm_hit_level="rag",
        fallback_hit_level="rag_llm_fallback",
        llm_provider="primary",
    )


def test_truncated_generation_is_incomplete_without_provider_fallback_or_cache():
    for finish_reason in ("length", "max_tokens", " LENGTH "):
        result = policy_for(finish_reason)

        assert result.incomplete is True
        assert result.completion == "incomplete"
        assert result.degraded is False
        assert result.hit_level == "rag"
        assert result.provider == "primary"
        assert result.should_cache is False


def test_truncated_faq_generation_keeps_llm_metadata_and_disables_cache():
    result = policy_for("length", faq_documents_present=True)

    assert result.incomplete is True
    assert result.completion == "incomplete"
    assert result.degraded is False
    assert result.hit_level == "rag"
    assert result.provider == "primary"
    assert result.should_cache is False


def test_explicit_stop_remains_complete_and_cacheable():
    for finish_reason in ("stop", " STOP "):
        result = policy_for(finish_reason)

        assert result.incomplete is False
        assert result.completion == "complete"
        assert result.degraded is False
        assert result.hit_level == "rag"
        assert result.provider == "primary"
        assert result.should_cache is True


def test_missing_or_empty_finish_reason_is_conservatively_incomplete():
    for finish_reason in (None, "", "   "):
        result = policy_for(finish_reason)

        assert result.incomplete is True
        assert result.completion == "incomplete"
        assert result.degraded is False
        assert result.hit_level == "rag"
        assert result.provider == "primary"
        assert result.should_cache is False


def test_unknown_finish_reasons_are_conservatively_incomplete():
    for finish_reason in ("content_filter", "tool_calls", "vendor_specific_end"):
        result = policy_for(finish_reason)

        assert result.incomplete is True
        assert result.completion == "incomplete"
        assert result.degraded is False
        assert result.hit_level == "rag"
        assert result.provider == "primary"
        assert result.should_cache is False


def test_fallback_generation_uses_fallback_metadata_and_disables_cache():
    result = policy_for(
        "fallback_provider_error",
        faq_documents_present=True,
        cache_allowed=True,
    )

    assert result.degraded is True
    assert result.incomplete is False
    assert result.completion == "complete"
    assert result.hit_level == "rag_llm_fallback"
    assert result.provider == "evidence_fallback"
    assert result.should_cache is False


def test_interrupted_non_faq_generation_is_incomplete_but_faq_is_complete():
    interrupted = policy_for("interrupted_network", faq_documents_present=False)
    faq = policy_for("interrupted_network", faq_documents_present=True)

    assert interrupted.degraded is True
    assert interrupted.incomplete is True
    assert interrupted.completion == "incomplete"
    assert interrupted.should_cache is False

    assert faq.degraded is True
    assert faq.incomplete is False
    assert faq.completion == "complete"
    assert faq.should_cache is False
