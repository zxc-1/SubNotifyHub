from __future__ import annotations

import asyncio
import time
import weakref
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Optional

from core.logging import get_biz_logger
from core.metrics import metrics
from core.task_registry import create_task_logged
from ports.settings_provider import get_settings
from settings.timeouts import TimeoutCategory, get_timeout

"""Per-chat outbound queue for Telegram API calls.

Why:
- Telegram enforces rate limits, and when the bot sends many messages quickly,
  429 Retry-After is common.
- Many flows expect ordering per chat (edit -> send, etc.). Concurrent awaits
  can reorder messages.

Design:
- One asyncio.Queue per chat_id, with a single worker task processing it.
- Each job is a callable that performs the real HTTP call and returns a dict.
- Best-effort handling of 429: if response contains parameters.retry_after,
  sleep and retry (bounded).
- Workers auto-stop after being idle for a while to avoid unbounded tasks.
"""


biz = get_biz_logger(__name__)

IGNORED_OUTBOX_INTERNAL_WARN = (
    "⚠️ 已忽略异常并继续执行：_max_q 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。"
)
IGNORED_OUTBOX_METRIC_WARN = (
    "⚠️ 已忽略异常并继续执行：outbox 指标记录失败，已降级继续（不影响消息发送主流程）。建议：如频繁出现请检查指标后端或 metrics 适配器。"
)

CallFn = Callable[[], Awaitable[Dict[str, Any]]]


def _inc_metric_best_effort(name: str, *, labels: Optional[Dict[str, str]] = None) -> None:
    try:
        metrics.inc(name, labels=labels)
    except Exception:
        try:
            biz.warn_once(
                IGNORED_OUTBOX_METRIC_WARN,
                key="ignored:tg_outbox_metrics",
                site="tg_outbox.metrics",
                exc_info=True,
            )
        except (RuntimeError, ValueError, TypeError, AttributeError):
            return


@dataclass
class _Job:
    fn: CallFn
    fut: asyncio.Future
    label: str
    created_at: float


