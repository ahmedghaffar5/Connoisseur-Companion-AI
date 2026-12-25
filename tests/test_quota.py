from concurrent.futures import ThreadPoolExecutor

import pytest

from core.quota import DEFAULT_MODEL_QUOTAS, ModelQuota, QuotaExceeded, QuotaManager

MODEL = "test-model"


@pytest.mark.parametrize(
    "model",
    ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"],
)
def test_live_verified_models_use_dashboard_limits_with_safety_buffers(model):
    quota = DEFAULT_MODEL_QUOTAS[model]

    assert (quota.requests_per_minute, quota.tokens_per_minute, quota.requests_per_day) == (
        15,
        250_000,
        500,
    )
    assert (quota.safe_rpm, quota.safe_tpm, quota.safe_rpd) == (12, 225_000, 450)


def test_quota_applies_safety_buffers_and_session_limit():
    manager = QuotaManager(
        {MODEL: ModelQuota(requests_per_minute=10, tokens_per_minute=1000, requests_per_day=100)},
        session_rpm=2,
    )
    first = manager.reserve(MODEL, 100, "session")
    manager.reserve(MODEL, 100, "session")

    with pytest.raises(QuotaExceeded, match="conversation"):
        manager.reserve(MODEL, 100, "session")

    manager.record_usage(MODEL, first, 40)


def test_quota_stops_requests_before_model_rpm_limit():
    manager = QuotaManager(
        {MODEL: ModelQuota(requests_per_minute=2, tokens_per_minute=1000, requests_per_day=100)}
    )
    manager.reserve(MODEL, 10, "first")

    with pytest.raises(QuotaExceeded, match="too quickly"):
        manager.reserve(MODEL, 10, "second")


def test_quota_accounts_for_provider_usage_when_enforcing_token_limit():
    manager = QuotaManager(
        {MODEL: ModelQuota(requests_per_minute=10, tokens_per_minute=100, requests_per_day=100)}
    )
    reservation = manager.reserve(MODEL, 40, "first")
    manager.record_usage(MODEL, reservation, 70)

    with pytest.raises(QuotaExceeded, match="token safety"):
        manager.reserve(MODEL, 21, "second")


def test_quota_enforces_the_daily_safety_cap():
    manager = QuotaManager(
        {MODEL: ModelQuota(requests_per_minute=10, tokens_per_minute=1000, requests_per_day=2)}
    )
    manager.reserve(MODEL, 10, "first")

    with pytest.raises(QuotaExceeded, match="daily safety"):
        manager.reserve(MODEL, 10, "second")


def test_quota_counts_requests_across_threads():
    manager = QuotaManager(
        {MODEL: ModelQuota(requests_per_minute=100, tokens_per_minute=100_000, requests_per_day=100)}
    )

    def reserve(index):
        return manager.reserve(MODEL, 10, f"session-{index}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        reservations = list(pool.map(reserve, range(8)))

    assert len(set(reservations)) == 8
