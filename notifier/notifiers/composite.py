from __future__ import annotations

import asyncio
import time
from typing import Iterable, List, Optional, Tuple

from core.logging import get_biz_logger
from core.metrics import metrics
from core.task_registry import create_task_logged
from domain.models import NotificationContent

from .base import Notifier

biz = get_biz_logger(__name__)


class CompositeNotifier(Notifier):
    """Send a notification to multiple downstream notifiers.

    - If *parallel* is True, all channels are sent concurrently.
    - Success criteria is controlled by *require_all*:
        - True: all channels must succeed (raise if any failed)
        - False: at least one channel must succeed (only log failures)
    """

    def __init__(
        self,
        notifiers: Iterable[Notifier],
        *,
        parallel: bool = False,
        require_all: bool = True,
        timeout_sec: float = 15.0,
    ) -> None:
        self._notifiers: List[Notifier] = [n for n in notifiers if n is not None]
        self._parallel = bool(parallel)
        self._require_all = bool(require_all)
        self._timeout_sec = float(timeout_sec or 0.0)

    def _channel_name(self, n: Notifier) -> str:
        # Prefer registry key (if attached), fall back to class name.
        t = getattr(n, "_notifier_type", None)
        if t:
            return str(t)
        return n.__class__.__name__.lower()

    async def _send_one(self, n: Notifier, content: NotificationContent) -> Tuple[str, float]:
        name = self._channel_name(n)
        t0 = time.perf_counter()
        try:
            if self._timeout_sec > 0:
                await asyncio.wait_for(n.send(content), timeout=self._timeout_sec)
            else:
                await n.send(content)
            dt = (time.perf_counter() - t0) * 1000.0
            try:
                metrics.observe("notify_channel_send_ms", dt, labels={"channel": name})
                metrics.inc("notify_channel_success", labels={"channel": name})
            except (ValueError, TypeError, RuntimeError) as e:
                biz.detail(f"记录通知渠道成功指标失败 - channel={name}, 原因={type(e).__name__}")
            return name, dt
        except Exception:
            # NOTE: this exception is NOT swallowed; we re-raise so worker retry/deadletter works.
            biz.fail(
                "通知渠道发送失败：CompositeNotifier 子渠道发送过程中发生异常。建议：检查下游渠道配置与网络连通性，并查看 traceback 定位失败原因。",
                channel=name,
                timeout_sec=(self._timeout_sec if self._timeout_sec > 0 else None),
                exc_info=True,
            )
            dt = (time.perf_counter() - t0) * 1000.0
            try:
                metrics.observe("notify_channel_send_ms", dt, labels={"channel": name})
                metrics.inc("notify_channel_error", labels={"channel": name})
            except (ValueError, TypeError, RuntimeError):
                pass
            raise

    async def send(self, content: NotificationContent) -> None:
        if not self._notifiers:
            return

        if len(self._notifiers) == 1:
            await self._notifiers[0].send(content)
            return

        if self._parallel:
            await self._send_parallel(content)
        else:
            await self._send_sequential(content)

    async def _send_sequential(self, content: NotificationContent) -> None:
        ok = 0
        first_exc: Optional[BaseException] = None
        for n in self._notifiers:
            try:
                await self._send_one(n, content)
                ok += 1
            except Exception as exc:
                name = self._channel_name(n)
                biz.fail(
                    "❌ CompositeNotifier 渠道失败（顺序模式）：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                    渠道=name,
                    超时秒=self._timeout_sec,
                    exc_info=True,
                )
                if first_exc is None:
                    first_exc = exc
                if self._require_all:
                    raise
        if ok == 0 and first_exc is not None:
            raise first_exc

    async def _parallel_tasks(self, content: NotificationContent) -> tuple[list[asyncio.Task], dict[asyncio.Task, str]]:
        tasks: list[asyncio.Task] = []
        task_names: dict[asyncio.Task, str] = {}
        try:
            for notifier in self._notifiers:
                name = self._channel_name(notifier)
                task = create_task_logged(self._send_one(notifier, content), name=f"notify:{name}")
                tasks.append(task)
                task_names[task] = name
        except BaseException:
            await self._cancel_pending_parallel_tasks(set(tasks), task_names)
            raise
        return tasks, task_names

    def _warn_parallel_task_exceptions(self, results: list[object]) -> None:
        for result in results:
            if isinstance(result, Exception):
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：并行任务失败（已忽略）：{type(result).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    错误=str(result),
                )

    def _collect_parallel_results(
        self,
        tasks: list[asyncio.Task],
        task_names: dict[asyncio.Task, str],
        results: list[object],
    ) -> tuple[int, Optional[BaseException], list[tuple[str, str]]]:
        ok = 0
        first_exc: Optional[BaseException] = None
        failures: list[tuple[str, str]] = []
        for task, result in zip(tasks, results, strict=False):
            if isinstance(result, BaseException):
                failures.append((task_names.get(task, ""), type(result).__name__))
                if first_exc is None:
                    first_exc = result
            else:
                ok += 1
        return ok, first_exc, failures

    async def _send_parallel_soft(self, tasks: list[asyncio.Task], task_names: dict[asyncio.Task, str]) -> None:
        results = await asyncio.gather(*tasks, return_exceptions=True)
        self._warn_parallel_task_exceptions(list(results))
        ok, first_exc, failures = self._collect_parallel_results(tasks, task_names, list(results))
        if failures:
            biz.warn(
                "⚠️ CompositeNotifier 部分渠道失败（并行模式，require_all=False）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                失败列表=failures,
                超时秒=self._timeout_sec,
            )
        if ok == 0 and first_exc is not None:
            raise first_exc

    async def _cancel_pending_parallel_tasks(self, pending: set[asyncio.Task], task_names: dict[asyncio.Task, str]) -> None:
        for task in pending:
            try:
                if not task.done() and not task.cancelling():
                    task.cancel()
            except (RuntimeError, ValueError) as e:
                biz.detail(f"取消通知任务失败 - task={task_names.get(task, '')}, 原因={type(e).__name__}")
        if pending:
            cleanup = asyncio.gather(*pending, return_exceptions=True)
            interrupted = False
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    interrupted = True
            cleanup.result()
            if interrupted:
                raise asyncio.CancelledError

    async def _send_parallel_require_all(self, tasks: list[asyncio.Task], task_names: dict[asyncio.Task, str]) -> None:
        pending = set(tasks)
        first_exc: Optional[BaseException] = None
        failures: list[tuple[str, str]] = []
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_EXCEPTION)
            for task in done:
                try:
                    _ = task.result()
                except Exception as exc:
                    first_exc = exc
                    failures.append((task_names.get(task, ""), type(exc).__name__))
            if first_exc is not None:
                await self._cancel_pending_parallel_tasks(pending, task_names)
                break
        if failures:
            biz.fail(
                "❌ CompositeNotifier 渠道失败（并行模式）：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                失败列表=failures,
                超时秒=self._timeout_sec,
            )
        if first_exc is not None:
            raise first_exc

    async def _send_parallel(self, content: NotificationContent) -> None:
        tasks, task_names = await self._parallel_tasks(content)
        try:
            if not self._require_all:
                await self._send_parallel_soft(tasks, task_names)
                return
            await self._send_parallel_require_all(tasks, task_names)
        finally:
            # The caller may be persisting a cancelled delivery for replay.
            # No channel may outlive that delivery and send it a second time.
            await self._cancel_pending_parallel_tasks(set(tasks), task_names)
