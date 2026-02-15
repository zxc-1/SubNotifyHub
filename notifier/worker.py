from __future__ import annotations

import asyncio
import time
from typing import Any, List, Optional

from core.logging import get_biz_logger, get_kind, get_trace_id, set_kind, set_trace_id
from core.task_registry import create_task_logged
from notifier.dedup_key import compute_enqueue_dedup
from notifier.models import NotificationContent
from notifier.worker_deadletter import prune_deadletter_files, write_deadletter_async
from notifier.worker_retry import compute_backoff_seconds, get_retry_after_seconds
from notifier.worker_types import Handler, TaskEnvelope
from ports.worker import EnqueueResult, EnqueueStatus
from settings.runtime import get_settings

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

        with biz.entry(domain="Notifier", action="启动", group_title="Worker 启动"):
            biz.step("清理死信文件", i=1, total=3)
            # Best-effort: prune dead-letter files on startup (retention/cap).
            try:
                await asyncio.to_thread(prune_deadletter_files)
                biz.ok("死信文件清理完成")
            except (OSError, RuntimeError) as e:
                biz.warning("死信文件清理失败（已忽略）", stage="worker_start", err=type(e).__name__, reason=str(e)[:100])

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
            biz.ok(f"已启动 {concurrency} 个 Worker")

    async def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True

        with biz.entry(domain="Notifier", action="停止", group_title="Worker 停止"):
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
                    biz.warning("队列已满，强制取消 Worker", stage="worker_stop", reason="queue_full_stop")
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
                    biz.ok(f"已清理 {delayed_count} 个延迟任务")
            except (RuntimeError, ValueError) as e:
                biz.warning("清理延迟任务失败", stage="worker_stop", err=type(e).__name__, reason=str(e)[:100])

            biz.step("等待 Worker 退出", i=3, total=3)
            await asyncio.gather(*self._workers, return_exceptions=True)
            worker_count = len(self._workers)
            self._workers.clear()
            biz.ok(f"已停止 {worker_count} 个 Worker")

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

    async def enqueue(self, payload: Any) -> EnqueueResult:
        if self._stopped:
            biz.warning("通知 worker 已停止，丢弃任务", stage="enqueue", reason="stopped")
            return EnqueueResult.fail(status=EnqueueStatus.STOPPED, reason="stopped")

        t0 = time.monotonic()

        # Preserve request/task context so that user-triggered flows stay green and grep-able.
        tid, k = self._inherit_context(payload)
        with biz.entry(
            domain="Notifier",
            action="入队",
            group_title="通知入队",
            task_kind=str(k or ""),
            trace_id=str(tid or ""),
        ):
            biz.step("构建入队任务", i=1, total=4)
            if isinstance(payload, dict):
                # Backward compatible: keep keys on dict so downstream code can still read them.
                payload.setdefault("_trace_id", tid)
                payload.setdefault("_kind", k)

            env = TaskEnvelope(payload=payload, trace_id=tid, kind=k, created_at=t0)
            biz.step("计算 dedup 签名", i=2, total=4)

            # 2nd-layer dedup: within TTL, same (event + media signature) only enqueue once.
            # This is defense-in-depth for multi-source duplicates and noisy retries.
            key = ""
            media_sig = ""
            event = ""
            try:
                key, event, media_sig = compute_enqueue_dedup(
                    payload,
                    episode_strategy=str(get_settings().EPISODE_DEDUP_STRATEGY or "default"),
                )
            except (ValueError, TypeError, AttributeError, KeyError):
                biz.detail(
                    f"构建入队去重键失败 - payload类型={type(payload).__name__}。"
                    "可能原因：payload 格式异常或缺少必要字段。"
                    "影响：任务将继续入队但可能产生重复通知"
                )

            # Attach for better deadletter/debug/replay.
            env.dedup_key = str(key or "")
            env.media_sig = str(media_sig or "")
            env.event = str(event or "")
            biz.step(
                "入队去重检查",
                i=3,
                total=4,
                dedup_key=str(key or ""),
                event=str(event or ""),
                media_sig=str(media_sig or ""),
            )

            # Emit the computed signature for observability (stdout).
            try:
                if key and isinstance(payload, NotificationContent):
                    first = (str(getattr(payload, "text", "") or "").splitlines()[0] if getattr(payload, "text", None) else "").strip()
                    if len(first) > 120:
                        first = first[:120] + "…"
                    biz.detail("dedup_key 已构建", kind=k, event=event, media_sig=media_sig, key=key, first=first)
            except (AttributeError, TypeError, IndexError):
                pass

            biz.step("写入队列", i=4, total=4)
            # IMPORTANT: do NOT mark dedup before enqueue succeeds.
            # We use an inflight guard so concurrent requests won't enqueue duplicates
            # even before the post-enqueue mark happens.
            if key:
                try:
                    async with self._enqueue_inflight_lock:
                        if key in self._enqueue_inflight or self._enqueue_deduper.is_duplicate(key):
                            metrics.inc("enqueue_duplicate_dropped")
                            try:
                                first = ""
                                if isinstance(payload, NotificationContent):
                                    first = (str(getattr(payload, "text", "") or "").splitlines()[0] if getattr(payload, "text", None) else "").strip()
                                    if len(first) > 120:
                                        first = first[:120] + "…"
                                biz.detail("重复任务已丢弃", key=key, event=event, media_sig=media_sig, first=first)
                            except (AttributeError, TypeError, IndexError):
                                biz.detail("重复任务已丢弃", key=key)
                            return EnqueueResult.ok_result(status=EnqueueStatus.DUPLICATE, reason="duplicate")
                        self._enqueue_inflight.add(key)
                except (RuntimeError, ValueError):
                    pass

            async def _finalize_dedup(success: bool) -> None:
                if not key:
                    return
                try:
                    async with self._enqueue_inflight_lock:
                        self._enqueue_inflight.discard(key)
                        if success:
                            self._enqueue_deduper.mark(key)
                except (RuntimeError, ValueError):
                    pass

            success = False
            try:
                # 1) fast-path: try non-blocking put
                try:
                    self._queue.put_nowait(env)
                    env.enqueued_at = time.monotonic()
                    try:
                        metrics.observe("enqueue_put_ms", (env.enqueued_at - env.created_at) * 1000.0)
                    except (ValueError, TypeError):
                        pass
                    metrics.inc("enqueue_success")
                    biz.ok("入队成功", queue_size=f"{self._queue.qsize()}/{self._queue.maxsize}")
                    success = True
                    return EnqueueResult.ok_result(status=EnqueueStatus.OK)
                except asyncio.QueueFull:
                    metrics.inc("enqueue_full")

                # 2) queue is full: block with timeout (so we don't silently drop)
                timeout = float(get_settings().NOTIFIER_ENQUEUE_TIMEOUT or 0)
                if timeout <= 0:
                    # Explicitly configured to not wait -> still write dead-letter.
                    await write_deadletter_async(reason="queue_full_no_wait", env=env)
                    metrics.inc("enqueue_dropped")
                    biz.fail(
                        "队列已满且不等待，已写入死信",
                        stage="enqueue",
                        queue_size=self._queue.qsize(),
                        max_queue=self._queue.maxsize,
                        timeout_sec=0,
                        reason="queue_full_no_wait",
                    )
                    success = False
                    return EnqueueResult.fail(status=EnqueueStatus.QUEUE_FULL, reason="queue_full_no_wait")

                try:
                    await asyncio.wait_for(self._queue.put(env), timeout=timeout)
                    env.enqueued_at = time.monotonic()
                    try:
                        metrics.observe("enqueue_put_ms", (env.enqueued_at - env.created_at) * 1000.0)
                    except (ValueError, TypeError):
                        pass
                    metrics.inc("enqueue_success")
                    biz.warning("等待后入队成功", queue_size=f"{self._queue.qsize()}/{self._queue.maxsize}", waited_sec=timeout)
                    success = True
                    return EnqueueResult.ok_result(status=EnqueueStatus.OK, reason="enqueued_after_wait")
                except Exception:
                    # Still full after waiting: write dead-letter so operators can see what got dropped.
                    await write_deadletter_async(reason="queue_full_timeout", env=env)
                    metrics.inc("enqueue_dropped")
                    biz.fail(
                        f"队列已满，等待 {timeout:.1f}s 仍无法入队，已写入死信",
                        stage="enqueue",
                        queue_size=self._queue.qsize(),
                        max_queue=self._queue.maxsize,
                        waited_sec=timeout,
                        reason="queue_full_timeout",
                    )
                    success = False
                    return EnqueueResult.fail(status=EnqueueStatus.QUEUE_FULL, reason="queue_full_timeout")
            finally:
                await _finalize_dedup(success=success)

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
                        "队列已满，重试任务丢弃",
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
            biz.fail("延迟重入队失败", stage="retry_requeue", err=type(e).__name__, exc_info=True)
            metrics.inc("notify_retry_dropped")

    # ---------------------- 内部循环 ----------------------

    async def _run_loop(self, worker_id: int) -> None:
        biz.ok(f"Worker #{worker_id} 启动")
        while True:
            item = await self._queue.get()
            biz.detail(
                "ℹ️ 队列出队：从通知队列中取出一个待处理任务。说明：Worker 正在消费队列中的任务",
                queue_size=f"{self._queue.qsize()}/{self._queue.maxsize}",
            )
            # 更新队列长度指标
            try:
                metrics.set_gauge("queue_length", float(self.queue_size))
            except (ValueError, TypeError):
                # 防御性：metrics 出问题不影响主流程
                pass

            try:
                # 哨兵对象：优雅退出信号
                if item is self._sentinel:
                    self._queue.task_done()
                    break

                # Unwrap envelope (preferred) or fallback to legacy payloads.
                env: Optional[TaskEnvelope] = None
                payload: Any = item
                if isinstance(item, TaskEnvelope):
                    env = item
                    payload = env.payload

                # Queue latency metrics (best-effort)
                try:
                    now = time.monotonic()
                    if env is not None:
                        if env.enqueued_at:
                            metrics.observe("queue_wait_ms", (now - env.enqueued_at) * 1000.0)
                        if env.created_at:
                            metrics.observe("queue_total_delay_ms", (now - env.created_at) * 1000.0)
                except (ValueError, TypeError, AttributeError):
                    biz.detail(
                        f"记录队列延迟指标失败 - env类型={type(env).__name__}。可能原因：时间戳字段缺失或格式异常。影响：监控指标可能不准确，但不影响任务处理"
                    )

                _tid = env.trace_id if env else ""
                _k = env.kind if env else ""
                if not _tid or not _k:
                    # Legacy fallback: dict may carry keys
                    if isinstance(payload, dict):
                        _tid = _tid or str(payload.get("_trace_id") or "")
                        _k = _k or str(payload.get("_kind") or "")

                with set_trace_id(_tid), set_kind(_k):
                    with biz.entry(
                        domain="Notifier",
                        action="任务处理",
                        group_title="通知任务处理",
                        worker=worker_id,
                        kind=str(_k or ""),
                        trace_id=str(_tid or ""),
                    ):
                        biz.step("执行 handler", i=1, total=3)
                        _h0 = time.monotonic()
                        try:
                            await self._handler(payload)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            # Retry policy (by error type):
                            # - network: retry with exponential backoff
                            # - others (data/parse/unknown/...): no retry, write dead-letter
                            cat = categorize_exc(exc)
                            max_attempts = get_settings().NOTIFIER_MAX_RETRY
                            base_backoff = get_settings().NOTIFIER_RETRY_BACKOFF_BASE

                            attempts = 1
                            # Prefer envelope attempts counter; fall back to dict field.
                            try:
                                if env is not None:
                                    env.attempts += 1
                                    attempts = env.attempts
                                elif isinstance(payload, dict):
                                    attempts = int(payload.get("__attempts", 0)) + 1
                                    payload["__attempts"] = attempts
                            except (ValueError, TypeError, AttributeError):
                                pass

                            biz.fail("handler 异常", exc=exc, category=cat, attempts=attempts, max_attempts=max_attempts)

                            biz.step(
                                "重试/死信策略",
                                i=2,
                                total=3,
                                category=cat,
                                attempts=attempts,
                                max_attempts=max_attempts,
                            )

                            # Non-network errors are considered non-retryable -> dead-letter.
                            if cat != "network":
                                try:
                                    if env is None:
                                        env = TaskEnvelope(payload=payload, trace_id=_tid, kind=_k, attempts=attempts)
                                    await write_deadletter_async(reason="handler_non_retryable", env=env, exc=exc)
                                    biz.warning("不重试：已写入死信", reason="handler_non_retryable", category=cat)
                                except (OSError, RuntimeError):
                                    biz.warning("不重试：写死信失败", reason="handler_non_retryable", category=cat)
                                metrics.inc("notify_failed_permanent")

                            elif attempts <= max_attempts:
                                # 指数退避：base, 2*base, 4*base... + cap + jitter + Retry-After
                                s = get_settings()
                                cap_val = float(getattr(s, "NOTIFIER_RETRY_BACKOFF_MAX_SEC", 0.0) or 0.0)
                                cap = cap_val if cap_val > 0 else None
                                jitter_ratio = float(getattr(s, "NOTIFIER_RETRY_JITTER_RATIO", 0.0) or 0.0)

                                retry_after = get_retry_after_seconds(exc)
                                if cap is not None and retry_after is not None:
                                    retry_after = min(float(retry_after), float(cap))

                                backoff = compute_backoff_seconds(
                                    attempts=attempts,
                                    base_backoff=float(base_backoff),
                                    cap=cap,
                                    jitter_ratio=jitter_ratio,
                                    retry_after=retry_after,
                                )
                                metrics.inc("notify_retry_scheduled")
                                # 不在 worker 内 sleep，改为延迟再入队，避免占用 worker。
                                try:
                                    if env is None:
                                        env = TaskEnvelope(payload=payload, trace_id=_tid, kind=_k, attempts=attempts)
                                    task = create_task_logged(self._delayed_requeue(env, backoff), name="notifier_delayed_requeue", log=biz)
                                    self._delayed_tasks.add(task)
                                    task.add_done_callback(lambda t: self._delayed_tasks.discard(t))
                                    biz.warning(
                                        f"已安排第 {attempts}/{max_attempts} 次重试",
                                        backoff_sec=round(float(backoff), 2),
                                    )
                                except (RuntimeError, ValueError):
                                    metrics.inc("notify_retry_dropped")
                                    biz.warning("安排重试失败", backoff_sec=round(float(backoff), 2))

                            else:
                                # 达到最大重试次数，记为永久失败
                                metrics.inc("notify_failed_permanent")
                                try:
                                    if env is None:
                                        env = TaskEnvelope(payload=payload, trace_id=_tid, kind=_k, attempts=attempts)
                                    await write_deadletter_async(reason="max_retries_exceeded", env=env, exc=exc)
                                    biz.fail(
                                        f"超过最大重试次数 ({max_attempts})：已写入死信",
                                        stage="handler_retry",
                                        reason="max_retries_exceeded",
                                        max_attempts=max_attempts,
                                    )
                                except (OSError, RuntimeError):
                                    biz.warning(
                                        f"超过最大重试次数 ({max_attempts})：写死信失败",
                                        stage="handler_retry",
                                        reason="max_retries_exceeded",
                                        max_attempts=max_attempts,
                                    )
                        else:
                            # success
                            try:
                                metrics.observe("notify_handle_ms", (time.monotonic() - _h0) * 1000.0)
                            except (ValueError, TypeError):
                                pass
                            biz.ok("handler 成功")
                            metrics.inc("notify_success")

                        biz.step("结束", i=3, total=3)
            finally:
                # 对正常任务做 task_done；哨兵在收到时已经提前 task_done+break
                if item is not self._sentinel:
                    self._queue.task_done()
        biz.ok(f"Worker #{worker_id} 退出")
