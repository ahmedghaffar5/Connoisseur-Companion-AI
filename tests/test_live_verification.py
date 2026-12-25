import argparse
from types import SimpleNamespace

import pytest
from google.genai.errors import APIError

from verify_live import (
    PRIMARY_MODEL,
    CheckStats,
    RequestBudget,
    RequestBudgetExceeded,
    _request,
    _run_suite,
    _selection,
    _status_for_error,
)


def test_manual_verifier_enforces_hard_api_request_cap():
    budget = RequestBudget(limit=20)

    for _ in range(20):
        budget.claim()

    with pytest.raises(RequestBudgetExceeded):
        budget.claim()

    assert budget.used == 20


@pytest.mark.asyncio
async def test_verifier_uses_one_non_stored_request_and_reports_usage():
    class FakeInteractions:
        def __init__(self):
            self.request = None

        def create(self, **request):
            self.request = request
            return SimpleNamespace(
                usage=SimpleNamespace(total_input_tokens=12, total_output_tokens=4)
            )

    interactions = FakeInteractions()
    client = SimpleNamespace(interactions=interactions)
    budget = RequestBudget()
    stats = CheckStats(PRIMARY_MODEL, "test")

    await _request(
        client,
        budget,
        stats,
        PRIMARY_MODEL,
        [{"type": "user_input", "content": []}],
    )

    assert budget.used == stats.requests == 1
    assert interactions.request["store"] is False
    assert interactions.request["automatic_continuation"] is False
    assert interactions.request["generation_config"]["max_output_tokens"] == 512
    assert stats.usage_responses == 1
    assert (stats.input_tokens, stats.output_tokens) == (12, 4)


@pytest.mark.asyncio
async def test_transient_500_503_retries_use_bounded_exponential_backoff(monkeypatch):
    class FakeInteractions:
        def __init__(self):
            self.responses = [
                APIError(500, {"message": "redacted"}),
                APIError(503, {"message": "redacted"}),
                SimpleNamespace(usage=SimpleNamespace(total_input_tokens=5, total_output_tokens=2)),
            ]

        def create(self, **_request):
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr("verify_live.asyncio.sleep", fake_sleep)
    budget = RequestBudget()
    stats = CheckStats(PRIMARY_MODEL, "retry-test")
    client = SimpleNamespace(interactions=FakeInteractions())

    await _request(client, budget, stats, PRIMARY_MODEL, [])

    assert budget.used == stats.requests == 3
    assert delays == [0.5, 1.0]
    assert stats.input_tokens == 5


@pytest.mark.asyncio
async def test_retry_attempts_stop_at_remaining_global_budget(monkeypatch):
    class FakeInteractions:
        def __init__(self):
            self.calls = 0

        def create(self, **_request):
            self.calls += 1
            raise APIError(503, {"message": "redacted"})

    async def no_wait(_delay):
        return None

    monkeypatch.setattr("verify_live.asyncio.sleep", no_wait)
    interactions = FakeInteractions()
    budget = RequestBudget(limit=2)

    with pytest.raises(APIError):
        await _request(
            SimpleNamespace(interactions=interactions),
            budget,
            CheckStats(PRIMARY_MODEL, "budget-test"),
            PRIMARY_MODEL,
            [],
        )

    assert interactions.calls == budget.used == 2


def test_provider_failure_report_includes_http_status_and_redacts_message():
    error = APIError(500, {"message": "sensitive provider detail"})

    status, detail = _status_for_error(error, optional=False)

    assert status == "FAILED"
    assert "http_status=500" in detail
    assert "error_category=" in detail
    assert "sensitive provider detail" not in detail


@pytest.mark.parametrize(
    ("http_status", "expected"),
    [(400, "FAILED"), (403, "FAILED"), (404, "UNSUPPORTED"), (405, "FAILED")],
)
def test_optional_model_status_does_not_assume_http_error_means_unsupported(http_status, expected):
    status, _ = _status_for_error(
        APIError(http_status, {"message": "redacted"}),
        optional=True,
    )

    assert status == expected


def test_selective_verification_accepts_only_known_models_and_stages():
    assert _selection(f"{PRIMARY_MODEL}:restaurant_mcp_function_call") == (
        PRIMARY_MODEL,
        "restaurant_mcp_function_call",
    )

    with pytest.raises(argparse.ArgumentTypeError):
        _selection("unknown-model:general_generation")


@pytest.mark.asyncio
async def test_one_failed_check_does_not_block_later_selected_model(monkeypatch):
    class FakeGenAIClient:
        def close(self):
            return None

    calls = []

    async def fake_general_check(_client, _budget, model, optional=False):
        calls.append((model, optional))
        result = "FAILED" if model == PRIMARY_MODEL else "PASSED"
        return result, CheckStats(model, "general_generation", optional)

    monkeypatch.setattr("verify_live.genai.Client", lambda **_kwargs: FakeGenAIClient())
    monkeypatch.setattr("verify_live._general_check", fake_general_check)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-not-secret")

    result = await _run_suite([
        (PRIMARY_MODEL, "general_generation"),
        ("gemma-4-26b-a4b-it", "general_generation"),
    ])

    assert calls == [(PRIMARY_MODEL, False), ("gemma-4-26b-a4b-it", True)]
    assert result == 1
