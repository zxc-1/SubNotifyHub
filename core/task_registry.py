from __future__ import annotations

import asyncio
import inspect
from typing import Any, Awaitable, Optional, Set

from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger, get_kind, get_trace_id

biz = get_biz_logger(__name__)


class TaskRegistry:
    """A lightweight background task registry.

    Motivation:
    - Collect background tasks created ad-hoc across the app (e.g. aggregator flush tasks)
    - Provide a single shutdown hook to cancel/await them to avoid dangling tasks on exit.

    This is intentionally simpler than asyncio.TaskGroup:
    - tasks can be created any time (not limited to a single 'async with' scope)
    - shutdown() cancels and awaits all known tasks
    """

    def __init__(self) -> None:
        self._tasks: Set[asyncio.Task] = set()
        self._lock = asyncio.Lock()
        self._closed = False

    async def create_task(self, coro: Awaitable, *, name: Optional[str] = None) -> asyncio.Task:
        async with self._lock:
            if self._closed:
                if inspect.iscoroutine(coro):
                    coro.close()
                raise ConfigurationError("TaskRegistry is closed")
            try:
                task = asyncio.create_task(coro, name=name)
            except Exception:
                if inspect.iscoroutine(coro):
                    coro.close()
                raise
            self._tasks.add(task)

        def _done_cb(t: asyncio.Task) -> None:
            try:
                # Avoid 'Task exception was never retrieved' noise.
                exc = t.exception()
                if exc is not None and not isinstance(exc, asyncio.CancelledError):
                    # IMPORTANT: background task failures are often the *real* reason
                    # notifications appear to be "sent" but never delivered (e.g. episode
                    # aggregation flush). Log at WARNING+ with task name so it is visible
                    # even when DETAIL logs are filtered out.
                    try:
                        tname = t.get_name() if hasattr(t, "get_name") else ""
                    except Exception:
                        tname = ""
                    biz.warn(
                        "⚠️ 后台任务失败（将影响异步流程/可能导致通知未送达）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        任务=(tname or "(unnamed)"),
                        错误=f"{type(exc).__name__}: {exc}",
                        exc_info=(type(exc), exc, exc.__traceback__),
                    )
            except asyncio.CancelledError:
                pass
            except Exception as e:
                biz.warn_once(
                    "后台任务完成回调异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                    exc_info=(type(e), e, e.__traceback__),
                )
            finally:
                # Best-effort removal (non-async; lockless but ok because set.discard is atomic enough under GIL).
                try:
                    self._tasks.discard(t)
                except (RuntimeError, KeyError) as e:
                    biz.warn_once(
                        f"⚠️ 非关键异常已忽略：后台任务移除失败（已忽略）："
                        f"任务名={t.get_name() if hasattr(t, 'get_name') else 'unknown'}，原因={type(e).__name__}。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    )

        task.add_done_callback(_done_cb)
        return task

    async def shutdown(self, *, timeout: float = 20.0) -> None:
        """Cancel and await all tasks."""
        async with self._lock:
            self._closed = True
            tasks = list(self._tasks)

        if not tasks:
            return

        for t in tasks:
            try:
                t.cancel()
            except Exception as e:
                biz.warn_once(
                    "任务取消失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                    exc_info=(type(e), e, e.__traceback__),
                )

        try:
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=timeout)
        except asyncio.TimeoutError:
            biz.warn(
                f"TaskRegistry 关闭超时：仍有 {len(tasks)} 个任务未完成。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                task_count=len(tasks),
            )
        except Exception as e:
            biz.warn_once(
                "TaskRegistry 关闭异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                exc_info=(type(e), e, e.__traceback__),
            )

        async with self._lock:
            self._tasks.clear()


def create_task_logged(coro: Awaitable, *, name: Optional[str] = None, log: Any | None = None) -> asyncio.Task:
    """Create a background task with exception logging.

    Use this for fire-and-forget tasks when you don't have easy access to a
    TaskRegistry instance.
    """

    # Capture current context at creation time (ContextVars are copied into the new task).
    user_flow = (get_kind() or "").lower() == "user"
    trace_id = get_trace_id()
    coro_started = False

    async def _runner():
        nonlocal coro_started
        coro_started = True
        if user_flow:
            title = str(name or "后台任务")
            with biz.entry(
                domain="后台任务",
                action=title,
                group_title=f"任务 {title}",
                task=name or "",
                trace_id=trace_id or None,
            ):
                return await coro
        return await coro

    try:
        task = asyncio.create_task(_runner(), name=name)
    except Exception:
        if inspect.iscoroutine(coro):
            coro.close()
        raise
    _log: Any = log or biz

    def _done_cb(t: asyncio.Task) -> None:
        try:
            exc = t.exception()
            if exc is not None and not isinstance(exc, asyncio.CancelledError):
                task_name = t.get_name() if hasattr(t, "get_name") else "unknown"
                _log.warn_once(
                    f"后台任务失败：任务={task_name}，原因={type(exc).__name__}。建议：请查看 traceback 定位失败点；"
                    f"如持续发生请检查相关配置与外部依赖（网络/权限/服务状态）。",
                    exc_info=(type(exc), exc, exc.__traceback__),
                    task=task_name,
                )
        except asyncio.CancelledError:
            pass
        except Exception as e:
            _log.warn_once("后台任务完成回调异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        finally:
            if t.cancelled() and not coro_started and inspect.iscoroutine(coro):
                coro.close()

    task.add_done_callback(_done_cb)
    return task
