from __future__ import annotations

import asyncio
import time
from typing import Iterable, List, Optional, Tuple

from core.logging import get_biz_logger
from core.metrics import metrics
from core.task_registry import create_task_logged

from ..models import NotificationContent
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
            biz.fail("❌ CompositeNotifier 渠道发送失败", exc_info=True)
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
                    "❌ CompositeNotifier 渠道失败（顺序模式）",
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

    async def _send_parallel(self, content: NotificationContent) -> None:
        # Build tasks with names so we can attribute failures.
        tasks: list[asyncio.Task] = []
        task_names: dict[asyncio.Task, str] = {}
        for n in self._notifiers:
            name = self._channel_name(n)
            t = create_task_logged(self._send_one(n, content), name=f"notify:{name}")
            tasks.append(t)
            task_names[t] = name

        if not self._require_all:
            # Soft mode: gather all, require at least one success.
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for _r in results:
                if isinstance(_r, Exception):
                    biz.detail(f"并行任务失败（已忽略）：{type(_r).__name__}", error=str(_r))
            ok = 0
            first_exc: Optional[BaseException] = None
            failures: list[tuple[str, str]] = []
            for t, r in zip(tasks, results, strict=False):
                name = task_names.get(t, "")
                if isinstance(r, BaseException):
                    failures.append((name, type(r).__name__))
                    if first_exc is None:
                        first_exc = r
                else:
                    ok += 1
            if failures:
                biz.warning(
                    "⚠️ CompositeNotifier 部分渠道失败（并行模式，require_all=False）",
                    失败列表=failures,
                    超时秒=self._timeout_sec,
                )
            if ok == 0 and first_exc is not None:
                raise first_exc
            return

        # require_all=True: fail fast, cancel pending tasks when any fails.
        pending = set(tasks)
        first_exc: Optional[BaseException] = None
        failures: list[tuple[str, str]] = []
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_EXCEPTION)
            for t in done:
                try:
                    _ = t.result()
                except Exception as exc:
                    first_exc = exc
                    failures.append((task_names.get(t, ""), type(exc).__name__))
            if first_exc is not None:
                # Cancel the rest
                for t in pending:
                    try:
                        t.cancel()
                    except (RuntimeError, ValueError) as e:
                        biz.detail(f"取消通知任务失败 - task={task_names.get(t, '')}, 原因={type(e).__name__}")
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                break

        if failures:
            biz.fail(
                "❌ CompositeNotifier 渠道失败（并行模式）",
                失败列表=failures,
                超时秒=self._timeout_sec,
            )
        if first_exc is not None:
            raise first_exc
