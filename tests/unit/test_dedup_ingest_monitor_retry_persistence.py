"""入库监控等待中的重查要跨重启：停服 / 重启后接着查，不能让还没刮削完的条目从此不再判重。

只 mock 外部边界：Emby HTTP 与 Telegram 发送（夹具复用基线测试模块）；等待时间用 monkeypatch 去掉。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import pytest

from services.dedup.services import ingest_event_retry
from services.dedup.services import ingest_monitor as ingest_monitor_module
from services.dedup.stores import config_store as config_store_module
from tests.unit import test_dedup_ingest_monitor_library_baseline as _baseline
from tests.unit.test_dedup_ingest_monitor_library_baseline import (
    SHOW_DIR,
    _emby_episode,
    _FakeEmby,
    _unscraped_episode,
    _unscraped_episode_event,
    _warnings,
)

# 夹具沿用基线测试模块的（Emby / Telegram 外部边界和生产单例的存储路径），按名字注入
emby = _baseline.emby
production_monitor = _baseline.production_monitor
telegram_sent = _baseline.telegram_sent
_fresh_warn_throttle = _baseline._fresh_warn_throttle

OLD_PATH = f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"
NEW_PATH = f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"


@pytest.fixture
def held_retries(monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    """重查一直等到测试放行（模拟 30 秒 / 2 分钟 / 10 分钟里进程被重启）。"""
    gate = asyncio.Event()

    async def _gated_backoff(_seconds: float) -> None:
        await gate.wait()

    monkeypatch.setattr(ingest_event_retry, "_backoff", _gated_backoff)
    return gate


def _instant(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _no_wait(_seconds: float) -> None:
        return None

    monkeypatch.setattr(ingest_event_retry, "_backoff", _no_wait)


async def _journal() -> dict[str, Any]:
    """磁盘上的重查记录（先等写盘完成）。"""
    if ingest_monitor_module._ingest_monitor is not None:
        await ingest_monitor_module._ingest_monitor.flush_retry_journal()
    data = await config_store_module.get_config_store().get_json(ingest_event_retry.JOURNAL_KEY)
    return dict((data or {}).get("entries") or {})


async def _restart(monkeypatch: pytest.MonkeyPatch) -> Any:
    """停服 → 丢掉进程里的单例（配置 / 日志存储还在磁盘上）→ 启动时接着重查。"""
    await ingest_monitor_module.shutdown_ingest_monitor()
    monkeypatch.setattr(ingest_monitor_module, "_ingest_monitor", None)
    _instant(monkeypatch)
    resumed = await ingest_monitor_module.resume_ingest_retries()
    return resumed


@pytest.mark.asyncio
async def test_waiting_retry_survives_restart_and_still_detects_the_duplicate(
    production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str], held_retries: asyncio.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_episode("e1-720", OLD_PATH, episode=1), _emby_episode("e1-2160", NEW_PATH, episode=1)]
    emby.detail_sequence = [[_unscraped_episode("e1-2160", NEW_PATH)]]

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    assert monitor.pending_retry_count() == 1

    assert await _restart(monkeypatch) == 1
    restarted = ingest_monitor_module.get_ingest_monitor()
    assert restarted is not monitor
    await restarted.wait_for_retries()

    logs = await restarted.get_logs()
    assert [(log.file_path, log.duplicate_of) for log in logs] == [(NEW_PATH, OLD_PATH)]
    assert len(telegram_sent) == 1
    assert await _journal() == {}


@pytest.mark.asyncio
async def test_persisted_retry_keeps_its_attempt_count(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # 已经重查过 1 次的条目，重启后只剩 2 次，不会从头再来 3 次。
    waits: list[float] = []
    second_wait = asyncio.Event()

    async def _first_wait_only(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) > 1:
            second_wait.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(ingest_event_retry, "_backoff", _first_wait_only)
    monitor = await production_monitor()
    emby.detail_items = [_unscraped_episode("e1-2160", NEW_PATH)]
    caplog.set_level(logging.WARNING)

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    await asyncio.wait_for(second_wait.wait(), timeout=2.0)
    assert len(emby.detail_calls()) == 2
    assert (await _journal())["e1-2160"]["attempt"] == 2

    await _restart(monkeypatch)
    await ingest_monitor_module.get_ingest_monitor().wait_for_retries()

    assert len(emby.detail_calls()) == 4
    records = _warnings(caplog, "入库监控跳过")
    assert len(records) == 1
    assert getattr(records[0], "kv", {}).get("已重查") == "3 次"
    assert await _journal() == {}


@pytest.mark.asyncio
async def test_resume_without_pending_retries_does_not_build_the_monitor(production_monitor: Any, emby: _FakeEmby) -> None:
    await production_monitor()
    ingest_monitor_module._ingest_monitor = None

    assert await ingest_monitor_module.resume_ingest_retries() == 0

    assert ingest_monitor_module._ingest_monitor is None
    assert emby.calls == []


@pytest.mark.asyncio
async def test_resume_drops_persisted_retries_when_monitor_was_turned_off(
    production_monitor: Any, emby: _FakeEmby, held_retries: asyncio.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    from services.dedup.models import MonitorConfig

    monitor = await production_monitor()
    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    await monitor.update_config(MonitorConfig(enabled=False, strategy="notify"))

    assert await _restart(monkeypatch) == 0

    assert len(emby.detail_calls()) == 1
    assert await _journal() == {}


@pytest.mark.asyncio
async def test_redelivered_event_replaces_the_persisted_retry(
    production_monitor: Any, emby: _FakeEmby, held_retries: asyncio.Event, monkeypatch: pytest.MonkeyPatch
) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_episode("e1-2160", NEW_PATH, episode=1)]
    emby.detail_sequence = [[_unscraped_episode("e1-2160", NEW_PATH)]]

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    assert set(await _journal()) == {"e1-2160"}
    # Emby 重推时已经刮削完：直接判重，不再留着等重查的记录。
    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    await monitor.shutdown_retries()

    assert await _journal() == {}


@pytest.mark.asyncio
async def test_persisted_retry_does_not_store_media_streams_or_unrelated_fields(production_monitor: Any, emby: _FakeEmby, held_retries: asyncio.Event) -> None:
    monitor = await production_monitor()
    event = _unscraped_episode_event("e1-2160", NEW_PATH)
    event["Item"]["MediaStreams"] = [{"Codec": "hevc", "Index": i} for i in range(50)]
    event["Server"] = {"Name": "home", "Id": "srv"}

    await monitor.on_media_added(event)
    await monitor.shutdown_retries()

    stored = (await _journal())["e1-2160"]["event"]
    assert stored["Item"]["Id"] == "e1-2160"
    assert stored["Item"]["Path"] == NEW_PATH
    assert "MediaStreams" not in stored["Item"]
    assert stored["Item"]["SeriesId"] == "series-1399"
    assert "Server" not in stored


@pytest.mark.asyncio
async def test_unreadable_journal_is_ignored_with_advice(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    await production_monitor()
    await config_store_module.get_config_store().set_raw(ingest_event_retry.JOURNAL_KEY, '{"version": 1, "entries": {"x": {"attempt": "two"}}}')
    ingest_monitor_module._ingest_monitor = None
    caplog.set_level(logging.WARNING)

    assert await ingest_monitor_module.resume_ingest_retries() == 0

    assert emby.calls == []
    records = _warnings(caplog, "重查记录")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()


def test_resume_hook_runs_after_services_start() -> None:
    from bootstrap.lifecycle_hooks import startup_hooks

    names = [hook.name for hook in startup_hooks()]
    assert names.index("services: start") < names.index("dedup_ingest_monitor: resume")


async def _disk_journal() -> dict[str, Any]:
    """不等写盘，直接读磁盘上的重查记录。"""
    data = await config_store_module.get_config_store().get_json(ingest_event_retry.JOURNAL_KEY)
    return dict((data or {}).get("entries") or {})


async def _write_journal(entries: dict[str, Any], *, version: int = 1) -> None:
    await config_store_module.get_config_store().set_json(ingest_event_retry.JOURNAL_KEY, {"version": version, "entries": entries})


def _entry(attempt: int, due_at: float, item_id: str = "e1-2160") -> dict[str, Any]:
    return {"attempt": attempt, "due_at": due_at, "event": _unscraped_episode_event(item_id, NEW_PATH)}


@pytest.mark.asyncio
@pytest.mark.parametrize(("offset", "expected"), [(45.0, 45.0), (-300.0, 0.0)])
async def test_resume_waits_only_the_remaining_time(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, offset: float, expected: float
) -> None:
    # 上次停服前第 2 次重查还剩 45 秒：接着等 45 秒，不是从头等 2 分钟；已经过点的马上查。
    await production_monitor()
    ingest_monitor_module._ingest_monitor = None
    monkeypatch.setattr(ingest_event_retry, "_now", lambda: 1_000_000.0)
    await _write_journal({"e1-2160": _entry(2, 1_000_000.0 + offset)})
    waits: list[float] = []

    async def _record_wait(seconds: float) -> None:
        waits.append(seconds)
        await asyncio.Event().wait()

    monkeypatch.setattr(ingest_event_retry, "_backoff", _record_wait)

    assert await ingest_monitor_module.resume_ingest_retries() == 1
    await asyncio.sleep(0)

    assert waits == [expected]
    await ingest_monitor_module.shutdown_ingest_monitor()


@pytest.mark.asyncio
async def test_new_event_before_resume_keeps_records_from_before_the_restart(production_monitor: Any, emby: _FakeEmby, held_retries: asyncio.Event) -> None:
    # 进程刚起来、还没接着查时先来了一条新的未刮削事件：写盘时不能把上次停服前的记录覆盖掉。
    await production_monitor()
    await _write_journal({"old-item": _entry(2, 123.0, item_id="old-item")})
    ingest_monitor_module._ingest_monitor = None
    monitor = ingest_monitor_module.get_ingest_monitor()

    await monitor.on_media_added(_unscraped_episode_event("e2", f"{SHOW_DIR}/S01E02.mkv"))
    await monitor.shutdown_retries()

    assert set(await _disk_journal()) == {"old-item", "e2"}


@pytest.mark.asyncio
async def test_record_finished_before_resume_is_not_brought_back_from_disk(production_monitor: Any, emby: _FakeEmby, held_retries: asyncio.Event) -> None:
    # 停服前在等的条目，重启后 Emby 又推了一次、这次已经刮削完：判重做完，磁盘上的旧记录不能再被合并回来。
    await production_monitor()
    await _write_journal({"e1-2160": _entry(1, 123.0)})
    emby.items = [_emby_episode("e1-2160", NEW_PATH, episode=1)]
    ingest_monitor_module._ingest_monitor = None
    monitor = ingest_monitor_module.get_ingest_monitor()

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    await monitor.shutdown_retries()

    assert await _disk_journal() == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("entries", "version"),
    [
        ({"e1": {"attempt": "two", "due_at": 1.0, "event": {"Item": {"Id": "e1"}}}}, 1),
        ({"e1": {"attempt": 4, "due_at": 1.0, "event": {"Item": {"Id": "e1"}}}}, 1),
        ({"e1": {"attempt": 0, "due_at": 1.0, "event": {"Item": {"Id": "e1"}}}}, 1),
        ({"e1": {"attempt": 1, "due_at": 1.0}}, 1),
        ({"e1": {"attempt": 1, "due_at": "soon", "event": {"Item": {"Id": "e1"}}}}, 1),
        ({"e1": {"attempt": 1, "due_at": 1.0, "event": {"Item": {"Id": "e1"}}}}, 2),
    ],
)
async def test_malformed_journal_entries_are_ignored_with_advice(
    production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture, entries: dict[str, Any], version: int
) -> None:
    await production_monitor()
    await _write_journal(entries, version=version)
    ingest_monitor_module._ingest_monitor = None
    caplog.set_level(logging.WARNING)

    assert await ingest_monitor_module.resume_ingest_retries() == 0

    assert emby.calls == []
    assert len(_warnings(caplog, "重查记录")) == 1


@pytest.mark.asyncio
async def test_finished_retries_are_removed_from_disk_once_they_are_done(production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch) -> None:
    _instant(monkeypatch)
    monitor = await production_monitor()
    emby.items = [_emby_episode("e1-2160", NEW_PATH, episode=1)]
    emby.detail_sequence = [[_unscraped_episode("e1-2160", NEW_PATH)]]

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    await monitor.wait_for_retries()

    assert await _disk_journal() == {}


@pytest.mark.asyncio
async def test_resume_hook_calls_resume(monkeypatch: pytest.MonkeyPatch) -> None:
    from bootstrap import lifecycle_hooks

    calls: list[str] = []

    async def _fake_resume() -> int:
        calls.append("resume")
        return 0

    monkeypatch.setattr(ingest_monitor_module, "resume_ingest_retries", _fake_resume)
    hook = next(hook for hook in lifecycle_hooks.startup_hooks() if hook.name == "dedup_ingest_monitor: resume")

    await hook.fn(None, None)

    assert calls == ["resume"]


@pytest.mark.asyncio
async def test_journal_write_failure_is_reported_with_advice(
    production_monitor: Any, emby: _FakeEmby, held_retries: asyncio.Event, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monitor = await production_monitor()
    store = config_store_module.get_config_store()

    async def _read_only_disk(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr(store, "set_json", _read_only_disk)
    caplog.set_level(logging.WARNING)

    await monitor.on_media_added(_unscraped_episode_event("e1-2160", NEW_PATH))
    await monitor.shutdown_retries()

    records = _warnings(caplog, "没写进磁盘")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()