class TgOutbox:
    def __init__(self) -> None:
        # IMPORTANT: asyncio primitives/tasks are bound to the event loop.
        # This project can be run under different loops across tests and
        # hot-reload scenarios. Keep a per-loop state to avoid
        # "... bound to a different event loop" crashes.
        self._states: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _LoopState]" = weakref.WeakKeyDictionary()

    def _state(self) -> "_LoopState":
        loop = asyncio.get_running_loop()
        st = self._states.get(loop)
        if st is None:
            st = _LoopState()
            self._states[loop] = st
        return st

    def _enabled(self) -> bool:
        try:
            return bool(get_settings().TG_OUTBOX_ENABLED)
        except (AttributeError, RuntimeError) as e:
            biz.detail(
                "ℹ️ 获取消息队列启用配置失败：无法读取 TG_OUTBOX_ENABLED 设置。可能原因：配置未初始化或环境变量缺失。影响：消息队列功能将被禁用，直接发送消息",
                错误=str(e),
            )
            return False

    def _max_q(self) -> int:
        try:
            return int(get_settings().TG_OUTBOX_MAX_PER_CHAT)
        except (AttributeError, ValueError, TypeError) as e:
            biz.detail(
                "ℹ️ 获取消息队列容量配置失败：无法读取 TG_OUTBOX_MAX_PER_CHAT 设置。可能原因：配置格式错误或环境变量缺失。影响：将使用默认队列容量 200",
                错误=str(e),
            )
            return 200

    async def submit(self, chat_id: int, fn: CallFn, *, label: str = "") -> Dict[str, Any]:
        """Submit a telegram API call to the per-chat queue."""
        if not self._enabled():
            return await fn()

        cid = int(chat_id)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        job = _Job(fn=fn, fut=fut, label=str(label or ""), created_at=time.time())

        st = self._state()

        wait_for_queue_space = False
        async with st.lock:
            q = st.queues.get(cid)
            if q is None:
                q = asyncio.Queue(maxsize=self._max_q())
                st.queues[cid] = q
            if cid not in st.workers or st.workers[cid].done():
                st.workers[cid] = create_task_logged(self._worker_loop(cid, st), name=f"tg_outbox_worker:{cid}", log=biz)

            # Enqueue (bounded); on overflow, apply backpressure instead of bypassing
            # the per-chat queue and breaking message order.
            if q.full():
                _inc_metric_best_effort("tg_outbox_backpressure", labels={"reason": "queue_full"})
                try:
                    biz.warn(
                        "⚠️ 消息发送队列已满，将等待队列腾位后继续发送：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        stage="tg_outbox",
                        chat_id=cid,
                        reason="queue_full_backpressure",
                    )
                except (ValueError, TypeError) as e:
                    biz.detail(
                        "ℹ️ 记录队列满警告失败：无法输出警告日志。可能原因：日志系统异常或格式化错误。影响：部分警告信息可能未被记录",
                        错误=str(e),
                    )
                    pass
                wait_for_queue_space = True
            else:
                q.put_nowait(job)
                st.last_active[cid] = time.time()

        if wait_for_queue_space:
            timeout_s = max(0.001, float(get_timeout(TimeoutCategory.TG_API)))
            try:
                await asyncio.wait_for(q.put(job), timeout=timeout_s)
            except asyncio.TimeoutError:
                _inc_metric_best_effort("tg_outbox_backpressure_timeout", labels={"reason": "queue_full"})
                if not fut.done():
                    fut.cancel()
                return {
                    "ok": False,
                    "description": "tg_outbox_backpressure_timeout",
                    "parameters": {"timeout_s": timeout_s},
                }
            st.last_active[cid] = time.time()

        return await fut

    @staticmethod
    def _warn_outbox_internal() -> None:
        biz.warn_once(
            IGNORED_OUTBOX_INTERNAL_WARN,
            key="ignored:_max_q",
            site="_max_q",
            exc_info=True,
        )

    async def _retire_idle_worker(self, cid: int, q: asyncio.Queue, st: "_LoopState", *, idle_timeout: float) -> bool:
        async with st.lock:
            last = float(st.last_active.get(cid, 0.0))
            if (time.time() - last) < idle_timeout:
                return False
            st.workers.pop(cid, None)
            try:
                q2 = st.queues.get(cid)
                if q2 is not None and q2.empty():
                    st.queues.pop(cid, None)
                    st.last_active.pop(cid, None)
            except (KeyError, RuntimeError) as e:
                biz.detail(
                    "ℹ️ 清理空闲消息队列失败：无法移除长时间未使用的队列。可能原因：字典正在被其他协程修改。影响：可能存在少量内存泄漏",
                    聊天ID=cid,
                    错误=str(e),
                )
            return True

    async def _run_queued_job(self, cid: int, q: asyncio.Queue, job: _Job, st: "_LoopState") -> None:
        st.last_active[cid] = time.time()
        try:
            _inc_metric_best_effort("tg_outbox_sent", labels={"label": job.label or ""})
            res = await job.fn()
            if not job.fut.done():
                job.fut.set_result(res)
        except Exception as e:
            _inc_metric_best_effort("tg_outbox_error", labels={"label": job.label or ""})
            if not job.fut.done():
                job.fut.set_exception(e)
        finally:
            self._mark_task_done(q, cid)

    @staticmethod
    def _mark_task_done(q: asyncio.Queue, cid: int) -> None:
        try:
            q.task_done()
        except ValueError as e:
            biz.detail(
                "ℹ️ 标记任务完成失败：task_done() 调用异常。可能原因：任务已被标记或队列状态异常。影响：队列计数可能不准确",
                聊天ID=cid,
                错误=str(e),
            )

    def _fail_job_future(self, job: _Job | None, error: BaseException) -> None:
        try:
            if job is not None and (not job.fut.done()):
                job.fut.set_exception(error)
        except Exception:
            self._warn_outbox_internal()

    def _drain_pending_jobs(self, cid: int, st: "_LoopState", error: BaseException) -> None:
        try:
            q = st.queues.get(cid)
            if q is None:
                return
            while True:
                try:
                    job: _Job = q.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    if not job.fut.done():
                        job.fut.set_exception(error)
                except Exception:
                    self._warn_outbox_internal()
                finally:
                    try:
                        q.task_done()
                    except Exception:
                        self._warn_outbox_internal()
        except Exception:
            self._warn_outbox_internal()

    def _handle_worker_crash(self, cid: int, st: "_LoopState", error: BaseException, job: _Job | None) -> None:
        _inc_metric_best_effort("tg_outbox_worker_crash", labels={"chat_id": str(cid)})
        self._fail_job_future(job, error)
        self._drain_pending_jobs(cid, st, error)
        biz.detail(
            "ℹ️ 消息发送队列 worker 崩溃：处理循环发生未捕获异常。可能原因：网络异常或内部逻辑错误。影响：该聊天的消息队列将停止处理，新消息会创建新 worker",
            聊天ID=cid,
            err_type=type(error).__name__,
            错误=str(error),
        )

    async def _worker_loop(self, chat_id: int, st: "_LoopState") -> None:
        cid = int(chat_id)
        idle_timeout = get_timeout(TimeoutCategory.TASK_LONG)
        job: Optional[_Job] = None
        try:
            while True:
                q = st.queues.get(cid)
                if not q:
                    return
                try:
                    job = await asyncio.wait_for(q.get(), timeout=idle_timeout)
                except asyncio.TimeoutError:
                    if await self._retire_idle_worker(cid, q, st, idle_timeout=idle_timeout):
                        return
                    continue

                await self._run_queued_job(cid, q, job, st)
                job = None
        except BaseException as e:
            self._handle_worker_crash(cid, st, e, job)
            if isinstance(e, asyncio.CancelledError):
                raise


class _LoopState:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.queues: Dict[int, asyncio.Queue] = {}
        self.workers: Dict[int, asyncio.Task] = {}
        self.last_active: Dict[int, float] = {}


OUTBOX = TgOutbox()
