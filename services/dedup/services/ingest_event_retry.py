"""入库事件按退避重查：Emby 推 library.new 时常常还没刮削完。

单集还没有季集号、电影还没有 TMDB ID（文件名里也没有番号）时，这条事件拿不到判重键。
不直接放弃，而是按条目 ID 隔一段时间再查 Emby（30 秒 / 2 分钟 / 10 分钟）：

- 每个条目最多一个等待中的重查；Emby 重推同一条目时，新事件顶替旧的等待，不会并行两路、发两条通知；
- 等待在后台任务里进行，不占判重锁，不拖慢 webhook 和后面的入库事件；
- 同时等待的条目有上限，超出的不排队，由调用方说明原因（不无限堆积）；
- 停服时取消所有等待中的重查；注入了 :class:`RetryJournal` 时，等待中的重查（第几次、什么时候到点、
  精简过的事件）记在媒体管理的配置目录里，重启后由入库监控接着查，不会因为重启就再也不判重。
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable, Literal, Mapping, Optional

from core.logging import get_biz_logger
from core.task_registry import create_task_logged

biz = get_biz_logger(__name__)

# 第 N 次重查前等待的秒数；次数用完仍补不上，调用方才告警跳过。
RETRY_DELAYS_SECONDS: tuple[float, ...] = (30.0, 120.0, 600.0)
# 同时等待重查的条目上限：整季导入时 Emby 会连推几百条还没刮削完的事件。
MAX_PENDING_RETRIES = 500
# 等待中的重查在配置存储里的键（一个 JSON 文件）。
JOURNAL_KEY = "ingest_monitor_pending_retries"
_JOURNAL_VERSION = 1

ScheduleStatus = Literal["scheduled", "exhausted", "queue_full"]
RetryCallback = Callable[[int], Awaitable[object]]


async def _backoff(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _now() -> float:
    return time.time()


class RetryJournal:
    """等待中的重查记录：``{条目 ID: {attempt, due_at, event}}``，整份写进配置存储。

    ``record`` / ``discard`` 只改内存、合并写盘（同一时刻最多一个写盘任务，写盘期间的改动下一轮再写），
    不阻塞判重；``flush`` 等写盘完成。第一次写盘前先读回磁盘上的旧记录并合并，进程刚启动、还没接着查之前
    来的新事件不会把上次停服前的记录覆盖掉。
    """

    def __init__(self, store: Any) -> None:
        self._store = store
        self._entries: dict[str, dict[str, Any]] = {}
        self._discarded: set[str] = set()
        self._loaded = False
        self._dirty = False
        self._task: Optional[asyncio.Task[None]] = None

    async def load(self) -> dict[str, dict[str, Any]]:
        """读回磁盘上的记录（和内存里的合并）；读不出或格式不对时告警并当成没有。"""
        if not self._loaded:
            stored = await self._read()
            for item_id, entry in stored.items():
                if item_id not in self._entries and item_id not in self._discarded:
                    self._entries[item_id] = entry
            self._loaded = True
        return {item_id: dict(entry) for item_id, entry in self._entries.items()}

    def record(self, item_id: str, attempt: int, due_at: float, event: Mapping[str, Any]) -> None:
        self._entries[item_id] = {"attempt": attempt, "due_at": due_at, "event": dict(event)}
        self._discarded.discard(item_id)
        self._mark_dirty()

    def discard(self, item_id: str, *, attempt: Optional[int] = None) -> None:
        """删掉这个条目的记录；给了 ``attempt`` 时只删这一次的（重查里又安排了下一次就不删）。"""
        entry = self._entries.get(item_id)
        if entry is not None and attempt is not None and entry.get("attempt") != attempt:
            return
        if entry is not None:
            del self._entries[item_id]
        self._discarded.add(item_id)
        self._mark_dirty()

    def clear(self) -> None:
        self._discarded.update(self._entries)
        self._entries.clear()
        self._mark_dirty()

    async def flush(self) -> None:
        """等所有改动写盘（含写盘期间新来的改动）。"""
        while True:
            task = self._task
            if task is None or task.done() or task.get_loop() is not asyncio.get_running_loop():
                if not self._dirty:
                    return
                self._task = None
                self._mark_dirty()
                continue
            await asyncio.gather(task, return_exceptions=True)

    def _mark_dirty(self) -> None:
        self._dirty = True
        task = self._task
        if task is not None and not task.done() and task.get_loop() is asyncio.get_running_loop():
            return
        self._task = create_task_logged(self._write_loop(), name="dedup_ingest_monitor_retry_journal", log=biz)

    async def _write_loop(self) -> None:
        await self.load()
        while self._dirty:
            self._dirty = False
            payload = {"version": _JOURNAL_VERSION, "entries": {item_id: dict(entry) for item_id, entry in self._entries.items()}}
            try:
                await self._store.set_json(JOURNAL_KEY, payload)
            except (OSError, TypeError, ValueError) as exc:
                biz.warn(
                    "⚠️ 入库监控重查记录没写进磁盘：进程重启后这些还没刮削完的条目不会再判重。"
                    "建议：检查媒体管理的配置目录是否可写；之后可在媒体管理里跑一次重复扫描补上。",
                    等待中=len(self._entries),
                    错误=type(exc).__name__,
                    reason="ingest_monitor_retry_journal_write_failed",
                )
                return

    async def _read(self) -> dict[str, dict[str, Any]]:
        try:
            data = await self._store.get_json(JOURNAL_KEY)
        except (OSError, ValueError) as exc:
            _warn_unreadable(type(exc).__name__)
            return {}
        if not data:
            return {}
        entries = data.get("entries") if data.get("version") == _JOURNAL_VERSION else None
        valid = {str(key): value for key, value in (entries or {}).items() if _valid_entry(value)} if isinstance(entries, dict) else {}
        if not isinstance(entries, dict) or len(valid) != len(entries):
            _warn_unreadable("格式不对")
        return valid


def _valid_entry(entry: Any) -> bool:
    if not isinstance(entry, dict) or not isinstance(entry.get("event"), dict):
        return False
    attempt, due_at = entry.get("attempt"), entry.get("due_at")
    return (
        isinstance(attempt, int)
        and not isinstance(attempt, bool)
        and 1 <= attempt <= len(RETRY_DELAYS_SECONDS)
        and isinstance(due_at, (int, float))
        and not isinstance(due_at, bool)
    )


def _warn_unreadable(error: str) -> None:
    biz.warn(
        "⚠️ 入库监控的重查记录读不出来：上次停服前还在等待重查的条目不再接着查，新的入库事件照常检测。"
        "建议：在媒体管理里跑一次重复扫描补上这些条目；记录会在下次写入时被覆盖。",
        错误=error,
        reason="ingest_monitor_retry_journal_unreadable",
    )


class EventRetryQueue:
    """按条目 ID 排队的退避重查。所有方法都要在事件循环里调用。"""

    def __init__(self, journal: Optional[RetryJournal] = None) -> None:
        self._waiting: dict[str, asyncio.Task[None]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._journal = journal

    def schedule(
        self,
        item_id: str,
        attempt: int,
        run: RetryCallback,
        *,
        event: Optional[Mapping[str, Any]] = None,
        delay: Optional[float] = None,
    ) -> ScheduleStatus:
        """安排第 ``attempt`` 次重查（从 1 开始），到点后调用 ``run(attempt)``；同一条目旧的等待被顶替。

        给了 ``event`` 且注入了记录时，把这次等待记下来（重启后接着查）；``delay`` 用来接着上次停服前剩下的等待时间。
        """
        if attempt > len(RETRY_DELAYS_SECONDS):
            return "exhausted"
        self._prune()
        self.cancel(item_id)
        if len(self._waiting) >= MAX_PENDING_RETRIES:
            return "queue_full"
        delay = RETRY_DELAYS_SECONDS[attempt - 1] if delay is None else max(0.0, delay)
        if self._journal is not None and event is not None:
            self._journal.record(item_id, attempt, _now() + delay, event)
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
        if self._journal is not None:
            self._journal.discard(item_id)

    def pending_count(self) -> int:
        return sum(1 for task in self._waiting.values() if not task.done())

    async def drain(self) -> None:
        """等所有重查（含重查里再安排的下一次）跑完，记录也写进磁盘。"""
        while True:
            self._prune()
            tasks = [task for task in self._tasks if not task.done()]
            if not tasks:
                break
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._journal is not None:
            await self._journal.flush()

    async def shutdown(self) -> None:
        """停服：取消所有重查并等它们退出；记录留着，重启后接着查。"""
        self._prune()
        tasks = [task for task in self._tasks if not task.done()]
        self._waiting.clear()
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._journal is not None:
            await self._journal.flush()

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
        # 跑完（含失败）才删记录：重查进行到一半被停服取消时记录还在，重启后重跑这一次（判重和通知本身幂等）。
        if self._journal is not None:
            self._journal.discard(item_id, attempt=attempt)


__all__ = ["JOURNAL_KEY", "MAX_PENDING_RETRIES", "RETRY_DELAYS_SECONDS", "EventRetryQueue", "RetryJournal", "ScheduleStatus"]
