from __future__ import annotations

import asyncio

from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from notifier.worker_deadletter import prune_deadletter_files
from settings.runtime import get_settings

biz = get_biz_logger(__name__)


async def start(worker) -> None:
    if worker._workers:
        return
    worker._stopped = False

    with biz.entry(domain="通知Worker", action="启动", group_title="通知 Worker 启动"):
        biz.step("清理死信文件", i=1, total=3)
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
        biz.detail("Worker 配置已加载", stage="worker_start", concurrency=concurrency, max_queue=worker._queue.maxsize)

        biz.step("启动 Worker 协程", i=3, total=3)
        for i in range(concurrency):
            task = create_task_logged(
                worker._run_loop(i),
                name=f"notifier-worker-{i}",
                log=biz,
            )
            worker._workers.append(task)
        biz.ok(f"✅ Worker 启动成功：已启动 {concurrency} 个消费者协程。无需操作。")


# 停止时等队列发完的上限。和 docker-compose 的 stop_grace_period（60 秒）配套：这里 25 秒，
# 后面还有合并通知 8 秒、后台任务 25 秒，加起来不到 60 秒，不会被 SIGKILL 打断在半路
STOP_DRAIN_TIMEOUT_SEC = 25.0


async def _drain_or_cancel(worker) -> None:
    """等 worker 把队列发完；到时限还没发完就取消，正在处理的和排队的由 worker 记进死信。"""
    workers = [task for task in worker._workers if not task.done()]
    if not workers:
        return
    _done, pending = await asyncio.wait(workers, timeout=STOP_DRAIN_TIMEOUT_SEC)
    if not pending:
        return
    biz.warn(
        "⚠️ 停止时队列没在时限内发完：剩下的通知已取消并写入死信。建议：到配置页「没发出去的通知」核对后补发。",
        stage="worker_stop",
        时限秒数=STOP_DRAIN_TIMEOUT_SEC,
        剩余队列=worker._queue.qsize(),
    )
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)


async def stop(worker) -> None:
    if worker._stopped:
        return
    worker._stopped = True

    with biz.entry(domain="通知Worker", action="停止", group_title="通知 Worker 停止"):
        biz.step("发送停止信号", i=1, total=3)
        sentinel_sent = 0
        for _ in worker._workers:
            try:
                worker._queue.put_nowait(worker._sentinel)
                sentinel_sent += 1
                continue
            except asyncio.QueueFull:
                pass

            try:
                await asyncio.wait_for(worker._queue.put(worker._sentinel), timeout=1.0)
                sentinel_sent += 1
            except Exception:
                biz.warn(
                    "⚠️ Worker 停止降级：队列已满无法投递停止信号，将强制取消 Worker。建议检查队列堆积原因或提高队列容量。",
                    stage="worker_stop",
                    原因="queue_full_stop",
                )
                for task in worker._workers:
                    task.cancel()
                break

        biz.detail("已发送停止信号", stage="worker_stop", sent=sentinel_sent, total=len(worker._workers))

        biz.step("清理延迟重试任务", i=2, total=3)
        try:
            delayed_count = len(getattr(worker, "_delayed_tasks", set()))
            for task in list(getattr(worker, "_delayed_tasks", set())):
                try:
                    task.cancel()
                except (RuntimeError, ValueError):
                    pass
            if getattr(worker, "_delayed_tasks", None):
                await asyncio.gather(*list(worker._delayed_tasks), return_exceptions=True)
                worker._delayed_tasks.clear()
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
        await _drain_or_cancel(worker)
        worker_count = len(worker._workers)
        worker._workers.clear()
        # 强制取消时队列里没开始处理的通知没人消费了：记进死信，不然就悄悄丢了（正常停止时这里是空的）
        deadletter_leftover = getattr(worker, "deadletter_queued_after_forced_stop", None)
        if callable(deadletter_leftover):
            deadletter_leftover()
        biz.ok(f"✅ Worker 停止完成：已停止 {worker_count} 个 Worker 协程。无需操作。")
