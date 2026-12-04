from __future__ import annotations

import asyncio
import uuid

from core.logging import get_biz_logger, get_trace_id
from core.secret_mask import redact_secrets_in_text
from domain.models import NotificationContent
from notifier.errors import cancelled_mid_send_error, categorize_exc, should_retry, unsent_remainder
from notifier.metrics import metrics
from notifier.notifiers.base import Notifier
from notifier.worker_deadletter import write_deadletter_async
from notifier.worker_retry import compute_backoff_seconds, get_retry_after_seconds
from notifier.worker_types import TaskEnvelope
from settings import runtime

biz = get_biz_logger(__name__)
AGGREGATION_DEADLETTER_KIND = "aggregate_notification"
AGGREGATION_PAYLOAD_SCHEMA = "notification_content.v1"

# 给的是预览命令：同一个文件补发两次就会发两次，先看清要补哪几条再加 --apply。
_REPLAY_HINT = "python -m tools.replay_deadletter --aggregated --file <死信文件> 预览，确认后加 --apply（--since <ts> --limit 1 只补一条）"
_FAILED_MESSAGE = f"❌ 合并通知未送达：完整内容已保存为死信，不会再自动重试。建议：检查通知渠道配置与网络后补发：{_REPLAY_HINT}。"
_EXIT_MESSAGE = (
    "❌ 合并通知可能没送达（服务退出时还在等窗口或正在发送）：完整内容已保存为死信。"
    f"建议：attempts=0 表示还没发，可以直接补发；否则先到 TG 群里核对再补发：{_REPLAY_HINT}。"
)
_DEADLETTER_MESSAGES = {
    "aggregate_delivery_unknown": (
        "❌ 合并通知可能没送达（发送超时或 Telegram 返回 5xx，消息也可能已经发出去了）：为避免重复，没有自动重发，完整内容已保存为死信。"
        f"建议：先到 TG 群里核对，确实没收到再补发：{_REPLAY_HINT}。"
    ),
    "aggregate_cancelled": _EXIT_MESSAGE,
    "aggregate_shutdown": _EXIT_MESSAGE,
}
# 前面的分段已经发出去了：死信只留没确认送达的部分（整条成品在 original_payload），replay_deadletter 不补这种
_PARTLY_SENT_MESSAGE = (
    "❌ 合并通知只发出去了一部分（前面的分段已经发出去了，后面的没确认送达）：为避免重复，没有自动重发，"
    "已保存为死信（只留没发出去的部分）。建议：先到 TG 群里核对，到配置页「通知器」→「没发出去的通知」补发剩下的部分。"
)

# 死信不抄异常正文（可能带凭据），只留发送层自己拼的 Telegram 错误：原因来自 Telegram 的错误描述
# （如「Telegram sendMessage failed: Bad Request: chat not found」），配置页靠它看出为什么没发出去。
_TELEGRAM_FAILURE_PREFIX = "Telegram "
_FAILURE_MESSAGE_LIMIT = 300


def _failure_message(exc: BaseException) -> str | None:
    text = " ".join(str(exc or "").split())
    if not text.startswith(_TELEGRAM_FAILURE_PREFIX):
        return None
    return redact_secrets_in_text(text)[:_FAILURE_MESSAGE_LIMIT]


def recovery_content(content: NotificationContent) -> dict:
    # Only final notification fields belong in recovery storage. Provenance may
    # contain inbound credentials, headers or arbitrary plugin payloads.
    public = NotificationContent.model_validate({name: getattr(content, name) for name in NotificationContent.model_fields})
    return public.model_dump(mode="json")


def content_from_deadletter(record: dict) -> NotificationContent:
    payload = record.get("payload")
    if record.get("kind") != AGGREGATION_DEADLETTER_KIND or not isinstance(payload, dict) or payload.get("schema") != AGGREGATION_PAYLOAD_SCHEMA:
        raise ValueError("unsupported aggregate notification deadletter")
    return NotificationContent.model_validate(payload.get("content"))


