# -*- coding: utf-8 -*-
""":class:`MonitorLogStore` 单元测试 (Batch 5 / H1c)。

覆盖:
- ``add_log`` UPSERT 语义;
- ``update_log`` 不存在返回 False;
- ``list_logs`` 时间倒序 + 过滤;
- ``set_known_file`` / ``get_known_file`` / ``list_known_files`` round-trip;
- ``clear_logs`` / ``clear_known_files`` 干净清空;
- ``prune_old`` 仅删过期记录;
- 多次 ``__init__`` 后 schema 幂等。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services.dedup.models import MediaFile, MonitorLog
from services.dedup.stores.monitor_log_store import (
    LOG_RETENTION_DAYS,
    MonitorLogStore,
)


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _make_log(
    log_id: str = "log-1",
    *,
    timestamp: str = "2025-01-01T00:00:00+00:00",
    file_path: str = "/movies/a.mkv",
    file_name: str = "a.mkv",
    media_id: str = "tt1",
    duplicate_of: str = "/movies/b.mkv",
    new_score: float = 0.8,
    existing_score: float = 0.6,
    action_taken: str = "",
    result: str = "detected",
) -> MonitorLog:
    return MonitorLog(
        log_id=log_id,
        timestamp=timestamp,
        file_path=file_path,
        file_name=file_name,
        media_id=media_id,
        duplicate_of=duplicate_of,
        new_score=new_score,
        existing_score=existing_score,
        action_taken=action_taken or None,
        result=result,  # type: ignore[arg-type]
    )


def test_add_log_then_get_log_round_trip(tmp_path: Path) -> None:
    """新增日志后能精确读回; 字段全部 round-trip。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    log = _make_log()
    _run(store.add_log(log))

    got = _run(store.get_log("log-1"))
    assert got is not None
    assert got.log_id == "log-1"
    assert got.file_path == "/movies/a.mkv"
    assert got.media_id == "tt1"
    assert got.new_score == pytest.approx(0.8)
    assert got.existing_score == pytest.approx(0.6)
    assert got.result == "detected"


def test_add_log_is_upsert(tmp_path: Path) -> None:
    """同一 log_id 二次 add_log 应该覆盖, 不抛 IntegrityError。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    _run(store.add_log(_make_log(result="detected")))
    _run(store.add_log(_make_log(result="merged", action_taken="merge_versions")))

    got = _run(store.get_log("log-1"))
    assert got is not None
    assert got.result == "merged"
    assert got.action_taken == "merge_versions"


def test_update_log_returns_false_for_missing(tmp_path: Path) -> None:
    """update_log 不存在的 log_id 应返回 False, 不抛异常。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    ok = _run(store.update_log(_make_log(log_id="missing")))
    assert ok is False


def test_list_logs_returns_timestamp_desc(tmp_path: Path) -> None:
    """list_logs 默认按 timestamp DESC; limit 生效。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    _run(store.add_log(_make_log("a", timestamp="2025-01-01T00:00:00+00:00")))
    _run(store.add_log(_make_log("b", timestamp="2025-02-01T00:00:00+00:00")))
    _run(store.add_log(_make_log("c", timestamp="2025-03-01T00:00:00+00:00")))

    logs = _run(store.list_logs(limit=10))
    assert [log.log_id for log in logs] == ["c", "b", "a"]

    limited = _run(store.list_logs(limit=2))
    assert [log.log_id for log in limited] == ["c", "b"]


def test_list_logs_orders_mixed_offsets_by_normalized_utc(tmp_path: Path) -> None:
    """混合 ISO offset 时应按 UTC 时间倒序, 不能按 timestamp 字符串倒序。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    _run(store.add_log(_make_log("utc-earlier", timestamp="2026-01-01T00:30:00+00:00")))
    _run(store.add_log(_make_log("offset-later", timestamp="2025-12-31T20:00:00-05:00")))

    logs = _run(store.list_logs(limit=10))

    assert [log.log_id for log in logs] == ["offset-later", "utc-earlier"]


