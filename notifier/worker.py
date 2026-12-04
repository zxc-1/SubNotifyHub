from __future__ import annotations

import asyncio
import time
from typing import Any, List, Optional

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger, set_kind, set_trace_id
from core.task_registry import create_task_logged
from notifier.worker_deadletter import write_deadletter, write_deadletter_async
from notifier.worker_failure_policy import attach_worker_runtime_policy, worker_failure_exception, worker_runtime_policy
from notifier.worker_retry import compute_backoff_seconds, get_retry_after_seconds
from notifier.worker_types import Handler, NotifierWorkerState, TaskEnvelope
from ports.worker import EnqueueResult, EnqueueStatus
from settings.runtime import get_settings

from . import worker_context, worker_enqueue_flow, worker_lifecycle, worker_runtime_flow
from .dedup import Deduper
from .errors import RetryableNotifyError, cancelled_mid_send_error, categorize_exc, is_delivery_unknown, should_retry, unsent_remainder
from .metrics import metrics

biz = get_biz_logger(__name__)

# Emby 回调和直接推送的通知内容（如 MediaHelp）都到配置页补发：那里按记录补发、不查入队去重，
# 不用再拼 replay_deadletter 命令（去重窗口内重放会被当成重复丢掉）
_DELIVERY_UNKNOWN_MESSAGE = (
    "⚠️ 通知可能没送达（发送超时或 Telegram 返回 5xx，消息也可能已经发出去了）：为避免重复，没有自动重发，已写入死信文件。"
    "建议：先到 TG 里核对，确实没收到请到配置页「通知器」→「没发出去的通知」补发。"
)


# 前面的部分已经发出去了：死信 payload 只剩没确认送达的部分（原回调在 original_payload），replay_deadletter 不补这种
_PARTLY_SENT_MESSAGE = (
    "⚠️ 通知只发出去了一部分（前面的图片/分段已经发出去了，后面的没确认送达）：为避免重复，没有自动重发，"
    "已写入死信文件（只留没发出去的部分）。建议：先到 TG 里核对，到配置页「通知器」→「没发出去的通知」补发剩下的部分。"
)


# 强制停止（stop() 放不进停止信号、进程退出）时 worker 被直接取消：正在处理的这条说不准发没发出去
_CANCELLED_IN_FLIGHT_MESSAGE = (
    "⚠️ 通知处理到一半被取消（强制停止）：说不准发没发出去，已写入死信文件，没有自动重发。"
    "建议：先到 TG 里核对，确实没收到请到配置页「通知器」→「没发出去的通知」补发。"
)
_CANCELLED_IN_FLIGHT_ERROR = "通知处理到一半被取消（服务退出或强制停止）：说不准发没发出去"
# 强制停止时还在队列里、没开始处理的：确定没发
_STOPPED_QUEUED_MESSAGE = "⚠️ 服务停止时还有通知在队列里没处理：确定没发出去，已写入死信文件。建议：到配置页「通知器」→「没发出去的通知」补发。"
_STOPPED_QUEUED_ERROR = "服务停止时还在队列里，没开始处理：确定没发出去"


