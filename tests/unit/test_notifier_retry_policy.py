from __future__ import annotations

import json

import pytest

from notifier.errors import (
    PermanentNotifyError,
    RetryableNotifyError,
    RetryDecision,
    categorize_exc,
    should_retry,
)
from ports.http_client import HttpRequestError, HttpStatusError, HttpTimeoutError


@pytest.mark.parametrize(
    ("exc", "expected_category", "expected_decision"),
    [
        (RetryableNotifyError("retry me"), "transient_upstream", RetryDecision.RETRY),
        (HttpTimeoutError("timeout"), "transient_upstream", RetryDecision.RETRY),
        (HttpRequestError("connect failed"), "local_io", RetryDecision.RETRY),
        (HttpStatusError(429, "rate limited"), "rate_limit", RetryDecision.RETRY),
        (HttpStatusError(503, "upstream down"), "transient_upstream", RetryDecision.RETRY),
        (json.JSONDecodeError("bad json", "{}", 0), "payload_parse", RetryDecision.DO_NOT_RETRY),
        (PermanentNotifyError("bad token"), "permanent_integration", RetryDecision.DO_NOT_RETRY),
        (RuntimeError("mystery"), "unknown", RetryDecision.DO_NOT_RETRY),
    ],
)
def test_notifier_retry_policy_classifies_errors_and_derives_decision(exc, expected_category: str, expected_decision: RetryDecision) -> None:
    assert categorize_exc(exc) == expected_category
    assert should_retry(exc) is (expected_decision is RetryDecision.RETRY)


def test_notifier_retry_policy_does_not_retry_http_4xx_except_rate_limit() -> None:
    exc = HttpStatusError(400, "bad request")

    assert categorize_exc(exc) == "permanent_integration"
    assert should_retry(exc) is False
