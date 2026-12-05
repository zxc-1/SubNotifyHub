from __future__ import annotations

import asyncio
import time
from typing import Iterable, List, NoReturn, Sequence, Tuple

from core.logging import get_biz_logger
from core.metrics import metrics
from core.task_registry import create_task_logged
from domain.models import NotificationContent

from ..errors import (
    RetryableNotifyError,
    cancelled_mid_send_error,
    carry_unsent_remainder,
    clear_unsent_remainder,
    is_delivery_unknown,
    unsent_remainder,
)
from .base import DummyNotifier, Notifier

biz = get_biz_logger(__name__)


class CompositeNotifier(Notifier):
    """Send a notification to multiple downstream notifiers.

    - If *parallel* is True, all channels are sent concurrently.
    - Success criteria is controlled by *require_all*:
        - True: all channels must succeed (raise if any failed)
        - False: at least one channel must succeed (only log failures)
    - 已经有渠道发成功、别的渠道失败时按送达不明抛（见 _raise_failure）：worker 不会整条重发，成功的渠道不会再收一条
    - 演练渠道 dummy 只写日志：它「发成功」不算有人收到。只有一个真渠道时，结果和只配这一个渠道一样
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
        self._noop_names = {self._channel_name(n) for n in self._notifiers if isinstance(n, DummyNotifier)}

    def _real(self, names: Sequence[str]) -> list[str]:
        """去掉演练渠道：dummy 只写日志，它「发成功」「没轮到」都不涉及有没有人收到。"""
        return [name for name in names if name not in self._noop_names]

    def _has_other_real_channel(self, n: Notifier) -> bool:
        return any(other is not n and not isinstance(other, DummyNotifier) for other in self._notifiers)

    def _channel_name(self, n: Notifier) -> str:
        # Prefer registry key (if attached), fall back to class name.
        t = getattr(n, "_notifier_type", None)
        if t:
            return str(t)
        return n.__class__.__name__.lower()

    async def _send_with_limit(self, n: Notifier, content: NotificationContent, name: str) -> None:
        """超时（不管是这里的单渠道时限，还是渠道自己抛的）都说不准有没有发出去：按送达不明抛，worker 不会整条重发。

        裸 TimeoutError 是 OSError，原样抛出去会被 worker 当成本地 IO 错误重试，下游可能收到两条。
        """
        try:
            async with asyncio.timeout(self._timeout_sec if self._timeout_sec > 0 else None) as scope:
                await n.send(content)
        except asyncio.CancelledError as cancelled:
            # 取消原样往外抛；还有别的真渠道时，单个渠道「剩下的部分」不代表整条通知，去掉，死信留整条
            if self._has_other_real_channel(n):
                clear_unsent_remainder(cancelled)
            raise
        except TimeoutError as exc:
            if scope.expired():
                message = f"通知渠道 {name} 没在 {self._timeout_sec:g} 秒内发完，已不再等待；消息可能已经发出去了"
            else:
                message = f"通知渠道 {name} 发送超时；消息可能已经发出去了"
            raise RetryableNotifyError(message, not_delivered=False) from exc

    async def _send_one(self, n: Notifier, content: NotificationContent) -> Tuple[str, float]:
        name = self._channel_name(n)
        t0 = time.perf_counter()
        try:
            await self._send_with_limit(n, content, name)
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
        sent: list[str] = []
        failures: list[tuple[str, BaseException]] = []
        for index, n in enumerate(self._notifiers):
            name = self._channel_name(n)
            try:
                await self._send_one(n, content)
            except Exception as exc:
                biz.fail(
                    "❌ CompositeNotifier 渠道失败（顺序模式）：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                    渠道=name,
                    超时秒=self._timeout_sec,
                    exc_info=True,
                )
                failures.append((name, exc))
                if self._require_all:
                    # 失败就停：后面没轮到的渠道肯定没收到
                    self._raise_failure(sent, failures, not_tried=[self._channel_name(rest) for rest in self._notifiers[index + 1 :]])
            else:
                sent.append(name)
        if failures and not self._real(sent):
            self._raise_failure(sent, failures)

    def _raise_failure(self, sent: list[str], failures: list[tuple[str, BaseException]], *, not_tried: Sequence[str] = ()) -> NoReturn:
        """有渠道失败、这条要算失败时决定抛什么。

        - 已经有渠道发成功或只发出去一部分：整条重发会让这些渠道再收一条，按送达不明抛（worker 不重发、写死信，人工核对后补发）。
          抛的是新异常，不带单个渠道「剩下的部分」：多渠道的死信要留整条，只补剩下的那段会让别的渠道缺前面的部分。
        - 一个都没成功：有「可能已经发出去」的失败就抛它，免得按「确定没发」的错误整条重发。
        - 除了演练渠道只有一个真渠道、它失败了：原样抛它的错误，和只配这一个渠道一样。
        """
        real_sent = self._real(sent)
        real_failures = [(name, exc) for name, exc in failures if name not in self._noop_names]
        if len(real_failures) == 1 and not real_sent and not self._real(not_tried):
            # 只有一个真渠道、它失败了：原样抛，和只配这一个渠道一样（带着它「剩下的部分」，死信只留没发出去的）
            raise real_failures[0][1]
        partly_sent = [name for name, exc in failures if unsent_remainder(exc) is not None]
        if real_sent or partly_sent:
            message = self._partial_delivery_message(real_sent, partly_sent, failures, not_tried)
            raise RetryableNotifyError(message, not_delivered=False) from failures[0][1]
        maybe_delivered = [exc for _, exc in failures if is_delivery_unknown(exc)]
        raise (maybe_delivered or [failures[0][1]])[0]

    @staticmethod
    def _partial_delivery_message(sent: list[str], partly_sent: list[str], failures: list[tuple[str, BaseException]], not_tried: Sequence[str]) -> str:
        # 这条消息会写进死信的 error 字段：列清哪些渠道收到了、哪些失败、哪些没轮到
        parts = [f"已发成功：{'、'.join(sent)}"] if sent else []
        if partly_sent:
            parts.append(f"只发出去一部分：{'、'.join(partly_sent)}")
        parts.append("失败：" + "，".join(f"{name}（{type(exc).__name__}: {str(exc)[:120]}）" for name, exc in failures))
        if not_tried:
            parts.append(f"没轮到：{'、'.join(not_tried)}")
        return f"部分通知渠道已收到：{'；'.join(parts)}。整条重发会让收到的渠道再收一条，所以不自动重试"

    async def _send_one_noting_cancel(
        self, n: Notifier, content: NotificationContent, index: int, cancels: dict[int, asyncio.CancelledError]
    ) -> Tuple[str, float]:
        """并行时用：被取消时记下原来的 CancelledError。

        往外抛的是调用方自己的 CancelledError（或 gather 交回来的新异常），渠道挂在原来那个上的「剩下的部分」会丢。
        """
        try:
            return await self._send_one(n, content)
        except asyncio.CancelledError as cancelled:
            cancels[index] = cancelled
            raise

    async def _parallel_tasks(
        self, content: NotificationContent, cancels: dict[int, asyncio.CancelledError]
    ) -> tuple[list[asyncio.Task], dict[asyncio.Task, str]]:
        tasks: list[asyncio.Task] = []
        task_names: dict[asyncio.Task, str] = {}
        try:
            for index, notifier in enumerate(self._notifiers):
                name = self._channel_name(notifier)
                task = create_task_logged(self._send_one_noting_cancel(notifier, content, index, cancels), name=f"notify:{name}")
                tasks.append(task)
                task_names[task] = name
        except BaseException:
            # 只建好了一部分就失败：调用方会当这条没发出去，已经建好的渠道不能留在后台接着发
            if await self._cancel_pending_parallel_tasks(set(tasks), task_names):
                raise asyncio.CancelledError from None
            raise
        return tasks, task_names

    async def _gather_parallel(
        self, tasks: list[asyncio.Task], task_names: dict[asyncio.Task, str], cancels: dict[int, asyncio.CancelledError]
    ) -> list[object]:
        gathered = asyncio.gather(*tasks, return_exceptions=True)
        try:
            # shield：调用方被取消时由下面统一取消渠道并等它们收完尾，再被取消也不打断收尾
            return list(await asyncio.shield(gathered))
        except asyncio.CancelledError as cancelled:
            # 调用方被取消（worker 强制停止、合并通知到点退出）：渠道都收完尾才往外抛，调用方记死信后不会有渠道再发一次
            await self._cancel_pending_parallel_tasks(set(tasks), task_names)
            # 只有一个真渠道时，它记下的「剩下的部分」就是整条通知剩下的（有别的真渠道时 _send_with_limit 已经去掉了）：
            # 挂到往外抛的这个上，worker 据此只记剩下的部分
            for original in cancels.values():
                carry_unsent_remainder(original, cancelled)
            raise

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
        cancels: dict[int, asyncio.CancelledError],
    ) -> tuple[list[str], list[tuple[str, BaseException]]]:
        sent: list[str] = []
        failures: list[tuple[str, BaseException]] = []
        for index, (task, result) in enumerate(zip(tasks, results, strict=False)):
            name = task_names.get(task, "")
            if isinstance(result, asyncio.CancelledError):
                # 子任务被取消只是 gather 的一个结果，不是 worker 被取消：原样抛出去 worker 协程会退出、整个队列停掉。
                # 发到一半被取消说不准有没有发出去，按送达不明算；原来的取消上还带着「剩下的部分」（只有这一个真渠道）就接着带上，和顺序模式一样
                fallback = RetryableNotifyError(f"通知渠道 {name} 发送途中被取消；消息可能已经发出去了", not_delivered=False)
                result = cancelled_mid_send_error(cancels.get(index, result)) or fallback
            if isinstance(result, BaseException):
                failures.append((name, result))
            else:
                sent.append(name)
        return sent, failures

    def _finish_parallel_soft(self, sent: list[str], failures: list[tuple[str, BaseException]]) -> None:
        if failures:
            biz.warn(
                "⚠️ CompositeNotifier 部分渠道失败（并行模式，require_all=False）：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                失败列表=[(name, type(exc).__name__) for name, exc in failures],
                超时秒=self._timeout_sec,
            )
        if failures and not self._real(sent):
            self._raise_failure(sent, failures)

    async def _cancel_pending_parallel_tasks(self, pending: set[asyncio.Task], task_names: dict[asyncio.Task, str]) -> bool:
        """取消还没结束的渠道任务，等它们都收完尾；返回等的时候调用方有没有又被取消。

        收尾套了 shield：调用方再被取消也不打断渠道的收尾，免得收尾到一半的渠道在后台接着发。
        """
        for task in pending:
            try:
                if not task.done() and not task.cancelling():
                    task.cancel()
            except (RuntimeError, ValueError) as e:
                biz.detail(f"取消通知任务失败 - task={task_names.get(task, '')}, 原因={type(e).__name__}")
        if not pending:
            return False
        cleanup = asyncio.gather(*pending, return_exceptions=True)
        interrupted = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                interrupted = True
        cleanup.result()
        return interrupted

    def _finish_parallel_require_all(self, sent: list[str], failures: list[tuple[str, BaseException]]) -> None:
        if failures:
            biz.fail(
                "❌ CompositeNotifier 渠道失败（并行模式）：详情见字段。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                失败列表=[(name, type(exc).__name__) for name, exc in failures],
                超时秒=self._timeout_sec,
            )
            self._raise_failure(sent, failures)

    async def _send_parallel(self, content: NotificationContent) -> None:
        cancels: dict[int, asyncio.CancelledError] = {}
        tasks, task_names = await self._parallel_tasks(content, cancels)
        # 一个渠道失败也不取消其它渠道：取消发到一半的请求就说不准它有没有发出去；每个渠道都有自己的时限
        results = await self._gather_parallel(tasks, task_names, cancels)
        if not self._require_all:
            self._warn_parallel_task_exceptions(results)
        sent, failures = self._collect_parallel_results(tasks, task_names, results, cancels)
        if self._require_all:
            self._finish_parallel_require_all(sent, failures)
        else:
            self._finish_parallel_soft(sent, failures)
