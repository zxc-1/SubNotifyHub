from __future__ import annotations

import json
from enum import StrEnum
from typing import Any, Literal, TypeVar

from core.logging import get_biz_logger
from ports.http_client import HttpRequestError, HttpStatusError, HttpTimeoutError

biz = get_biz_logger(__name__)


ErrorCategory = Literal["transient_upstream", "rate_limit", "local_io", "payload_parse", "permanent_integration", "unknown"]


class RetryDecision(StrEnum):
    RETRY = "retry"
    DO_NOT_RETRY = "do_not_retry"


class RetryableNotifyError(RuntimeError):
    """A transient delivery error.

    Integrations can attach a `retry_after` (seconds) hint when the upstream
    explicitly tells us when to retry (e.g. Telegram 429 parameters.retry_after).

    The worker will honor this hint by taking the max(retry_after, backoff).

    `not_delivered=True` means the request certainly did not reach Telegram (429,
    or a failure before the connection was made), so a resend cannot duplicate
    the message. Timeouts after sending and 5xx leave it False: the message may
    already be in the chat. The worker and the aggregator only resend when it is
    True; otherwise they write a dead letter for an operator to check first
    (see :func:`is_delivery_unknown`).
    """

    def __init__(self, message: str, *, retry_after: float | None = None, not_delivered: bool = False) -> None:
        super().__init__(message)
        self.not_delivered = bool(not_delivered)
        self.retry_after: float | None = None
        if retry_after is not None:
            try:
                ra = float(retry_after)
                if ra < 0:
                    ra = 0.0
                self.retry_after = ra
            except (ValueError, TypeError):
                biz.detail(
                    "ℹ️ [重试延迟参数转换]失败：无法将 retry_after 参数转换为浮点数。"
                    "可能原因：传入了非数字字符串、None 值、或其他无效类型。"
                    "影响：将忽略服务器建议的重试时间，使用默认退避策略",
                    raw=repr(retry_after),
                )


class PermanentNotifyError(RuntimeError):
    """A non-retryable integration error."""


def categorize_exc(exc: BaseException) -> ErrorCategory:
    """Classify exceptions into coarse categories for consistent logging."""
    if isinstance(exc, RetryableNotifyError):
        return "transient_upstream"
    if isinstance(exc, HttpTimeoutError):
        return "transient_upstream"
    if isinstance(exc, HttpRequestError):
        return "local_io"
    # httpx: treat certain status errors as transient
    if isinstance(exc, HttpStatusError):
        try:
            status = int(getattr(exc, "status_code", 0) or 0)
            if status == 429:
                return "rate_limit"
            if 500 <= status <= 599:
                return "transient_upstream"
            if 400 <= status <= 499:
                return "permanent_integration"
        except (ValueError, AttributeError):
            biz.detail(
                "ℹ️ [HTTP 状态码解析]失败：无法从异常对象中提取 HTTP 状态码。"
                "可能原因：异常对象缺少 status_code 属性、或类型转换失败。"
                "影响：无法判断是否为可重试的网络错误，将归类为 unknown",
                exc_type=type(exc).__name__,
            )
    if isinstance(exc, PermanentNotifyError):
        return "permanent_integration"
    if isinstance(exc, (json.JSONDecodeError, ValueError)):
        return "payload_parse"
    if isinstance(exc, OSError):
        return "local_io"
    return "unknown"


def retry_decision_for_category(category: str) -> RetryDecision:
    if category in {"transient_upstream", "rate_limit", "local_io"}:
        return RetryDecision.RETRY
    return RetryDecision.DO_NOT_RETRY


def should_retry(exc: BaseException) -> bool:
    return retry_decision_for_category(categorize_exc(exc)) is RetryDecision.RETRY


def is_delivery_unknown(exc: BaseException) -> bool:
    """发送失败但消息可能已经到了 Telegram（发出后超时、5xx）：自动重发可能在群里出现两条。

    只认发送层明确抛出的 RetryableNotifyError；生成内容、拉元数据时的超时还没开始发，照常重试。
    """
    return isinstance(exc, RetryableNotifyError) and not exc.not_delivered


# 一条通知分几次发（图片+说明算一次，每段文字算一次），前面已经发出去、后面一段失败时挂在异常上：
# 死信只留没确认送达的部分（见 worker_deadletter），补发不会把前面那几段再发一遍。
_UNSENT_REMAINDER_ATTR = "unsent_remainder"
_E = TypeVar("_E", bound=BaseException)


def mark_unsent_remainder(exc: _E, *, text: str) -> _E:
    """记下这条通知还没确认送达的文字（送达不明的那一段也算没确认）；形状同 NotificationContent。"""
    setattr(exc, _UNSENT_REMAINDER_ATTR, {"text": str(text or ""), "prefer_text_only": True})
    return exc


def unsent_remainder(exc: BaseException | None) -> dict[str, Any] | None:
    """没确认送达的部分（text=剩余文字、prefer_text_only=True，可能带原通知的标题）；不是部分送达返回 None。"""
    value = getattr(exc, _UNSENT_REMAINDER_ATTR, None)
    return value if isinstance(value, dict) else None


def cancelled_mid_send_error(cancelled: BaseException) -> RetryableNotifyError | None:
    """发送途中被取消、前面的部分已经发出去了：给死信用的送达不明错误，带着同样的剩余部分；不是部分送达返回 None。

    CancelledError 的消息是空的、也不是 Exception：死信里 error 一栏会是空白。取消本身照样由调用方原样往外抛。
    """
    remainder = unsent_remainder(cancelled)
    if remainder is None:
        return None
    note = RetryableNotifyError("发送途中被取消（服务退出或强制停止）：这条通知前面的部分已经发出去了，正在发的那一段说不准到没到", not_delivered=False)
    setattr(note, _UNSENT_REMAINDER_ATTR, dict(remainder))
    return note


def clear_unsent_remainder(exc: BaseException) -> None:
    """去掉记下的剩余部分：异常要原样往外抛（比如取消），但这里的剩余部分不能代表整条通知时用。"""
    if hasattr(exc, _UNSENT_REMAINDER_ATTR):
        delattr(exc, _UNSENT_REMAINDER_ATTR)


def carry_unsent_remainder(src: BaseException, dst: BaseException) -> None:
    """往外抛的换成了另一个异常（比如 gather 新建的 CancelledError）：把 src 记下的剩余部分原样挂到 dst 上；src 没有就不动 dst。"""
    remainder = unsent_remainder(src)
    if remainder is not None:
        setattr(dst, _UNSENT_REMAINDER_ATTR, dict(remainder))
