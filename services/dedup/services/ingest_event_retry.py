"""入库事件按退避重查：Emby 推 library.new 时常常还没刮削完。

单集还没有季集号、电影还没有 TMDB ID（文件名里也没有番号）时，这条事件拿不到判重键。
不直接放弃，而是按条目 ID 隔一段时间再查 Emby（30 秒 / 2 分钟 / 10 分钟）：

- 每个条目最多一个等待中的重查；Emby 重推同一条目时，新事件顶替旧的等待，不会并行两路、发两条通知；
- 等待在后台任务里进行，不占判重锁，不拖慢 webhook 和后面的入库事件；
- 同时等待的条目有上限，超出的不排队，由调用方说明原因（不无限堆积）；
- 停服时取消所有等待中的重查。
"""

from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Literal

from core.logging import get_biz_logger
from core.task_registry import create_task_logged

biz = get_biz_logger(__name__)

# 第 N 次重查前等待的秒数；次数用完仍补不上，调用方才告警跳过。
RETRY_DELAYS_SECONDS: tuple[float, ...] = (30.0, 120.0, 600.0)
# 同时等待重查的条目上限：整季导入时 Emby 会连推几百条还没刮削完的事件。
MAX_PENDING_RETRIES = 500

ScheduleStatus = Literal["scheduled", "exhausted", "queue_full"]
RetryCallback = Callable[[int], Awaitable[object]]


async def _backoff(seconds: float) -> None:
    await asyncio.sleep(seconds)


class EventRetryQueue:
    """按条目 ID 排队的退避重查。所有方法都要在事件循环里调用。"""

    def __init__(self) -> None:
        self._waiting: dict[str, asyncio.Task[None]] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def schedule(self, item_id: str, attempt: int, run: RetryCallback) -> ScheduleStatus:
        """安排第 ``attempt`` 次重查（从 1 开始），到点后调用 ``run(attempt)``；同一条目旧的等待被顶替。"""
        if attempt > len(RETRY_DELAYS_SECONDS):
            return "exhausted"
        self._prune()
        self.cancel(item_id)
        if len(self._waiting) >= MAX_PENDING_RETRIES:
            return "queue_full"
        delay = RETRY_DELAYS_SECONDS[attempt - 1]
        task = create_task_logged(self._wait_then_run(item_id, delay, attempt, run), name="dedup_ingest_monitor_retry", log=biz)
        self._waiting[item_id] = task
        self._tasks.add(task)
        task.add_done_callback(self._forget)
        return "scheduled"

    def cancel(self, item_id: str) -> None:
        """取消这个条目还在等待的重查；已经开始重查的不受影响（它会自己收尾）。"""
        task = self._waiting.pop(item_id, None)
        if task is not None and not task.done():
            task.cancel()

    def pending_count(self) -> int:
        return sum(1 for task in self._waiting.values() if not task.done())

    async def drain(self) -> None:
        """等所有重查（含重查里再安排的下一次）跑完。"""
        while True:
            self._prune()
            tasks = [task for task in self._tasks if not task.done()]
            if not tasks:
                return
            await asyncio.gather(*tasks, return_exceptions=True)

    async def shutdown(self) -> None:
        """停服：取消所有重查并等它们退出。"""
        self._prune()
        tasks = [task for task in self._tasks if not task.done()]
        self._waiting.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def _prune(self) -> None:
        # 单例会跨事件循环复用（测试 / worker 重启）：别的循环里的任务已经跑不了，直接丢掉。
        loop = asyncio.get_running_loop()
        self._tasks = {task for task in self._tasks if not task.done() and task.get_loop() is loop}
        self._waiting = {key: task for key, task in self._waiting.items() if task in self._tasks}

    def _forget(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        for key in [key for key, waiting in self._waiting.items() if waiting is task]:
            del self._waiting[key]

    async def _wait_then_run(self, item_id: str, delay: float, attempt: int, run: RetryCallback) -> None:
        await _backoff(delay)
        # 开始重查后不再算「等待中」：之后同一条目的新事件另起一路，不会取消正在进行的判重。
        if self._waiting.get(item_id) is asyncio.current_task():
            del self._waiting[item_id]
        try:
            await run(attempt)
        except Exception as exc:
            biz.warn(
                "⚠️ 入库监控重查失败：这条入库事件没做重复检测，普通入库通知不受影响。"
                "建议：查看错误详情，检查媒体管理的监控日志库是否可读写；之后可在媒体管理里跑一次重复扫描补上这一条。",
                条目ID=item_id,
                第几次重查=attempt,
                错误=type(exc).__name__,
                exc_info=True,
            )


__all__ = ["MAX_PENDING_RETRIES", "RETRY_DELAYS_SECONDS", "EventRetryQueue", "ScheduleStatus"]
