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


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        pytest.param(RetryableNotifyError("Telegram 网络异常：ReadTimeout"), True, id="sent-then-timed-out"),
        pytest.param(RetryableNotifyError("Telegram transient failure status=502", not_delivered=False), True, id="telegram-5xx"),
        pytest.param(RetryableNotifyError("Telegram transient failure status=429", retry_after=3, not_delivered=True), False, id="rate-limited"),
        pytest.param(RetryableNotifyError("Telegram 网络异常：ConnectError", not_delivered=True), False, id="never-connected"),
        # 下面这些出在发消息之前（生成内容、拉元数据），重试不会重复发
        pytest.param(HttpTimeoutError("tmdb timeout"), False, id="pre-send-timeout"),
        pytest.param(HttpRequestError("connect failed"), False, id="pre-send-network"),
        pytest.param(OSError("disk"), False, id="local-io"),
        pytest.param(PermanentNotifyError("bad token"), False, id="permanent"),
    ],
)
def test_notifier_retry_policy_flags_telegram_failures_that_may_have_been_delivered(exc: BaseException, expected: bool) -> None:
    from notifier.errors import is_delivery_unknown

    assert is_delivery_unknown(exc) is expected
