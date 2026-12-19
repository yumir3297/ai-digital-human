import pytest

from app.services.provider_budget import (
    ProviderBudget, ProviderBudgetExceeded, get_active_provider_budget, provider_budget_scope,
)


def test_budget_reserves_before_provider_io_and_stops_at_limits():
    budget = ProviderBudget(
        enabled=True,
        provider_call_limit=2,
        llm_output_limit=100,
        vision_request_limit=1,
        vision_output_limit=50,
        tts_chars_limit=20,
        asr_seconds_limit=3,
    )
    budget.reserve_llm(60)
    budget.record_llm_usage(12)
    budget.reserve_tts(10)
    with pytest.raises(ProviderBudgetExceeded):
        budget.reserve_tts(1)
    snapshot = budget.snapshot()
    assert snapshot.provider_calls == 2
    assert snapshot.llm_output_reserved == 60
    assert snapshot.llm_output_actual == 12
    assert snapshot.tts_chars == 10
    assert snapshot.stopped
    with pytest.raises(ProviderBudgetExceeded, match="stopped"):
        budget.reserve_asr(0.1)


def test_budget_checks_allocation_atomically_and_disabled_is_unlimited():
    budget = ProviderBudget(enabled=True, provider_call_limit=1, llm_output_limit=10,
                            vision_request_limit=1, vision_output_limit=10,
                            tts_chars_limit=10, asr_seconds_limit=1)
    with pytest.raises(ProviderBudgetExceeded):
        budget.reserve_llm(11)
    assert budget.snapshot().provider_calls == 0
    with pytest.raises(ProviderBudgetExceeded, match="stopped"):
        budget.reserve_tts(1)
    budget = ProviderBudget(enabled=False, provider_call_limit=1, llm_output_limit=1,
                            vision_request_limit=1, vision_output_limit=1,
                            tts_chars_limit=1, asr_seconds_limit=1)
    budget.reserve_llm(999)
    budget.reserve_vision(999)
    budget.reserve_tts(999)
    budget.reserve_asr(999)
    assert budget.snapshot().provider_calls == 0


def test_budget_records_vision_and_asr_units():
    budget = ProviderBudget(enabled=True, provider_call_limit=2, llm_output_limit=1,
                            vision_request_limit=1, vision_output_limit=12,
                            tts_chars_limit=1, asr_seconds_limit=2)
    budget.reserve_vision(12)
    budget.record_vision_usage(4)
    budget.reserve_asr(1.5)
    snapshot = budget.snapshot()
    assert snapshot.vision_requests == 1
    assert snapshot.vision_output_actual == 4
    assert snapshot.asr_seconds == 1.5


@pytest.mark.parametrize("method,value", [
    ("record_llm_usage", -1), ("record_llm_usage", True), ("record_vision_usage", 13),
])
def test_usage_cannot_exceed_reserved_units_or_accept_invalid_values(method, value):
    budget = ProviderBudget(enabled=True, provider_call_limit=2, llm_output_limit=10,
                            vision_request_limit=1, vision_output_limit=12)
    if method == "record_llm_usage":
        budget.reserve_llm(10)
    else:
        budget.reserve_vision(12)
    with pytest.raises(ProviderBudgetExceeded):
        getattr(budget, method)(value)
    assert budget.snapshot().stopped


@pytest.mark.parametrize("method,value", [
    ("reserve_llm", -1), ("reserve_llm", 0), ("reserve_vision", True),
    ("reserve_tts", -1), ("reserve_asr", float("nan")),
    ("reserve_asr", float("inf")), ("reserve_asr", 0),
])
def test_invalid_reservation_latches_budget_without_changing_counters(method, value):
    budget = ProviderBudget(enabled=True, provider_call_limit=10, llm_output_limit=100,
                            vision_request_limit=5, vision_output_limit=100,
                            tts_chars_limit=100, asr_seconds_limit=100)
    with pytest.raises(ProviderBudgetExceeded):
        getattr(budget, method)(value)
    snapshot = budget.snapshot()
    assert snapshot.stopped and snapshot.provider_calls == 0
    assert snapshot.llm_output_reserved == snapshot.vision_output_reserved == snapshot.tts_chars == snapshot.asr_seconds == 0
    with pytest.raises(ProviderBudgetExceeded):
        budget.reserve_llm(1)


@pytest.mark.parametrize("replacement", [None, ProviderBudget(enabled=False), ProviderBudget(enabled=True)])
def test_enabled_scope_cannot_be_shadowed_and_is_restored(replacement):
    original = ProviderBudget(enabled=True)
    with provider_budget_scope(original):
        with pytest.raises(ProviderBudgetExceeded):
            with provider_budget_scope(replacement):
                pytest.fail("replaced enabled budget")
        assert get_active_provider_budget() is original
        with provider_budget_scope(original):
            assert get_active_provider_budget() is original
    assert get_active_provider_budget() is None


def test_disabled_scope_can_be_upgraded_and_restored():
    disabled, enabled = ProviderBudget(enabled=False), ProviderBudget(enabled=True)
    with provider_budget_scope(disabled):
        with provider_budget_scope(enabled):
            assert get_active_provider_budget() is enabled
        assert get_active_provider_budget() is disabled
    assert get_active_provider_budget() is None
