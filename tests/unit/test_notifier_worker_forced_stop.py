"""通知 worker 被强制停止时，正在处理的和还在队列里的通知都要记进死信，不能悄悄丢掉。

强制停止：stop() 放不进停止信号（队列满）时直接取消 worker；进程退出时事件循环也会取消还在跑的任务。
- 正在处理的：说不准发没发出去，按送达不明记（配置页补发前先确认）；前面的部分已经发出去了只记剩下的（见 test_notify_partial_delivery）。
- 还在队列里、没开始处理的：确定没发，可以直接补发。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from domain.models import NotificationContent


@pytest.fixture
def dl_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    from settings.runtime import reload_settings

    path = tmp_path / "deadletter"
    for key, value in {
        "NOTIFIER_DEADLETTER_DIR": str(path),
        # 配置页「已处理」记在 KV（SQLite）里：每个测试用自己的库
        "TG_BOT_DB_PATH": str(tmp_path / "tg_bot.db"),
        "NOTIFIER_WORKER_CONCURRENCY": "1",
        "NOTIFIER_MAX_QUEUE_SIZE": "10",
        "NOTIFIER_ENQUEUE_TIMEOUT": "0",
        "NOTIFIER_MAX_RETRY": "2",
        "NOTIFIER_RETRY_BACKOFF_BASE": "0.01",
        "NOTIFIER_RETRY_BACKOFF_MAX_SEC": "0.02",
        "NOTIFIER_RETRY_JITTER_RATIO": "0",
    }.items():
        monkeypatch.setenv(key, value)
    reload_settings()
    return path


def _deadletters(dl_dir: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for p in sorted(dl_dir.glob("*.jsonl")) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


class _HangingHandler:
    """第一条一直等着（被取消时正在处理）；release 之后照常返回。记下处理过的文字。"""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.handled: list[str] = []

    async def __call__(self, payload: NotificationContent) -> None:
        self.handled.append(payload.text or "")
        self.started.set()
        await self.release.wait()


def _content(index: int) -> NotificationContent:
    return NotificationContent(text=f"📺 第 {index} 条通知", display_title=f"第 {index} 条")


@pytest.mark.asyncio
async def test_a_notification_cancelled_while_being_handled_is_kept_as_maybe_delivered(dl_dir: Path) -> None:
    from notifier.worker import NotificationWorker
    from services.deadletter.usecases import list_deadletters

    handler = _HangingHandler()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    assert (await worker.enqueue(_content(1))).ok is True
    await asyncio.wait_for(handler.started.wait(), timeout=2)

    for task in worker._workers:
        task.cancel()
    await asyncio.wait_for(asyncio.gather(*worker._workers, return_exceptions=True), timeout=5)

    assert all(task.cancelled() for task in worker._workers), "取消要原样往外抛，worker 任务应以取消结束"
    [record] = _deadletters(dl_dir)
    assert record["reason"] == "worker_cancelled_in_flight"
    assert record["attempts"] == 1, "第一次处理就被取消"
    # 什么都没确认发出去：留整条，不是「只发出去一部分」
    assert "partial_sent" not in record
    assert record["payload"]["text"] == "📺 第 1 条通知"
    assert "被取消" in record["error"]
    [item] = list_deadletters()["items"]
    assert item["maybe_delivered"] is True, "说不准发没发出去：补发前要先去 TG 核对"
    assert item["replay"] == "content"


@pytest.mark.asyncio
async def test_a_forced_stop_keeps_the_notifications_still_waiting_in_the_queue(dl_dir: Path) -> None:
    from notifier.worker import NotificationWorker
    from services.deadletter.usecases import list_deadletters

    handler = _HangingHandler()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    assert (await worker.enqueue(_content(0))).ok is True
    await asyncio.wait_for(handler.started.wait(), timeout=2)
    # 队列上限 10：再放 10 条就满了，stop() 放不进停止信号，只能强制取消 worker
    for index in range(1, 11):
        assert (await worker.enqueue(_content(index))).ok is True

    await asyncio.wait_for(worker.stop(), timeout=10)

    assert handler.handled == ["📺 第 0 条通知"]
    records = _deadletters(dl_dir)
    by_reason: dict[str, list[str]] = {}
    for record in records:
        by_reason.setdefault(record["reason"], []).append(record["payload"]["text"])
    assert by_reason == {
        "worker_cancelled_in_flight": ["📺 第 0 条通知"],
        "worker_stopped_queued": [f"📺 第 {index} 条通知" for index in range(1, 11)],
    }
    items = {item["title"]: item for item in list_deadletters()["items"]}
    assert items["第 0 条"]["maybe_delivered"] is True
    assert all(items[f"第 {index} 条"]["maybe_delivered"] is False for index in range(1, 11)), "还在队列里的确定没发，可以直接补发"
    assert all(items[f"第 {index} 条"]["replay"] == "content" for index in range(1, 11))


@pytest.mark.asyncio
async def test_queued_notifications_are_recorded_without_counting_an_attempt(dl_dir: Path) -> None:
    # 还没开始处理：attempts 不加 1，返回记下了几条
    from notifier.worker import NotificationWorker

    worker = NotificationWorker(handler=_HangingHandler())
    for index in range(1, 4):
        assert (await worker.enqueue(_content(index))).ok is True
        # 并发多于 1 时，强制取消前可能已经放进去几个停止信号：它们不是通知，不能记成死信
        worker._queue.put_nowait(worker._sentinel)

    assert worker.deadletter_queued_after_forced_stop() == 3

    records = _deadletters(dl_dir)
    assert [r["payload"]["text"] for r in records] == [f"📺 第 {index} 条通知" for index in range(1, 4)]
    assert {r["reason"] for r in records} == {"worker_stopped_queued"}
    assert {r["attempts"] for r in records} == {0}
    assert all("确定没发出去" in r["error"] for r in records)
    assert worker.queue_size == 0


@pytest.mark.asyncio
async def test_a_normal_stop_still_sends_everything_already_queued(dl_dir: Path) -> None:
    # 对照：放得进停止信号时 stop() 会等队列里的都处理完，不写死信
    from notifier.worker import NotificationWorker

    handler = _HangingHandler()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    assert (await worker.enqueue(_content(0))).ok is True
    await asyncio.wait_for(handler.started.wait(), timeout=2)
    for index in range(1, 3):
        assert (await worker.enqueue(_content(index))).ok is True

    stopping = asyncio.create_task(worker.stop())
    await asyncio.sleep(0.05)
    handler.release.set()
    await asyncio.wait_for(stopping, timeout=5)

    assert handler.handled == ["📺 第 0 条通知", "📺 第 1 条通知", "📺 第 2 条通知"]
    assert _deadletters(dl_dir) == []


@pytest.fixture
def unwritable_dl_dir(dl_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    # 死信目录是个普通文件：mkdir 失败，write_deadletter 记日志、返回 False
    from settings.runtime import reload_settings

    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(blocker))
    reload_settings()
    return blocker


def _messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records]


@pytest.mark.asyncio
async def test_a_cancelled_notification_whose_deadletter_could_not_be_written_says_so(unwritable_dl_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    from notifier.worker import NotificationWorker

    handler = _HangingHandler()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    assert (await worker.enqueue(_content(1))).ok is True
    await asyncio.wait_for(handler.started.wait(), timeout=2)

    for task in worker._workers:
        task.cancel()
    await asyncio.wait_for(asyncio.gather(*worker._workers, return_exceptions=True), timeout=5)

    messages = _messages(caplog)
    assert any("处理到一半被取消且写死信失败" in m for m in messages)
    assert not any("已写入死信文件" in m for m in messages), "没写进去就不能说已写入"


@pytest.mark.asyncio
async def test_a_forced_stop_whose_deadletters_could_not_be_written_says_so(unwritable_dl_dir: Path, caplog: pytest.LogCaptureFixture) -> None:
    from notifier.worker import NotificationWorker

    handler = _HangingHandler()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    assert (await worker.enqueue(_content(0))).ok is True
    await asyncio.wait_for(handler.started.wait(), timeout=2)
    for index in range(1, 11):
        assert (await worker.enqueue(_content(index))).ok is True

    await asyncio.wait_for(worker.stop(), timeout=10)

    messages = _messages(caplog)
    assert any("处理到一半被取消且写死信失败" in m for m in messages), "正在处理的那条"
    assert any("队列里有通知写死信失败" in m for m in messages), "还在队列里的那 10 条"
    assert not any("已写入死信文件" in m for m in messages), "没写进去就不能说已写入"
    assert worker.deadletter_queued_after_forced_stop() == 0, "队列已经清空：再调一次什么都不剩"


@pytest.mark.asyncio
async def test_stop_gives_up_draining_after_the_time_limit_and_keeps_the_rest(dl_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 正常停止会等队列发完，以前没有上限：卡住或队列很长时 Docker 到点 SIGKILL，剩下的既没发也没进死信。
    # 现在排空有时限（和 docker-compose 的 stop_grace_period 配套），到点取消，交给上面那套死信。
    import notifier.worker_lifecycle as lifecycle
    from notifier.worker import NotificationWorker

    monkeypatch.setattr(lifecycle, "STOP_DRAIN_TIMEOUT_SEC", 0.2)
    handler = _HangingHandler()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    for index in range(3):
        assert (await worker.enqueue(_content(index))).ok is True
    await asyncio.wait_for(handler.started.wait(), timeout=2)

    await asyncio.wait_for(worker.stop(), timeout=5)

    assert all(task.done() for task in worker._workers)
    by_reason: dict[str, list[str]] = {}
    for record in _deadletters(dl_dir):
        by_reason.setdefault(record["reason"], []).append(record["payload"]["text"])
    assert by_reason == {
        "worker_cancelled_in_flight": ["📺 第 0 条通知"],
        "worker_stopped_queued": ["📺 第 1 条通知", "📺 第 2 条通知"],
    }


@pytest.mark.asyncio
async def test_stop_still_waits_for_a_queue_that_drains_within_the_limit(dl_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import notifier.worker_lifecycle as lifecycle
    from notifier.worker import NotificationWorker

    warned: list[str] = []
    monkeypatch.setattr(lifecycle.biz, "warn", lambda message, **_fields: warned.append(message))
    handler = _HangingHandler()
    handler.release.set()
    worker = NotificationWorker(handler=handler)
    await worker.start()
    for index in range(3):
        assert (await worker.enqueue(_content(index))).ok is True

    await asyncio.wait_for(worker.stop(), timeout=5)

    assert handler.handled == [f"📺 第 {index} 条通知" for index in range(3)]
    assert _deadletters(dl_dir) == []
    assert warned == []