class AggregationDelivery:
    """Own one send until delivery succeeds or a recoverable record is written."""

    def __init__(self, base: Notifier, content: NotificationContent, *, group_key: str) -> None:
        self.base = base
        self.content = content
        self.resolved = False
        self.envelope = TaskEnvelope(
            payload={"schema": AGGREGATION_PAYLOAD_SCHEMA, "delivery_id": uuid.uuid4().hex, "content": recovery_content(content)},
            trace_id=get_trace_id() or "",
            kind=AGGREGATION_DEADLETTER_KIND,
            dedup_key=content.media_key or group_key,
            media_sig=content.media_key or group_key,
            event=content.event or "",
        )
        self._deadletter_task: asyncio.Task | None = None

    async def send(self) -> None:
        try:
            while not self.resolved:
                self.envelope.attempts += 1
                try:
                    await self.base.send(self.content)
                except Exception as exc:
                    reason = self._deadletter_reason(exc)
                    if reason is not None:
                        await self.preserve(reason=reason, exc=exc)
                        return
                    delay = self._retry_delay(exc)
                    metrics.inc("notify_retry_scheduled")
                    biz.warn("聚合通知发送失败，已安排重试。", attempts=self.envelope.attempts, backoff_sec=delay, error_type=type(exc).__name__)
                    await asyncio.sleep(delay)
                    continue
                self.resolved = True
        except asyncio.CancelledError as cancelled:
            # 前面的分段已经发出去了：只记剩下的部分；正在发的那段说不准到没到，按送达不明记
            note = cancelled_mid_send_error(cancelled)
            if note is not None:
                await self.preserve(reason="aggregate_delivery_unknown", exc=note)
            else:
                await self.preserve(reason="aggregate_cancelled")
            raise

    def _deadletter_reason(self, exc: Exception) -> str | None:
        """要写死信时返回原因，还能重试返回 None。

        只有确定没送达（429、建连失败）才重发；5xx、读超时、渠道超时可能已经发出去了，
        重发会在群里出现两条，所以直接记死信，交给人核对后补发。前面的分段已经发出去时同理。
        """
        if not should_retry(exc):
            return "aggregate_non_retryable"
        if not getattr(exc, "not_delivered", False) or unsent_remainder(exc) is not None:
            return "aggregate_delivery_unknown"
        if self.envelope.attempts > max(0, int(getattr(runtime.get_settings(), "NOTIFIER_MAX_RETRY", 3))):
            return "aggregate_max_retries_exceeded"
        return None

    def _retry_delay(self, exc: Exception) -> float:
        """和 worker 用同一组重试配置；每次现读，配置页改了立即生效。"""
        settings = runtime.get_settings()
        cap = float(getattr(settings, "NOTIFIER_RETRY_BACKOFF_MAX_SEC", 60) or 0) or None
        retry_after = get_retry_after_seconds(exc)
        if cap is not None and retry_after is not None:
            retry_after = min(retry_after, cap)
        return compute_backoff_seconds(
            attempts=self.envelope.attempts,
            base_backoff=float(getattr(settings, "NOTIFIER_RETRY_BACKOFF_BASE", 2)),
            cap=cap,
            jitter_ratio=float(getattr(settings, "NOTIFIER_RETRY_JITTER_RATIO", 0.1)),
            retry_after=retry_after,
        )

    async def preserve(self, *, reason: str, exc: BaseException | None = None) -> None:
        if self.resolved:
            return
        task = self._deadletter_task
        if task is None or (task.done() and (task.cancelled() or task.exception() is not None)):
            if exc is not None:
                failure = {"error_type": type(exc).__name__, "error_category": categorize_exc(exc)}
                if (reason_text := _failure_message(exc)) is not None:
                    failure["message"] = reason_text
                self.envelope.payload["failure"] = failure
            task = asyncio.create_task(
                write_deadletter_async(reason=reason, env=self.envelope, strict=True, preserve_payload=True, unsent_payload=self._unsent_payload(exc)),
                name="aggregate_deadletter",
            )
            self._deadletter_task = task
        interrupted = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                # A second shutdown cancellation must not interrupt an append
                # already running in a thread or cause a duplicate record.
                interrupted = True
        task.result()
        self.resolved = True
        # fail 不按 reason 节流：每组死信都要让人看见；warn 带 reason 时 30 秒内同一原因只出一条。
        message = _PARTLY_SENT_MESSAGE if unsent_remainder(exc) is not None else _DEADLETTER_MESSAGES.get(reason, _FAILED_MESSAGE)
        failure = self.envelope.payload.get("failure") or {}
        biz.fail(message, key=self.envelope.dedup_key, reason=reason, attempts=self.envelope.attempts, 错误=failure.get("message") or failure.get("error_type"))
        if interrupted:
            raise asyncio.CancelledError

    def _unsent_payload(self, exc: BaseException | None) -> dict | None:
        """前面的分段已经发出去了：死信只留没确认送达的部分。

        格式不变（补发和配置页照常读 content），content 换成剩下的那段文字；整条成品由写死信时挪到 original_payload。
        """
        remainder = unsent_remainder(exc)
        if remainder is None:
            return None
        return {**self.envelope.payload, "content": recovery_content(NotificationContent.model_validate(remainder))}
