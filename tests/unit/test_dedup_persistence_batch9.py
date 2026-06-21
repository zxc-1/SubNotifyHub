# -*- coding: utf-8 -*-
"""Batch 9 / H1b 持久化回归测试。

覆盖三件事:
- ``ConfigStore.get_json`` / ``set_json`` 类型化 KV 接口 round-trip。
- ``DedupScheduler`` 走 ConfigStore 时, ``update_config`` / ``get_config`` /
  ``get_status`` 在新实例上能恢复出上一次的状态。
- ``IngestMonitor`` 走同一份 ConfigStore 时, ``update_config`` 也能 round-trip
  (修复 Batch 5 / H1a 之前 ``ConfigStore.get/set`` 不存在导致的静默 fallback)。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from services.dedup.models import MonitorConfig
from services.dedup.services.ingest_monitor import IngestMonitor
from services.dedup.services.scheduler import (
    DedupScheduler,
    ScheduleConfig,
)
from services.dedup.stores.config_store import ConfigStore


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_config_store_get_json_round_trip(tmp_path: Path) -> None:
    """``set_json`` / ``get_json`` 应该能 round-trip 任意 dict。"""

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        await store.set_json("k", {"a": 1, "b": "x", "c": [1, 2]})
        got = await store.get_json("k")
        assert got == {"a": 1, "b": "x", "c": [1, 2]}

    _run(_go())


def test_config_store_get_json_missing_returns_none(tmp_path: Path) -> None:
    """读不存在的 key 应该返回 None, 不抛异常。"""

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        assert await store.get_json("nope") is None

    _run(_go())


def test_config_store_get_json_malformed_returns_none(tmp_path: Path) -> None:
    """KV 文件里非 JSON / 非 dict 的内容应该当作 None 处理, 让上层走默认值。"""

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        # 直接写一个非 JSON 的 raw 串
        await store.set_raw("bad", "not-json{{")
        assert await store.get_json("bad") is None
        # 再写一个合法 JSON 但顶层不是 dict
        await store.set_raw("list", "[1, 2, 3]")
        assert await store.get_json("list") is None

    _run(_go())


def test_scheduler_persists_config_across_instances(tmp_path: Path) -> None:
    """``DedupScheduler.update_config`` 落到 ConfigStore 后, 新实例能读回同一份配置。"""

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))

        first = DedupScheduler(config_store=store)
        cfg = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression="*/5 * * * *",
            interval_hours=24,
            scan_target="emby",
            use_incremental=False,
            auto_clean=True,
            clean_mode="move",
            notify_on_complete=False,
        )
        ok = await first.update_config(cfg)
        assert ok is True
        await asyncio.sleep(0)
        await first.stop()

        # 新实例 + 同一份 store, 模拟进程重启
        second = DedupScheduler(config_store=store)
        loaded = await second.get_config()
        assert loaded.enabled is True
        assert loaded.schedule_type == "cron"
        assert loaded.cron_expression == "*/5 * * * *"
        assert loaded.scan_target == "emby"
        assert loaded.auto_clean is True
        assert loaded.clean_mode == "move"

        status = await second.get_status()
        # ``enabled`` 镜像在 status 上, 跟 update_config 同步
        assert status.enabled is True

    _run(_go())


def test_scheduler_invalid_config_does_not_persist(tmp_path: Path) -> None:
    """无效 cron 表达式应该被 ``update_config`` 拒绝且不写盘。"""

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))
        scheduler = DedupScheduler(config_store=store)

        bad = ScheduleConfig(
            enabled=True,
            schedule_type="cron",
            cron_expression="not-a-valid-cron",
        )
        assert await scheduler.update_config(bad) is False

        # ConfigStore 中不应有新的 schedule_state 这个 KV 文件
        assert await store.get_json("schedule_state") is None

    _run(_go())


def test_ingest_monitor_persists_config_across_instances(tmp_path: Path) -> None:
    """修复 Batch 5 / H1a 隐藏 bug 的 round-trip 回归。

    之前 IngestMonitor 调用 ``ConfigStore.get`` / ``set``, 但 ConfigStore 没有
    这两个方法 → ``AttributeError`` 被 ``suppress`` 吞掉, 实际无持久化。
    Batch 9 把 IngestMonitor 切到 ``get_json`` / ``set_json``, 这个测试确保
    现在确实能 round-trip。
    """

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))

        first = IngestMonitor(config_store=store)
        new_cfg = MonitorConfig(
            enabled=True,
            strategy="merge",
            score_threshold=0.85,
        )
        await first.update_config(new_cfg)

        # 新实例 + 同一份 store
        second = IngestMonitor(config_store=store)
        loaded = await second.get_config()
        assert loaded.enabled is True
        assert loaded.strategy == "merge"
        assert loaded.score_threshold == 0.85

    _run(_go())


def test_ingest_monitor_on_media_added_loads_persisted_config_before_gate(tmp_path: Path) -> None:
    """Webhook processing must honor persisted monitor_config after restart.

    A fresh IngestMonitor starts with default enabled=False. If on_media_added()
    checks that default before loading ConfigStore, enabled monitoring silently
    skips events until an API read happens to call get_config().
    """

    async def _go() -> None:
        store = ConfigStore(storage_path=str(tmp_path / "cfg.json"))

        first = IngestMonitor(config_store=store)
        await first.update_config(MonitorConfig(enabled=True, strategy="notify"))

        second = IngestMonitor(config_store=store)
        match = await second.on_media_added(
            {
                "Item": {
                    "Id": "emby-1",
                    "Name": "Persisted Config Movie",
                    "Path": "/library/persisted/config.mkv",
                    "Size": 100,
                    "ProviderIds": {"Tmdb": "tt-persisted-config"},
                }
            }
        )

        assert match is None
        assert "tt-persisted-config" in second._known_files

    _run(_go())