def test_list_logs_filters_by_result(tmp_path: Path) -> None:
    """``result_filter`` 应限制返回的 result 值集合。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    _run(store.add_log(_make_log("a", result="detected")))
    _run(store.add_log(_make_log("b", result="merged")))
    _run(store.add_log(_make_log("c", result="ignored")))

    pending = _run(store.list_logs(result_filter=["detected", "pending"]))
    assert [log.log_id for log in pending] == ["a"]


def test_clear_logs_returns_deleted_count(tmp_path: Path) -> None:
    """clear_logs 清空表并返回删除行数。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    _run(store.add_log(_make_log("a")))
    _run(store.add_log(_make_log("b")))

    deleted = _run(store.clear_logs())
    assert deleted == 2
    assert _run(store.list_logs()) == []


def test_known_file_round_trip(tmp_path: Path) -> None:
    """set_known_file / get_known_file / list_known_files 一致。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    file = MediaFile(
        file_id="fid-1",
        path="/lib/foo.mkv",
        name="foo.mkv",
        size=42,
        media_id="tt-foo",
    )
    _run(store.set_known_file(file))

    got = _run(store.get_known_file("tt-foo"))
    assert got is not None
    assert got.file_id == "fid-1"
    assert got.size == 42

    files = _run(store.list_known_files())
    assert len(files) == 1
    assert files[0].media_id == "tt-foo"


def test_set_known_file_skips_when_media_id_blank(tmp_path: Path) -> None:
    """没有 media_id 的文件直接跳过, 不污染 known_files 表。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    file = MediaFile(file_id="fid-2", path="/x.mkv", name="x.mkv", size=10, media_id=None)
    _run(store.set_known_file(file))
    assert _run(store.list_known_files()) == []


def test_clear_known_files(tmp_path: Path) -> None:
    """clear_known_files 清空表并返回行数。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    _run(store.set_known_file(MediaFile(file_id="f1", path="/a", name="a", size=1, media_id="m1")))
    _run(store.set_known_file(MediaFile(file_id="f2", path="/b", name="b", size=2, media_id="m2")))
    deleted = _run(store.clear_known_files())
    assert deleted == 2
    assert _run(store.list_known_files()) == []


def test_prune_old_removes_only_expired(tmp_path: Path) -> None:
    """prune_old 仅删除 timestamp 早于 cutoff 的日志。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    fresh_ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    old_ts = (datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=LOG_RETENTION_DAYS + 5)).isoformat()

    _run(store.add_log(_make_log("fresh", timestamp=fresh_ts)))
    _run(store.add_log(_make_log("stale", timestamp=old_ts)))

    deleted = _run(store.prune_old(days=LOG_RETENTION_DAYS))
    assert deleted == 1
    remaining = _run(store.list_logs())
    assert [log.log_id for log in remaining] == ["fresh"]


def test_prune_old_compares_mixed_offsets_by_normalized_utc(tmp_path: Path) -> None:
    """保留策略应比较 UTC 时间, 不能按 ISO 字符串误删带 offset 的新日志。"""
    store = MonitorLogStore(db_path=str(tmp_path / "monitor.db"))
    cutoff = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=LOG_RETENTION_DAYS)
    should_keep_ts = (cutoff + timedelta(minutes=30)).astimezone(timezone(timedelta(hours=-5))).isoformat()
    should_prune_ts = (cutoff - timedelta(hours=1)).isoformat()

    _run(store.add_log(_make_log("keep-offset", timestamp=should_keep_ts)))
    _run(store.add_log(_make_log("prune-utc", timestamp=should_prune_ts)))

    deleted = _run(store.prune_old(days=LOG_RETENTION_DAYS))

    remaining = _run(store.list_logs())
    assert deleted == 1
    assert [log.log_id for log in remaining] == ["keep-offset"]


def test_schema_init_is_idempotent(tmp_path: Path) -> None:
    """重复初始化 / 多 store 实例不应抛 schema 错误。"""
    db = str(tmp_path / "monitor.db")
    a = MonitorLogStore(db_path=db)
    b = MonitorLogStore(db_path=db)
    _run(a.add_log(_make_log("a")))
    _run(b.add_log(_make_log("b")))

    logs = _run(a.list_logs())
    assert {log.log_id for log in logs} == {"a", "b"}
