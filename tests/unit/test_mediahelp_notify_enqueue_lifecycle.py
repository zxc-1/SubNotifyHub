from __future__ import annotations

from typing import Any

import pytest

from domain.models import NotificationContent
from notifier.mediahelp.models import MediaHelpNotifyPayload
from ports.worker import EnqueueResult, EnqueueStatus


def test_emit_mediahelp_event_exposes_missing_enqueue_binding_as_result(monkeypatch) -> None:
    from notifier import mediahelp_notify

    warnings: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    content = NotificationContent(text="demo")

    class FakeBiz:
        def warn(self, *args: Any, **kwargs: Any) -> None:
            warnings.append((args, kwargs))

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", None)
    monkeypatch.setattr(mediahelp_notify, "biz", FakeBiz())
    monkeypatch.setattr(mediahelp_notify, "build_mediahelp_notification", lambda _payload: content)

    result = mediahelp_notify.emit_mediahelp_event(MediaHelpNotifyPayload(event="mediahelp_debug"))

    assert result.content is content
    assert result.accepted is False
    assert result.reason == "mediahelp_enqueue_unavailable"
    assert warnings
    assert warnings[0][1]["原因"] == "mediahelp_enqueue_unavailable"


def test_emit_mediahelp_event_exposes_sync_enqueue_exception_as_result(monkeypatch) -> None:
    from notifier import mediahelp_notify

    warnings: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    content = NotificationContent(text="demo")

    class FakeBiz:
        def warn(self, *args: Any, **kwargs: Any) -> None:
            warnings.append((args, kwargs))

    def enqueue_raises(_content: NotificationContent) -> None:
        raise RuntimeError("queue closed")

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", enqueue_raises)
    monkeypatch.setattr(mediahelp_notify, "biz", FakeBiz())
    monkeypatch.setattr(mediahelp_notify, "build_mediahelp_notification", lambda _payload: content)

    result = mediahelp_notify.emit_mediahelp_event(MediaHelpNotifyPayload(event="mediahelp_debug"))

    assert result.content is content
    assert result.accepted is False
    assert result.reason == "RuntimeError"
    assert warnings
    assert warnings[0][1]["原因"] == "RuntimeError"


@pytest.mark.asyncio
async def test_emit_mediahelp_event_logs_async_enqueue_failure_result(monkeypatch) -> None:
    from notifier import mediahelp_notify

    warnings: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    scheduled: list[Any] = []
    content = NotificationContent(text="demo")

    class FakeBiz:
        def warn(self, *args: Any, **kwargs: Any) -> None:
            warnings.append((args, kwargs))

    async def enqueue_queue_full(_content: NotificationContent) -> EnqueueResult:
        return EnqueueResult.fail(status=EnqueueStatus.QUEUE_FULL, reason="queue_full_no_wait")

    def create_task_inline(coro: Any, *args: Any, **kwargs: Any) -> None:
        scheduled.append((coro, args, kwargs))

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", enqueue_queue_full)
    monkeypatch.setattr(mediahelp_notify, "biz", FakeBiz())
    monkeypatch.setattr(mediahelp_notify, "build_mediahelp_notification", lambda _payload: content)
    monkeypatch.setattr(mediahelp_notify, "create_task_logged", create_task_inline)

    result = mediahelp_notify.emit_mediahelp_event(MediaHelpNotifyPayload(event="mediahelp_debug"))

    assert result.accepted is True
    assert result.reason == "mediahelp_enqueue_scheduled"
    assert scheduled

    await scheduled[0][0]

    assert warnings
    assert warnings[0][1]["状态"] == EnqueueStatus.QUEUE_FULL.value
    assert warnings[0][1]["原因"] == "queue_full_no_wait"


def test_emit_mediahelp_event_returns_skipped_result_when_formatter_skips_send(monkeypatch) -> None:
    from notifier import mediahelp_notify

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", None)
    monkeypatch.setattr(mediahelp_notify, "build_mediahelp_notification", lambda _payload: None)

    result = mediahelp_notify.emit_mediahelp_event(MediaHelpNotifyPayload(event="mediahelp_sub_execute_ok"))

    assert result.content is None
    assert result.accepted is False
    assert result.skipped is True
    assert result.reason == "mediahelp_send_skipped"


def test_emit_mediahelp_event_preserves_failed_enqueue_result_without_running_loop(monkeypatch) -> None:
    from notifier import mediahelp_notify

    content = NotificationContent(text="demo")

    async def enqueue_stopped(_content: NotificationContent) -> EnqueueResult:
        return EnqueueResult.fail(status=EnqueueStatus.STOPPED, reason="stopped", retry_after=3.5)

    monkeypatch.setattr(mediahelp_notify, "_enqueue_func", enqueue_stopped)
    monkeypatch.setattr(mediahelp_notify, "build_mediahelp_notification", lambda _payload: content)

    result = mediahelp_notify.emit_mediahelp_event(MediaHelpNotifyPayload(event="mediahelp_debug"))

    assert result.accepted is False
    assert result.enqueue_result is not None
    assert result.enqueue_result.status == EnqueueStatus.STOPPED
    assert result.enqueue_result.retry_after == 3.5
