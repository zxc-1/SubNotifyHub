from __future__ import annotations

import asyncio
import uuid

from core.logging import get_biz_logger, get_trace_id
from domain.models import NotificationContent
from notifier.errors import categorize_exc, should_retry
from notifier.metrics import metrics
from notifier.notifiers.base import Notifier
from notifier.worker_deadletter import write_deadletter_async
from notifier.worker_retry import compute_backoff_seconds, get_retry_after_seconds
from notifier.worker_types import TaskEnvelope
from settings import runtime

biz = get_biz_logger(__name__)
AGGREGATION_DEADLETTER_KIND = "aggregate_notification"
AGGREGATION_PAYLOAD_SCHEMA = "notification_content.v1"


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
                    settings = runtime.get_settings()
                    if should_retry(exc) and self.envelope.attempts <= max(0, int(getattr(settings, "NOTIFIER_MAX_RETRY", 3))):
                        cap = float(getattr(settings, "NOTIFIER_RETRY_BACKOFF_MAX_SEC", 60) or 0) or None
                        retry_after = get_retry_after_seconds(exc)
                        if cap is not None and retry_after is not None:
                            retry_after = min(retry_after, cap)
                        delay = compute_backoff_seconds(
                            attempts=self.envelope.attempts,
                            base_backoff=float(getattr(settings, "NOTIFIER_RETRY_BACKOFF_BASE", 2)),
                            cap=cap,
                            jitter_ratio=float(getattr(settings, "NOTIFIER_RETRY_JITTER_RATIO", 0.1)),
                            retry_after=retry_after,
                        )
                        metrics.inc("notify_retry_scheduled")
                        biz.warn("聚合通知发送失败，已安排重试。", attempts=self.envelope.attempts, backoff_sec=delay, error_type=type(exc).__name__)
                        await asyncio.sleep(delay)
                        continue
                    reason = "aggregate_max_retries_exceeded" if should_retry(exc) else "aggregate_non_retryable"
                    await self.preserve(reason=reason, exc=exc)
                    return
                self.resolved = True
        except asyncio.CancelledError:
            await self.preserve(reason="aggregate_cancelled")
            raise

    async def preserve(self, *, reason: str, exc: BaseException | None = None) -> None:
        if self.resolved:
            return
        task = self._deadletter_task
        if task is None or (task.done() and (task.cancelled() or task.exception() is not None)):
            if exc is not None:
                self.envelope.payload["failure"] = {"error_type": type(exc).__name__, "error_category": categorize_exc(exc)}
            task = asyncio.create_task(
                write_deadletter_async(reason=reason, env=self.envelope, strict=True, preserve_payload=True),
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
        biz.warn("聚合通知未送达，完整内容已保存为死信，可显式重放。", reason=reason, attempts=self.envelope.attempts)
        if interrupted:
            raise asyncio.CancelledError
