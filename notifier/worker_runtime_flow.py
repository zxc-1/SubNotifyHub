from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger
from notifier.worker_failure_policy import attach_worker_runtime_policy

biz = get_biz_logger(__name__)


async def load_next_envelope(worker, worker_id: int) -> Any:
    del worker_id
    return await worker._queue.get()


async def process_envelope(worker, item: Any, *, worker_id: int) -> bool:
    return await worker._process_queue_item(worker_id, item)


async def handle_retry_or_deadletter(worker, item: Any, *, worker_id: int, exc: Exception) -> None:
    env, payload = worker._unwrap_queue_item(item)
    trace_id, kind = worker._resolve_worker_context(env, payload)
    biz.fail(
        "❌ Worker 主循环发生未预期异常：将转入统一 retry/deadletter 补偿流程。建议检查 handler/队列状态与异常堆栈。",
        worker=worker_id,
        item_type=type(item).__name__,
        reason="worker_loop_unexpected",
        exc=exc,
    )
    try:
        await worker._handle_handler_failure(exc, payload=payload, env=env, trace_id=trace_id, kind=kind)
    except Exception as recovery_exc:
        biz.fail(
            "❌ Worker 异常补偿失败：统一 retry/deadletter 处理也发生异常，正在降级写入死信文件。",
            worker=worker_id,
            reason="worker_loop_unexpected_recovery_failed",
            exc=recovery_exc,
        )
        envelope = worker._ensure_task_envelope(env, payload, trace_id=trace_id, kind=kind, attempts=worker._next_attempt(env, payload))
        await worker._write_deadletter_async(reason="worker_loop_unexpected", env=envelope, exc=attach_worker_runtime_policy(exc, trace_id=trace_id))


async def acknowledge_envelope(worker, item: Any) -> None:
    del item
    worker._queue.task_done()


async def run_loop(worker, worker_id: int) -> None:
    biz.ok(f"✅ Worker 启动：Worker #{worker_id} 已开始消费通知队列。无需操作。")
    while True:
        item = await worker.load_next_envelope(worker_id)
        worker._on_queue_dequeued()
        should_stop = False
        try:
            should_stop = await worker.process_envelope(item, worker_id=worker_id)
        except worker._cancelled_error():
            raise
        except Exception as exc:
            await worker.handle_retry_or_deadletter(item, worker_id=worker_id, exc=exc)
        finally:
            await worker.acknowledge_envelope(item)
        if should_stop:
            break
    biz.ok(f"✅ Worker 退出：Worker #{worker_id} 已停止消费并退出。无需操作。")
