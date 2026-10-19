from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from typing import Any, Callable, Optional

from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from domain.models import NotificationContent
from notifier.mediahelp import MediaHelpNotifyPayload, build_mediahelp_notification
from ports.worker import EnqueueResult

biz = get_biz_logger(__name__)

_EnqueueFunc = Callable[[NotificationContent], Any]
_enqueue_func: Optional[_EnqueueFunc] = None


@dataclass(frozen=True)
class MediaHelpEmitResult:
    """Result of formatting and handing a MediaHelp event to the notifier queue."""

    content: NotificationContent | None
    accepted: bool
    reason: str = ""
    enqueue_status: str | None = None
    skipped: bool = False
    enqueue_result: EnqueueResult | None = None
    enqueue_task: asyncio.Task[Any] | None = None


def set_enqueue_func(func: _EnqueueFunc) -> None:
    global _enqueue_func
    _enqueue_func = func


def clear_enqueue_func(expected: _EnqueueFunc | None = None) -> bool:
    global _enqueue_func
    if expected is not None and _enqueue_func != expected:
        return False
    _enqueue_func = None
    return True


def _enqueue_status_value(result: Any) -> str | None:
    status = getattr(result, "status", None)
    if status is None:
        return None
    return str(getattr(status, "value", status) or "") or None


def _enqueue_reason(result: Any) -> str:
    return str(getattr(result, "reason", "") or _enqueue_status_value(result) or "enqueue_failed")


def _is_failed_enqueue_result(result: Any) -> bool:
    return getattr(result, "ok", None) is False


def _warn_failed_enqueue_result(result: Any) -> None:
    biz.warn(
        "通知入队失败：worker 返回失败状态。建议：请检查通知 worker 状态、队列容量和死信日志后重试。",
        状态=_enqueue_status_value(result),
        原因=_enqueue_reason(result),
    )


def _result_from_enqueue_value(content: NotificationContent, result: Any) -> MediaHelpEmitResult:
    if _is_failed_enqueue_result(result):
        return MediaHelpEmitResult(
            content=content,
            accepted=False,
            reason=_enqueue_reason(result),
            enqueue_status=_enqueue_status_value(result),
            enqueue_result=result if isinstance(result, EnqueueResult) else None,
        )
    return MediaHelpEmitResult(
        content=content,
        accepted=True,
        reason="mediahelp_enqueue_accepted",
        enqueue_status=_enqueue_status_value(result),
        enqueue_result=result if isinstance(result, EnqueueResult) else None,
    )


async def _await_and_log_enqueue_result(awaitable: Any) -> Any:
    result = await awaitable
    if _is_failed_enqueue_result(result):
        _warn_failed_enqueue_result(result)
    return result


def emit_mediahelp_event(payload: MediaHelpNotifyPayload) -> MediaHelpEmitResult:
    """Format and enqueue a MediaHelp notification (if enqueue is configured)."""
    try:
        content = build_mediahelp_notification(payload)
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        biz.warn(
            "构建 MediaHelp 通知失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            payload_type=type(payload).__name__,
            原因=type(e).__name__,
        )
        return MediaHelpEmitResult(content=None, accepted=False, reason=type(e).__name__)

    if content is None:
        return MediaHelpEmitResult(content=None, accepted=False, reason="mediahelp_send_skipped", skipped=True)

    if _enqueue_func is None:
        biz.warn(
            "MediaHelp 通知入队不可用：未配置 enqueue 函数，事件已跳过。建议：请检查通知 worker 是否已启动或最近热更新是否失败。",
            原因="mediahelp_enqueue_unavailable",
            event=getattr(payload, "event", None),
        )
        return MediaHelpEmitResult(content=content, accepted=False, reason="mediahelp_enqueue_unavailable")

    try:
        ret = _enqueue_func(content)
        # The notifier worker's enqueue() is async in newer versions.
        # emit_mediahelp_event is intentionally sync (used by forward bridge),
        # so if enqueue returns a coroutine we schedule it on the running loop.
        if inspect.isawaitable(ret):
            wrapped = _await_and_log_enqueue_result(ret)
            try:
                asyncio.get_running_loop()
                task = create_task_logged(wrapped, name="mediahelp_enqueue")
                return MediaHelpEmitResult(content=content, accepted=True, reason="mediahelp_enqueue_scheduled", enqueue_task=task)
            except RuntimeError:
                # No running loop (shouldn't happen under FastAPI), best-effort run.
                result = asyncio.run(wrapped)
                return _result_from_enqueue_value(content, result)
        if _is_failed_enqueue_result(ret):
            _warn_failed_enqueue_result(ret)
        return _result_from_enqueue_value(content, ret)
    except (RuntimeError, ValueError, OSError) as e:
        biz.warn("通知入队失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=type(e).__name__)
        return MediaHelpEmitResult(content=content, accepted=False, reason=type(e).__name__)


__all__ = [
    "MediaHelpNotifyPayload",
    "MediaHelpEmitResult",
    "build_mediahelp_notification",
    "set_enqueue_func",
    "clear_enqueue_func",
    "emit_mediahelp_event",
]
