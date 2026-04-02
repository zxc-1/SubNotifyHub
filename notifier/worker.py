from __future__ import annotations

import asyncio
import time
from typing import Any, List, Optional

from core.logging import get_biz_logger, get_kind, get_trace_id, set_kind, set_trace_id
from core.task_registry import create_task_logged
from domain.models import NotificationContent
from notifier.dedup_key import compute_enqueue_dedup
from notifier.worker_deadletter import prune_deadletter_files, write_deadletter_async
from notifier.worker_retry import compute_backoff_seconds, get_retry_after_seconds
from notifier.worker_types import Handler, NotifierWorkerState, TaskEnvelope
from ports.worker import EnqueueResult, EnqueueStatus
from settings.runtime import get_settings

from . import worker_enqueue_flow, worker_runtime_flow
from .dedup import Deduper
from .errors import categorize_exc
from .metrics import metrics

biz = get_biz_logger(__name__)


class NotificationWorker:
    """
    简单的异步通知 worker：
    - 使用 asyncio.Queue 作为队列
    - 多个并发 worker 消费队列
    - stop() 会发送哨兵对象，确保队列中已有的任务处理完再退出
    """

    def __init__(self, handler: Handler) -> None:
        self._handler = handler
        self._queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=get_settings().NOTIFIER_MAX_QUEUE_SIZE)
        self._workers: List[asyncio.Task] = []
        self._stopped: bool = False
        # enqueue 兜底去重（防止同 item 多来源重复入队）。
        # IMPORTANT: we only mark dedup AFTER a successful put() into the queue.
        # Otherwise queue-full would permanently drop retried events.
        s = get_settings()
        enqueue_persistent = getattr(s, "ENQUEUE_DEDUP_PERSISTENT", None)
        if enqueue_persistent is None:
            enqueue_persistent = bool(getattr(s, "DEDUP_PERSISTENT", False))
        key_prefix = str(getattr(s, "ENQUEUE_DEDUP_KEY_PREFIX", "dedup:enqueue:") or "dedup:enqueue:")
        self._enqueue_deduper = Deduper(
            ttl_seconds=s.DEDUP_TTL_SECONDS,
            max_size=s.DEDUP_MAX_SIZE,
            persistent=bool(enqueue_persistent),
            key_prefix=key_prefix,
        )
        # In-process inflight guard to avoid concurrent duplicate enqueues
        # when we do "check -> enqueue -> mark".
        self._enqueue_inflight: set[str] = set()
        self._enqueue_inflight_lock = asyncio.Lock()

        # 专用哨兵对象，用于优雅退出
        self._sentinel = object()
        # delayed retry tasks (sleep+requeue), tracked for shutdown cleanup
        self._delayed_tasks: set[asyncio.Task] = set()

    # ---------------------- 只读属性 ----------------------

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    @property
    def max_queue_size(self) -> int:
        return self._queue.maxsize

    @property
    def running_workers(self) -> int:
        return sum(1 for t in self._workers if not t.done())

    # ---------------------- 生命周期 ----------------------

    async def start(self) -> None:
        if self._workers:
            return
        self._stopped = False

        with biz.entry(domain="通知Worker", action="启动", group_title="通知 Worker 启动"):
            biz.step("清理死信文件", i=1, total=3)
            # Best-effort: prune dead-letter files on startup (retention/cap).
            try:
                await asyncio.to_thread(prune_deadletter_files)
                biz.ok("✅ 死信文件清理完成：已按保留策略清理旧死信文件。无需操作。")
            except (OSError, RuntimeError) as e:
                biz.warn(
                    "⚠️ 死信文件清理失败：本次启动将跳过清理（不影响推送）。建议检查死信目录权限/磁盘状态。",
                    stage="worker_start",
                    错误=type(e).__name__,
                    原因=str(e)[:100],
                )

            biz.step("初始化 Worker 池", i=2, total=3)
            concurrency = get_settings().NOTIFIER_WORKER_CONCURRENCY
            biz.detail("Worker 配置已加载", stage="worker_start", concurrency=concurrency, max_queue=self._queue.maxsize)

            biz.step("启动 Worker 协程", i=3, total=3)
            for i in range(concurrency):
                task = create_task_logged(
                    self._run_loop(i),
                    name=f"notifier-worker-{i}",
                    log=biz,
                )
                self._workers.append(task)
            biz.ok(f"✅ Worker 启动成功：已启动 {concurrency} 个消费者协程。无需操作。")

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True

        with biz.entry(domain="通知Worker", action="停止", group_title="通知 Worker 停止"):
            biz.step("发送停止信号", i=1, total=3)
            # 为每个 worker 投递一个哨兵，优先 non-blocking。
            # 队列满时若直接 await put() 可能导致 shutdown 卡死。
            sentinel_sent = 0
            for _ in self._workers:
                try:
                    self._queue.put_nowait(self._sentinel)
                    sentinel_sent += 1
                    continue
                except asyncio.QueueFull:
                    pass

                # 兜底：给一次短超时机会；再失败就取消 worker（宁可不优雅也不能卡死）
                try:
                    await asyncio.wait_for(self._queue.put(self._sentinel), timeout=1.0)
                    sentinel_sent += 1
                except Exception:
                    biz.warn(
                        "⚠️ Worker 停止降级：队列已满无法投递停止信号，将强制取消 Worker。建议检查队列堆积原因或提高队列容量。",
                        stage="worker_stop",
                        原因="queue_full_stop",
                    )
                    for t in self._workers:
                        t.cancel()
                    break

            biz.detail("已发送停止信号", stage="worker_stop", sent=sentinel_sent, total=len(self._workers))

            biz.step("清理延迟重试任务", i=2, total=3)
            # Cancel any pending delayed-retry tasks (sleep+requeue) so shutdown won't leak.
            try:
                delayed_count = len(getattr(self, "_delayed_tasks", set()))
                for t in list(getattr(self, "_delayed_tasks", set())):
                    try:
                        t.cancel()
                    except (RuntimeError, ValueError):
                        pass
                if getattr(self, "_delayed_tasks", None):
                    await asyncio.gather(*list(self._delayed_tasks), return_exceptions=True)
                    self._delayed_tasks.clear()
                if delayed_count > 0:
                    biz.ok(f"✅ 延迟任务清理完成：已取消并回收 {delayed_count} 个延迟重试任务。无需操作。")
            except (RuntimeError, ValueError) as e:
                biz.warn(
                    "⚠️ 清理延迟任务失败：部分延迟重试任务可能未释放（不影响本次停止）。建议检查事件循环状态/任务取消情况。",
                    stage="worker_stop",
                    错误=type(e).__name__,
                    原因=str(e)[:100],
                )

            biz.step("等待 Worker 退出", i=3, total=3)
            await asyncio.gather(*self._workers, return_exceptions=True)
            worker_count = len(self._workers)
            self._workers.clear()
            biz.ok(f"✅ Worker 停止完成：已停止 {worker_count} 个 Worker 协程。无需操作。")

    # ---------------------- 任务入口 ----------------------

    def _inherit_context(self, payload: Any) -> tuple[str, str]:
        """Derive (trace_id, kind) for this task.

        Priority:
          1) explicit payload fields (_trace_id/_kind) when payload is dict
          2) current contextvars (request/user context)
        """
        tid = ""
        k = ""
        if isinstance(payload, dict):
            tid = str(payload.get("_trace_id") or "")
            k = str(payload.get("_kind") or "")
        if not tid:
            tid = str(get_trace_id() or "")
        if not k:
            k = str(get_kind() or "")
        return tid, k

    def _prepare_task_envelope(self, payload: Any, *, trace_id: str, kind: str, created_at: float) -> TaskEnvelope:
        if isinstance(payload, dict):
            payload.setdefault("_trace_id", trace_id)
            payload.setdefault("_kind", kind)
        return TaskEnvelope(payload=payload, trace_id=trace_id, kind=kind, created_at=created_at)

    def _first_payload_line(self, payload: Any) -> str:
        if not isinstance(payload, NotificationContent) or not getattr(payload, "text", None):
            return ""
        first = (str(getattr(payload, "text", "") or "").splitlines()[0]).strip()
        return first[:120] + "…" if len(first) > 120 else first

    def _attach_enqueue_dedup(self, env: TaskEnvelope, payload: Any, kind: str) -> tuple[str, str, str]:
        key = ""
        event = ""
        media_sig = ""
        try:
            key, event, media_sig = compute_enqueue_dedup(
                payload,
                episode_strategy=str(get_settings().EPISODE_DEDUP_STRATEGY or "default"),
            )
        except (ValueError, TypeError, AttributeError, KeyError):
            biz.warn(
                "⚠️ 构建入队去重键失败：payload 格式异常或缺少必要字段，任务将继续入队但可能产生重复通知。建议检查上游事件 payload 字段与类型。",
                payload_type=type(payload).__name__,
                reason="enqueue_dedup_key_build_failed",
            )
        env.dedup_key = str(key or "")
        env.media_sig = str(media_sig or "")
        env.event = str(event or "")
        try:
            if key and isinstance(payload, NotificationContent):
                biz.detail(
                    "dedup_key 已构建",
                    kind=kind,
                    event=event,
                    media_sig=media_sig,
                    key=key,
                    first=self._first_payload_line(payload),
                )
        except (AttributeError, TypeError, IndexError):
            pass
        return key, event, media_sig

    async def _reserve_enqueue_dedup(
        self,
        *,
        key: str,
        event: str,
        media_sig: str,
        payload: Any,
    ) -> Optional[EnqueueResult]:
        if not key:
            return None
        try:
            async with self._enqueue_inflight_lock:
                if key in self._enqueue_inflight or self._enqueue_deduper.is_duplicate(key):
                    metrics.inc("enqueue_duplicate_dropped")
                    try:
                        biz.detail(
                            "重复任务已丢弃",
                            key=key,
                            event=event,
                            media_sig=media_sig,
                            first=self._first_payload_line(payload),
                        )
                    except (AttributeError, TypeError, IndexError):
                        biz.detail("重复任务已丢弃", key=key)
                    biz.warn(
                        "⚠️ 通知入队已跳过：检测到重复任务（去重命中），将不再重复发送。无需操作。",
                        阶段="通知入队",
                        去重键=str(key)[:200],
                        事件=str(event or "")[:80],
                        媒体签名=str(media_sig or "")[:120],
                        原因="去重命中",
                        reason="enqueue_duplicate",
                    )
                    return EnqueueResult.ok_result(status=EnqueueStatus.DUPLICATE, reason="duplicate")
                self._enqueue_inflight.add(key)
        except (RuntimeError, ValueError):
            return None
        return None

    async def _finalize_enqueue_dedup(self, key: str, *, success: bool) -> None:
        if not key:
            return
        try:
            async with self._enqueue_inflight_lock:
                self._enqueue_inflight.discard(key)
                if success:
                    self._enqueue_deduper.mark(key)
        except (RuntimeError, ValueError):
            pass

    def _record_enqueue_success(self, env: TaskEnvelope, *, waited_sec: float | None = None) -> EnqueueResult:
        env.enqueued_at = time.monotonic()
        try:
            metrics.observe("enqueue_put_ms", (env.enqueued_at - env.created_at) * 1000.0)
        except (ValueError, TypeError):
            pass
        metrics.inc("enqueue_success")
        log_kwargs = {"阶段": "通知入队", "队列占用": f"{self._queue.qsize()}/{self._queue.maxsize}"}
        if waited_sec is None:
            biz.ok("✅ 通知入队成功：任务已写入队列，后续将由 Worker 异步处理。无需操作。", **log_kwargs)
            return EnqueueResult.ok_result(status=EnqueueStatus.OK)
        biz.ok("✅ 通知入队成功：队列曾满但等待后已成功入队。无需操作。", **log_kwargs, 等待秒=waited_sec)
        return EnqueueResult.ok_result(status=EnqueueStatus.OK, reason="enqueued_after_wait")

    async def _enqueue_with_backpressure(self, env: TaskEnvelope) -> tuple[EnqueueResult, bool]:
        try:
            self._queue.put_nowait(env)
            return self._record_enqueue_success(env), True
        except asyncio.QueueFull:
            metrics.inc("enqueue_full")

        timeout = float(get_settings().NOTIFIER_ENQUEUE_TIMEOUT or 0)
        if timeout <= 0:
            await write_deadletter_async(reason="queue_full_no_wait", env=env)
            metrics.inc("enqueue_dropped")
            biz.fail(
                "❌ 通知入队失败：队列已满且配置为不等待，任务已写入死信文件。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议提高队列容量/并发，或排查是否出现消息风暴。",
                stage="enqueue",
                queue_size=self._queue.qsize(),
                max_queue=self._queue.maxsize,
                timeout_sec=0,
                reason="queue_full_no_wait",
            )
            return EnqueueResult.fail(status=EnqueueStatus.QUEUE_FULL, reason="queue_full_no_wait"), False

        try:
            await asyncio.wait_for(self._queue.put(env), timeout=timeout)
            return self._record_enqueue_success(env, waited_sec=timeout), True
        except Exception:
            await write_deadletter_async(reason="queue_full_timeout", env=env)
            metrics.inc("enqueue_dropped")
            biz.fail(
                f"❌ 通知入队失败：队列已满，等待 {timeout:.1f}s 仍无法入队，任务已写入死信文件。"
                "建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议提高队列容量/并发，或排查是否出现消息风暴。",
                stage="enqueue",
                queue_size=self._queue.qsize(),
                max_queue=self._queue.maxsize,
                waited_sec=timeout,
                reason="queue_full_timeout",
            )
            return EnqueueResult.fail(status=EnqueueStatus.QUEUE_FULL, reason="queue_full_timeout"), False

    def build_worker_state(self, payload: Any) -> NotifierWorkerState:
        created_at = time.monotonic()
        trace_id, kind = self._inherit_context(payload)
        envelope = self._prepare_task_envelope(payload, trace_id=trace_id, kind=kind, created_at=created_at)
        dedup_key, event, media_sig = self._attach_enqueue_dedup(envelope, payload, kind)
        return NotifierWorkerState(
            payload=payload,
            trace_id=trace_id,
            kind=kind,
            created_at=created_at,
            envelope=envelope,
            dedup_key=dedup_key,
            event=event,
            media_sig=media_sig,
        )

    async def reserve_enqueue_dedup(self, state: NotifierWorkerState) -> Optional[EnqueueResult]:
        return await self._reserve_enqueue_dedup(
            key=state.dedup_key,
            event=state.event,
            media_sig=state.media_sig,
            payload=state.payload,
        )

    async def persist_queue_entry(self, state: NotifierWorkerState) -> tuple[EnqueueResult, bool]:
        return await worker_enqueue_flow.persist_queue_entry(self, state)

    async def finalize_enqueue_result(self, state: NotifierWorkerState, *, success: bool) -> None:
        await worker_enqueue_flow.finalize_enqueue_result(self, state, success=success)

    async def enqueue(self, payload: Any) -> EnqueueResult:
        return await worker_enqueue_flow.enqueue(self, payload)

    async def _delayed_requeue(self, env: TaskEnvelope, delay: float) -> None:
        """Sleep for delay seconds and then re-enqueue the task.

        This avoids blocking a worker during backoff.
        """
        try:
            await asyncio.sleep(max(0.0, float(delay)))
            if self._stopped:
                metrics.inc("notify_retry_dropped")
                return
            try:
                self._queue.put_nowait(env)
                metrics.inc("notify_retry_enqueued")
            except asyncio.QueueFull:
                # Best-effort short wait; drop if still full.
                try:
                    await asyncio.wait_for(self._queue.put(env), timeout=1.0)
                    metrics.inc("notify_retry_enqueued")
                except (asyncio.TimeoutError, RuntimeError):
                    biz.fail(
                        "❌ 重试任务入队失败：队列已满导致重试任务丢弃。建议提高队列容量/并发或排查是否出现消息风暴。",
                        stage="retry_requeue",
                        queue_size=self._queue.qsize(),
                        max_queue=self._queue.maxsize,
                        reason="queue_full",
                    )
                    metrics.inc("notify_retry_dropped")
        except asyncio.CancelledError:
            # shutdown
            return
        except (RuntimeError, ValueError, OSError) as e:
            biz.fail(
                "❌ 延迟重入队失败：重试任务未能重新入队。建议检查事件循环状态/队列容量/任务取消情况。",
                stage="retry_requeue",
                错误=type(e).__name__,
                exc_info=True,
            )
            metrics.inc("notify_retry_dropped")

    # ---------------------- 内部循环 ----------------------

    def _on_queue_dequeued(self) -> None:
        biz.detail(
            "ℹ️ 队列出队：从通知队列中取出一个待处理任务。说明：Worker 正在消费队列中的任务",
            queue_size=f"{self._queue.qsize()}/{self._queue.maxsize}",
        )
        try:
            metrics.set_gauge("queue_length", float(self.queue_size))
        except (ValueError, TypeError):
            pass

    def _unwrap_queue_item(self, item: Any) -> tuple[Optional[TaskEnvelope], Any]:
        if isinstance(item, TaskEnvelope):
            return item, item.payload
        return None, item

    def _observe_queue_latency(self, env: Optional[TaskEnvelope]) -> None:
        try:
            now = time.monotonic()
            if env is not None:
                if env.enqueued_at:
                    metrics.observe("queue_wait_ms", (now - env.enqueued_at) * 1000.0)
                if env.created_at:
                    metrics.observe("queue_total_delay_ms", (now - env.created_at) * 1000.0)
        except (ValueError, TypeError, AttributeError):
            biz.detail(f"记录队列延迟指标失败 - env类型={type(env).__name__}。可能原因：时间戳字段缺失或格式异常。影响：监控指标可能不准确，但不影响任务处理")

    def _resolve_worker_context(self, env: Optional[TaskEnvelope], payload: Any) -> tuple[str, str]:
        trace_id = env.trace_id if env else ""
        kind = env.kind if env else ""
        if (not trace_id or not kind) and isinstance(payload, dict):
            trace_id = trace_id or str(payload.get("_trace_id") or "")
            kind = kind or str(payload.get("_kind") or "")
        return trace_id, kind

    def _ensure_task_envelope(
        self,
        env: Optional[TaskEnvelope],
        payload: Any,
        *,
        trace_id: str,
        kind: str,
        attempts: int,
    ) -> TaskEnvelope:
        if env is not None:
            env.attempts = attempts
            return env
        return TaskEnvelope(payload=payload, trace_id=trace_id, kind=kind, attempts=attempts)

    def _next_attempt(self, env: Optional[TaskEnvelope], payload: Any) -> int:
        attempts = 1
        try:
            if env is not None:
                env.attempts += 1
                return env.attempts
            if isinstance(payload, dict):
                attempts = int(payload.get("__attempts", 0)) + 1
                payload["__attempts"] = attempts
        except (ValueError, TypeError, AttributeError):
            pass
        return attempts

    async def _handle_non_retryable_failure(
        self,
        *,
        exc: Exception,
        payload: Any,
        env: Optional[TaskEnvelope],
        trace_id: str,
        kind: str,
        attempts: int,
        category: str,
    ) -> None:
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            await write_deadletter_async(reason="handler_non_retryable", env=envelope, exc=exc)
            biz.warn(
                "⚠️ 不重试并写入死信：错误类型不可重试，任务已写入死信文件。建议修复问题后重放死信。",
                原因="handler_non_retryable",
                category=category,
            )
        except (OSError, RuntimeError):
            biz.warn(
                "⚠️ 不重试但写死信失败：无法写入死信文件，任务可能丢失。建议检查死信目录权限/磁盘空间。",
                原因="handler_non_retryable",
                category=category,
            )
        metrics.inc("notify_failed_permanent")

    def _compute_retry_backoff(self, exc: Exception, *, attempts: int, base_backoff: float) -> float:
        settings = get_settings()
        cap_val = float(getattr(settings, "NOTIFIER_RETRY_BACKOFF_MAX_SEC", 0.0) or 0.0)
        cap = cap_val if cap_val > 0 else None
        jitter_ratio = float(getattr(settings, "NOTIFIER_RETRY_JITTER_RATIO", 0.0) or 0.0)

        retry_after = get_retry_after_seconds(exc)
        if cap is not None and retry_after is not None:
            retry_after = min(float(retry_after), float(cap))

        return compute_backoff_seconds(
            attempts=attempts,
            base_backoff=float(base_backoff),
            cap=cap,
            jitter_ratio=jitter_ratio,
            retry_after=retry_after,
        )

    async def _schedule_retry(
        self,
        *,
        exc: Exception,
        payload: Any,
        env: Optional[TaskEnvelope],
        trace_id: str,
        kind: str,
        attempts: int,
        max_attempts: int,
        base_backoff: float,
    ) -> None:
        backoff = self._compute_retry_backoff(exc, attempts=attempts, base_backoff=base_backoff)
        metrics.inc("notify_retry_scheduled")
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            task = create_task_logged(self._delayed_requeue(envelope, backoff), name="notifier_delayed_requeue", log=biz)
            self._delayed_tasks.add(task)
            task.add_done_callback(lambda t: self._delayed_tasks.discard(t))
            biz.info(
                f"ℹ️ 已安排重试：第 {attempts}/{max_attempts} 次，将在 {round(float(backoff), 2)} 秒后重入队。无需操作。",
                backoff_sec=round(float(backoff), 2),
                attempts=attempts,
                max_attempts=max_attempts,
                reason="retry_scheduled",
            )
        except (RuntimeError, ValueError):
            metrics.inc("notify_retry_dropped")
            biz.warn(
                "⚠️ 安排重试失败：无法创建延迟重入队任务，本次任务可能丢失。建议检查事件循环状态与队列容量。",
                backoff_sec=round(float(backoff), 2),
                reason="retry_schedule_failed",
            )

    async def _handle_max_retries_exceeded(
        self,
        *,
        exc: Exception,
        payload: Any,
        env: Optional[TaskEnvelope],
        trace_id: str,
        kind: str,
        attempts: int,
        max_attempts: int,
    ) -> None:
        metrics.inc("notify_failed_permanent")
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            await write_deadletter_async(reason="max_retries_exceeded", env=envelope, exc=exc)
            biz.fail(
                f"❌ 超过最大重试次数：已重试 {max_attempts} 次仍失败，任务已写入死信文件。建议排查网络/代理后重放死信。",
                stage="handler_retry",
                reason="max_retries_exceeded",
                max_attempts=max_attempts,
            )
        except (OSError, RuntimeError):
            biz.warn(
                f"⚠️ 超过最大重试次数但写死信失败：已重试 {max_attempts} 次仍失败，但无法写入死信文件。建议检查死信目录权限/磁盘空间。",
                stage="handler_retry",
                reason="max_retries_exceeded_deadletter_write_failed",
                max_attempts=max_attempts,
            )

    async def _handle_handler_failure(
        self,
        exc: Exception,
        *,
        payload: Any,
        env: Optional[TaskEnvelope],
        trace_id: str,
        kind: str,
    ) -> None:
        category = categorize_exc(exc)
        max_attempts = get_settings().NOTIFIER_MAX_RETRY
        base_backoff = get_settings().NOTIFIER_RETRY_BACKOFF_BASE
        attempts = self._next_attempt(env, payload)

        biz.fail(
            "❌ 通知处理失败：handler 抛出异常，将根据错误类型决定重试或写死信。建议查看 category/attempts 并检查网络或 payload。",
            exc=exc,
            category=category,
            attempts=attempts,
            max_attempts=max_attempts,
        )
        biz.step(
            "重试/死信策略",
            i=2,
            total=3,
            category=category,
            attempts=attempts,
            max_attempts=max_attempts,
        )

        if category != "network":
            await self._handle_non_retryable_failure(
                exc=exc,
                payload=payload,
                env=env,
                trace_id=trace_id,
                kind=kind,
                attempts=attempts,
                category=category,
            )
            return
        if attempts <= max_attempts:
            await self._schedule_retry(
                exc=exc,
                payload=payload,
                env=env,
                trace_id=trace_id,
                kind=kind,
                attempts=attempts,
                max_attempts=max_attempts,
                base_backoff=float(base_backoff),
            )
            return
        await self._handle_max_retries_exceeded(
            exc=exc,
            payload=payload,
            env=env,
            trace_id=trace_id,
            kind=kind,
            attempts=attempts,
            max_attempts=max_attempts,
        )

    def _record_handler_success(self, started_at: float) -> None:
        try:
            metrics.observe("notify_handle_ms", (time.monotonic() - started_at) * 1000.0)
        except (ValueError, TypeError):
            pass
        biz.ok("✅ 通知处理成功：handler 已完成处理并返回。无需操作。")
        metrics.inc("notify_success")

    async def _process_queue_item(self, worker_id: int, item: Any) -> bool:
        if item is self._sentinel:
            return True

        env, payload = self._unwrap_queue_item(item)
        self._observe_queue_latency(env)
        trace_id, kind = self._resolve_worker_context(env, payload)

        with set_trace_id(trace_id), set_kind(kind):
            with biz.entry(
                domain="通知Worker",
                action="任务处理",
                group_title="通知任务处理",
                worker=worker_id,
                kind=str(kind or ""),
                trace_id=str(trace_id or ""),
            ):
                biz.step("执行 handler", i=1, total=3)
                started_at = time.monotonic()
                try:
                    await self._handler(payload)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    await self._handle_handler_failure(exc, payload=payload, env=env, trace_id=trace_id, kind=kind)
                else:
                    self._record_handler_success(started_at)
                biz.step("结束", i=3, total=3)
        return False

    async def load_next_envelope(self, worker_id: int) -> Any:
        return await worker_runtime_flow.load_next_envelope(self, worker_id)

    async def process_envelope(self, item: Any, *, worker_id: int) -> bool:
        return await worker_runtime_flow.process_envelope(self, item, worker_id=worker_id)

    async def handle_retry_or_deadletter(self, item: Any, *, worker_id: int, exc: Exception) -> None:
        await worker_runtime_flow.handle_retry_or_deadletter(self, item, worker_id=worker_id, exc=exc)

    async def acknowledge_envelope(self, item: Any) -> None:
        await worker_runtime_flow.acknowledge_envelope(self, item)

    async def _run_loop(self, worker_id: int) -> None:
        await worker_runtime_flow.run_loop(self, worker_id)

    def _cancelled_error(self):
        return asyncio.CancelledError

    async def _write_deadletter_async(self, *, reason: str, env: TaskEnvelope, exc: Exception) -> None:
        await write_deadletter_async(reason=reason, env=env, exc=exc)
