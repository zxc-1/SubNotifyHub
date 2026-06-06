# -*- coding: utf-8 -*-
"""IngestMonitor 与 :class:`MonitorLogStore` 持久化集成测试 (Batch 5 / H1c)。

回归覆盖之前 ``_logs`` / ``_known_files`` 仅存内存导致:
- 进程重启后历史 ``MonitorLog`` 丢失;
- 已入库的旧文件因 ``known_files`` 清空被重复识别为"新增", 触发误报。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict

from services.dedup.models import MediaFile, MonitorConfig, MonitorLog
from services.dedup.services.ingest_monitor import IngestMonitor
from services.dedup.stores.monitor_log_store import MonitorLogStore


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _make_event(
    item_id: str,
    name: str,
    *,
    path: str = "/library/movies/x.mkv",
    tmdb: str = "tt-x",
    size: int = 100,
) -> Dict[str, Any]:
    """Emby webhook minimal event payload."""
    return {
        "Item": {
            "Id": item_id,
            "Name": name,
            "Path": path,
            "Size": size,
            "ProviderIds": {"Tmdb": tmdb},
        }
    }


def test_logs_persist_across_monitor_instances(tmp_path: Path) -> None:
    """第一个 IngestMonitor 写入的 ``MonitorLog`` 在新实例上仍可读到。

    模拟进程重启: 同一份 :class:`MonitorLogStore` 注入两个 :class:`IngestMonitor`,
    第二实例从 store 暖启动后, ``get_logs`` 必须返回第一实例产生的检测日志。
    """
    db = str(tmp_path / "monitor.db")
    store = MonitorLogStore(db_path=db)

    async def _go() -> None:
        first = IngestMonitor(log_store=store)
        first._config = MonitorConfig(enabled=True, strategy="notify")

        # 第一次入库: 没有重复, 仅记入 known_files
        await first.on_media_added(_make_event("id1", "MovieA", tmdb="tt-aaa"))
        # 同 tmdb 第二次入库: 触发重复检测 → 记入 _logs
        await first.on_media_added(_make_event("id2", "MovieA-2", path="/library/movies/x2.mkv", tmdb="tt-aaa"))

        # 模拟进程重启: 全新 IngestMonitor 实例, 仍指向同一 store
        second = IngestMonitor(log_store=store)
        logs = await second.get_logs(limit=10)
        assert len(logs) >= 1, "Expected detection log to persist across instances"
        assert any(log.media_id == "TT-AAA" or log.media_id == "tt-aaa" for log in logs), (
            f"Expected log for media_id tt-aaa, got media_ids={[log.media_id for log in logs]}"
        )

    _run(_go())


def test_known_files_persist_across_monitor_instances(tmp_path: Path) -> None:
    """已入库的旧文件在新实例上仍能命中 ``known_files`` 缓存,
    避免被误判为"新增"。"""

    db = str(tmp_path / "monitor.db")
    store = MonitorLogStore(db_path=db)

    async def _go() -> None:
        first = IngestMonitor(log_store=store)
        first._config = MonitorConfig(enabled=True, strategy="notify")

        await first.on_media_added(_make_event("id1", "MovieB", tmdb="tt-bbb"))

        second = IngestMonitor(log_store=store)
        # 触发暖启动, 让 _ensure_loaded 把 known_files 拉到内存
        await second.get_logs()
        assert "tt-bbb" in second._known_files, f"Expected tt-bbb to be hydrated from store, got {list(second._known_files.keys())}"

    _run(_go())


def test_no_log_store_falls_back_to_memory_only(tmp_path: Path) -> None:
    """未注入 ``log_store`` 时 IngestMonitor 退化为纯内存模式,
    保留旧版行为不抛异常。"""

    async def _go() -> None:
        monitor = IngestMonitor()  # no log_store
        monitor._config = MonitorConfig(enabled=True, strategy="notify")

        await monitor.on_media_added(_make_event("id1", "MovieC", tmdb="tt-ccc"))
        await monitor.on_media_added(_make_event("id2", "MovieC-2", path="/p/x2.mkv", tmdb="tt-ccc"))

        logs = await monitor.get_logs()
        assert len(logs) == 1
        assert "tt-ccc" in monitor._known_files

    _run(_go())


def test_log_action_updates_persist_to_store(tmp_path: Path) -> None:
    """``merge_versions`` / ``keep_new`` 等单条操作必须把 ``log.result`` 同步落库。

    跨实例读回应能看到更新后的状态。
    """
    db = str(tmp_path / "monitor.db")
    store = MonitorLogStore(db_path=db)

    async def _go() -> None:
        first = IngestMonitor(log_store=store)
        first._config = MonitorConfig(enabled=True, strategy="notify")

        await first.on_media_added(_make_event("id1", "MovieD", tmdb="tt-ddd"))
        await first.on_media_added(_make_event("id2", "MovieD-2", path="/p/x2.mkv", tmdb="tt-ddd"))

        logs = await first.get_logs()
        assert logs, "Expected detection log"
        log_id = logs[0].log_id

        result = await first.merge_versions(log_id)
        assert result.success is True
        assert result.new_status == "merged"

        # 新实例: result 必须是 merged 而不是 detected
        second = IngestMonitor(log_store=store)
        got = await second.get_log_by_id(log_id)
        assert got is not None
        assert got.result == "merged"
        assert got.action_taken == "merge_versions"

    _run(_go())


def test_clear_logs_async_clears_store(tmp_path: Path) -> None:
    """``clear_logs_async`` 必须同时清空内存 + store, 之后新实例读回为空。"""

    db = str(tmp_path / "monitor.db")
    store = MonitorLogStore(db_path=db)

    async def _go() -> None:
        first = IngestMonitor(log_store=store)
        first._config = MonitorConfig(enabled=True, strategy="notify")

        await first.on_media_added(_make_event("id1", "MovieE", tmdb="tt-eee"))
        await first.on_media_added(_make_event("id2", "MovieE-2", path="/p/x2.mkv", tmdb="tt-eee"))
        assert await first.get_logs(), "Should have logs before clear"

        await first.clear_logs_async()

        second = IngestMonitor(log_store=store)
        assert (await second.get_logs()) == []

    _run(_go())


def test_load_from_store_is_idempotent(tmp_path: Path) -> None:
    """重复调用 ``_ensure_loaded`` 不应重复读 store, 也不应破坏内存数据。"""

    db = str(tmp_path / "monitor.db")
    store = MonitorLogStore(db_path=db)

    async def _go() -> None:
        seed = IngestMonitor(log_store=store)
        seed._config = MonitorConfig(enabled=True, strategy="notify")
        await seed.on_media_added(_make_event("id1", "MovieF", tmdb="tt-fff"))
        await seed.on_media_added(_make_event("id2", "MovieF-2", path="/p/x2.mkv", tmdb="tt-fff"))

        new = IngestMonitor(log_store=store)
        await new._ensure_loaded()
        first_count = len(new._logs)
        first_known = dict(new._known_files)

        # 第二次调用: idempotent, 不该再次膨胀 _logs
        await new._ensure_loaded()
        assert len(new._logs) == first_count
        assert new._known_files == first_known

    _run(_go())


class _FlakyMonitorLogStore:
    def __init__(
        self,
        *,
        logs: list[MonitorLog],
        files: list[MediaFile],
        fail_logs_once: bool = False,
        fail_known_once: bool = False,
    ) -> None:
        self.logs = logs
        self.files = files
        self.fail_logs_once = fail_logs_once
        self.fail_known_once = fail_known_once

    async def list_logs(self, *, limit: int = 1000) -> list[MonitorLog]:
        if self.fail_logs_once:
            self.fail_logs_once = False
            raise RuntimeError("logs temporarily unavailable")
        return self.logs[:limit]

    async def list_known_files(self) -> list[MediaFile]:
        if self.fail_known_once:
            self.fail_known_once = False
            raise RuntimeError("known files temporarily unavailable")
        return list(self.files)


def test_ensure_loaded_retries_after_initial_list_logs_failure() -> None:
    async def _go() -> None:
        store = _FlakyMonitorLogStore(
            logs=[
                MonitorLog(
                    log_id="log-retry",
                    file_path="/library/retry.mkv",
                    file_name="retry.mkv",
                    media_id="tt-retry",
                )
            ],
            files=[
                MediaFile(
                    file_id="file-retry",
                    path="/library/retry.mkv",
                    name="retry.mkv",
                    size=100,
                    media_id="tt-retry",
                )
            ],
            fail_logs_once=True,
        )
        monitor = IngestMonitor(log_store=store)

        await monitor._ensure_loaded()
        assert monitor._loaded_from_store is False
        assert monitor._logs == []
        assert monitor._known_files == {}

        await monitor._ensure_loaded()
        assert monitor._loaded_from_store is True
        assert [log.log_id for log in monitor._logs] == ["log-retry"]
        assert set(monitor._known_files) == {"tt-retry"}

    _run(_go())


def test_ensure_loaded_retries_after_initial_list_known_files_failure() -> None:
    async def _go() -> None:
        store = _FlakyMonitorLogStore(
            logs=[
                MonitorLog(
                    log_id="log-known-retry",
                    file_path="/library/known-retry.mkv",
                    file_name="known-retry.mkv",
                    media_id="tt-known-retry",
                )
            ],
            files=[
                MediaFile(
                    file_id="file-known-retry",
                    path="/library/known-retry.mkv",
                    name="known-retry.mkv",
                    size=100,
                    media_id="tt-known-retry",
                )
            ],
            fail_known_once=True,
        )
        monitor = IngestMonitor(log_store=store)

        await monitor._ensure_loaded()
        assert monitor._loaded_from_store is False
        assert monitor._logs == []
        assert monitor._known_files == {}

        await monitor._ensure_loaded()
        assert monitor._loaded_from_store is True
        assert [log.log_id for log in monitor._logs] == ["log-known-retry"]
        assert set(monitor._known_files) == {"tt-known-retry"}

    _run(_go())