def _deadletter_message(exc: BaseException, default: str) -> str:
    return _PARTLY_SENT_MESSAGE if unsent_remainder(exc) is not None else default


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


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
            enqueue_persistent = parse_bool_flag(getattr(s, "DEDUP_PERSISTENT", False), default=False)
        key_prefix = str(getattr(s, "ENQUEUE_DEDUP_KEY_PREFIX", "dedup:enqueue:") or "dedup:enqueue:")
        self._enqueue_deduper = Deduper(
            ttl_seconds=s.DEDUP_TTL_SECONDS,
            max_size=s.DEDUP_MAX_SIZE,
            persistent=parse_bool_flag(enqueue_persistent, default=False),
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

    # ---------------------- 任务入口 ----------------------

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
                            first=worker_context.first_payload_line(payload),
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
            await write_deadletter_async(
                reason="queue_full_no_wait",
                env=env,
                exc=worker_failure_exception("queue_full_no_wait", trace_id=env.trace_id),
            )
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
            await write_deadletter_async(
                reason="queue_full_timeout",
                env=env,
                exc=worker_failure_exception("queue_full_timeout", trace_id=env.trace_id),
            )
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

    def start(self):
        return worker_lifecycle.start(self)

    def stop(self):
        return worker_lifecycle.stop(self)

    def build_worker_state(self, payload: Any) -> NotifierWorkerState:
        return worker_context.build_worker_state(payload)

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

    def requeue_for_replay(self, payload: Any) -> bool:
        """把死信里的通知放回队列补发（配置页「补发」）；队列满或已停止返回 False。

        不查入队去重：原来那次入队已经记了，照常入队会被当成重复丢掉。调用方负责让人先确认没收到。
        不沿用死信里旧的 trace_id：这是新的一次处理。
        """
        if self._stopped:
            return False
        if isinstance(payload, dict):
            payload = {key: value for key, value in payload.items() if key != "_trace_id"}
        state = self.build_worker_state(payload)
        if state.envelope is None:
            return False
        try:
            self._queue.put_nowait(state.envelope)
        except asyncio.QueueFull:
            return False
        self._record_enqueue_success(state.envelope)
        return True

    async def _delayed_requeue(self, env: TaskEnvelope, delay: float) -> None:
        """Sleep for delay seconds and then re-enqueue the task.

        This avoids blocking a worker during backoff.
        """
        try:
            await asyncio.sleep(max(0.0, float(delay)))
            if self._stopped:
                metrics.inc("notify_retry_dropped")
                await self._write_retry_stopped_deadletter(env)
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
                    try:
                        await self._write_deadletter_async(
                            reason="retry_requeue_queue_full",
                            env=env,
                            exc=worker_failure_exception("retry_requeue_queue_full", trace_id=env.trace_id),
                        )
                    except (OSError, RuntimeError):
                        biz.warn(
                            "⚠️ 重试任务写死信失败：队列已满且死信写入失败，任务可能丢失。建议检查死信目录权限/磁盘空间。",
                            stage="retry_requeue",
                            reason="retry_requeue_deadletter_write_failed",
                        )
                    biz.fail(
                        "❌ 重试任务入队失败：队列已满，任务已写入死信文件。建议提高队列容量/并发或排查是否出现消息风暴，修复后重放死信。",
                        stage="retry_requeue",
                        queue_size=self._queue.qsize(),
                        max_queue=self._queue.maxsize,
                        reason="retry_requeue_queue_full",
                    )
                    metrics.inc("notify_retry_dropped")
        except asyncio.CancelledError:
            metrics.inc("notify_retry_dropped")
            await self._write_retry_stopped_deadletter(env)
            return
        except (RuntimeError, ValueError, OSError) as e:
            biz.fail(
                "❌ 延迟重入队失败：重试任务未能重新入队。建议检查事件循环状态/队列容量/任务取消情况。",
                stage="retry_requeue",
                错误=type(e).__name__,
                exc_info=True,
            )
            metrics.inc("notify_retry_dropped")

    async def _write_retry_stopped_deadletter(self, env: TaskEnvelope) -> None:
        try:
            await self._write_deadletter_async(
                reason="retry_requeue_worker_stopped",
                env=env,
                exc=worker_failure_exception("retry_requeue_worker_stopped", trace_id=env.trace_id),
            )
        except (OSError, RuntimeError):
            biz.warn(
                "⚠️ 重试任务写死信失败：Worker 停止时延迟重试被中断且死信写入失败，任务可能丢失。建议检查死信目录权限/磁盘空间。",
                stage="retry_requeue",
                reason="retry_requeue_worker_stopped_deadletter_write_failed",
            )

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
        exc = attach_worker_runtime_policy(exc, trace_id=trace_id)
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            await write_deadletter_async(reason="handler_non_retryable", env=envelope, exc=exc)
            biz.warn(
                _deadletter_message(exc, "⚠️ 不重试并写入死信：错误类型不可重试，任务已写入死信文件。建议修复问题后重放死信。"),
                原因="handler_non_retryable",
                category=category,
                **worker_runtime_policy(trace_id=trace_id),
            )
        except (OSError, RuntimeError):
            biz.warn(
                "⚠️ 不重试但写死信失败：无法写入死信文件，任务可能丢失。建议检查死信目录权限/磁盘空间。",
                原因="handler_non_retryable",
                category=category,
                **worker_runtime_policy(trace_id=trace_id),
            )
        metrics.inc("notify_failed_permanent")

    def _compute_retry_backoff(self, exc: Exception, *, attempts: int, base_backoff: float) -> float:
        settings = get_settings()
        cap_val = _safe_float(getattr(settings, "NOTIFIER_RETRY_BACKOFF_MAX_SEC", 0.0) or 0.0, 0.0)
        cap = cap_val if cap_val > 0 else None
        jitter_ratio = _safe_float(getattr(settings, "NOTIFIER_RETRY_JITTER_RATIO", 0.0) or 0.0, 0.0)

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
        envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
        retry_coro = None
        try:
            retry_coro = self._delayed_requeue(envelope, backoff)
            task = create_task_logged(retry_coro, name="notifier_delayed_requeue", log=biz)
            retry_coro = None
            self._delayed_tasks.add(task)
            task.add_done_callback(lambda t: self._delayed_tasks.discard(t))
            biz.info(
                f"ℹ️ 已安排重试：第 {attempts}/{max_attempts} 次，将在 {round(float(backoff), 2)} 秒后重入队。无需操作。",
                backoff_sec=round(float(backoff), 2),
                attempts=attempts,
                max_attempts=max_attempts,
                reason="retry_scheduled",
            )
        except (RuntimeError, ValueError) as schedule_exc:
            if retry_coro is not None:
                retry_coro.close()
            metrics.inc("notify_retry_dropped")
            try:
                await self._write_deadletter_async(
                    reason="retry_schedule_failed",
                    env=envelope,
                    exc=worker_failure_exception("retry_schedule_failed", trace_id=trace_id),
                )
            except (OSError, RuntimeError):
                biz.warn(
                    "⚠️ 安排重试失败且写死信失败：无法创建延迟重入队任务，也无法写入死信文件，任务可能丢失。建议检查事件循环状态、死信目录权限与磁盘空间。",
                    backoff_sec=round(float(backoff), 2),
                    reason="retry_schedule_failed_deadletter_write_failed",
                    错误=type(schedule_exc).__name__,
                )
                return
            biz.warn(
                "⚠️ 安排重试失败：无法创建延迟重入队任务，任务已写入死信文件。建议检查事件循环状态，修复后重放死信。",
                backoff_sec=round(float(backoff), 2),
                reason="retry_schedule_failed",
                错误=type(schedule_exc).__name__,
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
        exc = attach_worker_runtime_policy(exc, trace_id=trace_id)
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            await write_deadletter_async(reason="max_retries_exceeded", env=envelope, exc=exc)
            biz.fail(
                f"❌ 超过最大重试次数：已重试 {max_attempts} 次仍失败，任务已写入死信文件。建议排查网络/代理后重放死信。",
                stage="handler_retry",
                reason="max_retries_exceeded",
                max_attempts=max_attempts,
                **worker_runtime_policy(trace_id=trace_id),
            )
        except (OSError, RuntimeError):
            biz.warn(
                f"⚠️ 超过最大重试次数但写死信失败：已重试 {max_attempts} 次仍失败，但无法写入死信文件。建议检查死信目录权限/磁盘空间。",
                stage="handler_retry",
                reason="max_retries_exceeded_deadletter_write_failed",
                max_attempts=max_attempts,
                **worker_runtime_policy(trace_id=trace_id),
            )

    async def _handle_delivery_unknown(
        self,
        *,
        exc: Exception,
        payload: Any,
        env: Optional[TaskEnvelope],
        trace_id: str,
        kind: str,
        attempts: int,
    ) -> None:
        metrics.inc("notify_delivery_unknown")
        exc = attach_worker_runtime_policy(exc, trace_id=trace_id)
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            await write_deadletter_async(reason="delivery_unknown", env=envelope, exc=exc)
            # 用 原因= 而不是 reason=：biz.warn 会把同一 reason 30 秒内的告警节流掉，每条死信都得单独提醒去核对
            biz.warn(
                _deadletter_message(exc, _DELIVERY_UNKNOWN_MESSAGE),
                stage="handler_retry",
                原因="delivery_unknown",
                attempts=attempts,
                **worker_runtime_policy(trace_id=trace_id),
            )
        except (OSError, RuntimeError):
            biz.warn(
                "⚠️ 通知可能没送达且写死信失败：没有自动重发，也没能写入死信文件。建议：先到 TG 里核对，没收到请手动补发，并检查死信目录权限/磁盘空间。",
                stage="handler_retry",
                原因="delivery_unknown_deadletter_write_failed",
                attempts=attempts,
                **worker_runtime_policy(trace_id=trace_id),
            )

    def _deadletter_cancelled_in_flight(
        self,
        cancelled: asyncio.CancelledError,
        *,
        payload: Any,
        env: Optional[TaskEnvelope],
        trace_id: str,
        kind: str,
    ) -> None:
        """处理到一半被取消（强制停止）：说不准发没发出去，按送达不明记死信，补发前先去 TG 核对。

        前面的部分已经发出去了：只记剩下的部分；什么都没确认发出去：记整条，不然这条通知就悄悄丢了。
        同步写：已经在取消里了，再 await 可能又被打断，死信就丢了。这里不抛异常，取消由调用方原样往外抛。
        """
        note = cancelled_mid_send_error(cancelled)
        partly_sent = note is not None
        reason = "delivery_unknown" if partly_sent else "worker_cancelled_in_flight"
        metrics.inc("notify_delivery_unknown")
        exc = note or RetryableNotifyError(_CANCELLED_IN_FLIGHT_ERROR, not_delivered=False)
        attempts = self._next_attempt(env, payload)
        if self._write_deadletter_now(reason, env=env, payload=payload, trace_id=trace_id, kind=kind, attempts=attempts, exc=exc):
            message = _PARTLY_SENT_MESSAGE if partly_sent else _CANCELLED_IN_FLIGHT_MESSAGE
            log_reason = "delivery_unknown_cancelled" if partly_sent else "worker_cancelled_in_flight"
            biz.warn(message, stage="handler_cancelled", 原因=log_reason, **worker_runtime_policy(trace_id=trace_id))
            return
        biz.warn(
            "⚠️ 通知处理到一半被取消且写死信失败：说不准发没发出去，也没记下来。建议：先到 TG 里核对，没收到的请手动补发，并检查死信目录权限/磁盘空间。",
            stage="handler_cancelled",
            原因="cancelled_in_flight_deadletter_write_failed",
            **worker_runtime_policy(trace_id=trace_id),
        )

    def _write_deadletter_now(self, reason: str, *, env: Optional[TaskEnvelope], payload: Any, trace_id: str, kind: str, attempts: int, exc: Exception) -> bool:
        """同步写一条死信，返回写没写进去（写失败 write_deadletter 已经记了日志和指标）。"""
        try:
            envelope = self._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=attempts)
            return write_deadletter(reason=reason, env=envelope, exc=attach_worker_runtime_policy(exc, trace_id=trace_id))
        except (RuntimeError, ValueError, TypeError, AttributeError):
            biz.warn(
                "⚠️ 死信记录组装失败：这条通知没记下来。建议：查看 traceback 定位出错的字段，并到 TG 里核对这条通知。",
                stage="deadletter",
                原因=f"{reason}_envelope_failed",
                exc_info=True,
            )
            return False

    def _take_queued_items(self) -> list[Any]:
        """把队列里剩下的都取出来（去掉停止信号）。只在 worker 都退出后调用，不会和它们抢。"""
        items: list[Any] = []
        while True:
            try:
                item = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return items
            self._queue.task_done()
            if item is not self._sentinel:
                items.append(item)

    def deadletter_queued_after_forced_stop(self) -> int:
        """worker 都退出后队列里还剩的（强制停止时没开始处理的）：确定没发，记死信，配置页可以直接补发。返回记下了几条。

        正常停止时停止信号排在所有通知后面，这里是空的。同步写：在 stop() 收尾，worker 已经不在了。
        """
        written = failed = 0
        for item in self._take_queued_items():
            env, payload = self._unwrap_queue_item(item)
            trace_id, kind = self._resolve_worker_context(env, payload)
            attempts = env.attempts if env is not None else 0
            exc = RuntimeError(_STOPPED_QUEUED_ERROR)
            if self._write_deadletter_now("worker_stopped_queued", env=env, payload=payload, trace_id=trace_id, kind=kind, attempts=attempts, exc=exc):
                written += 1
            else:
                failed += 1
        if written:
            biz.warn(_STOPPED_QUEUED_MESSAGE, stage="worker_stop", 原因="worker_stopped_queued", 条数=written)
        if failed:
            biz.warn(
                "⚠️ 服务停止时队列里有通知写死信失败：这些没发出去，也没记下来。建议：检查死信目录权限/磁盘空间。",
                stage="worker_stop",
                原因="worker_stopped_queued_deadletter_write_failed",
                条数=failed,
            )
        return written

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
            **worker_runtime_policy(trace_id=trace_id),
        )
        biz.step(
            "重试/死信策略",
            i=2,
            total=3,
            category=category,
            attempts=attempts,
            max_attempts=max_attempts,
        )

        if not should_retry(exc):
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
        if is_delivery_unknown(exc):
            await self._handle_delivery_unknown(exc=exc, payload=payload, env=env, trace_id=trace_id, kind=kind, attempts=attempts)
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
                except asyncio.CancelledError as cancelled:
                    self._deadletter_cancelled_in_flight(cancelled, payload=payload, env=env, trace_id=trace_id, kind=kind)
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
