from __future__ import annotations

import asyncio
import inspect
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from services.dedup.models.scan import ScanOptions
from services.dedup.stores import scan_store as scan_store_module
from services.dedup.stores.scan_store import ScanResult, ScanStore, ScanSummary


def run_async(coro):
    return asyncio.run(coro)


def _columns(db_path: Path) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {str(row[1]) for row in conn.execute("PRAGMA table_info(scan_results)").fetchall()}


def _legacy_schema_sql() -> str:
    return """
        CREATE TABLE scan_results (
            task_id TEXT PRIMARY KEY,
            scan_time TEXT NOT NULL,
            options_json TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            groups_json TEXT NOT NULL,
            status TEXT NOT NULL,
            error_message TEXT
        )
    """


def test_scan_store_auto_migrates_legacy_summary_columns_and_backfills(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    options_json = json.dumps(ScanOptions(target="115").to_dict(), ensure_ascii=False)
    summary_json = json.dumps(
        ScanSummary(duplicate_groups=7, reclaimable_size=8192, duplicate_files=11).to_dict(),
        ensure_ascii=False,
    )

    with sqlite3.connect(db_path) as conn:
        conn.execute(_legacy_schema_sql())
        conn.execute(
            """
            INSERT INTO scan_results (
                task_id, scan_time, options_json, summary_json, groups_json, status, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-task",
                "2026-03-23T00:00:00+00:00",
                options_json,
                summary_json,
                "[]",
                "completed",
                "",
            ),
        )
        conn.commit()

    store = ScanStore(str(db_path))

    loaded = run_async(store.load("legacy-task"))
    stats = run_async(store.get_stats())
    cleanable = run_async(store.get_cleanable_results(min_groups=7, min_reclaimable_size=8192))

    assert loaded is not None
    assert loaded.summary.duplicate_groups == 7
    assert loaded.summary.reclaimable_size == 8192
    assert stats["total_reclaimable_size"] == 8192
    assert [entry.task_id for entry in cleanable] == ["legacy-task"]
    assert {"duplicate_groups", "reclaimable_size"}.issubset(_columns(db_path))

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT duplicate_groups, reclaimable_size FROM scan_results WHERE task_id = ?",
            ("legacy-task",),
        ).fetchone()

    assert row == (7, 8192)


def test_scan_store_schema_migration_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"

    with sqlite3.connect(db_path) as conn:
        conn.execute(_legacy_schema_sql())
        conn.commit()

    store = ScanStore(str(db_path))

    run_async(store.list_history())
    first_columns = _columns(db_path)
    run_async(store.list_history())
    second_columns = _columns(db_path)

    assert first_columns == second_columns
    assert {"duplicate_groups", "reclaimable_size"}.issubset(second_columns)


def test_scan_store_cleanup_queries_use_explicit_summary_columns() -> None:
    get_stats_src = inspect.getsource(scan_store_module.ScanStore.get_stats)
    cleanable_src = inspect.getsource(scan_store_module.ScanStore.get_cleanable_results)

    assert "json_extract(summary_json" not in get_stats_src
    assert "json_extract(summary_json" not in cleanable_src
    assert "reclaimable_size" in get_stats_src
    assert "duplicate_groups" in cleanable_src


def test_scan_store_save_persists_explicit_summary_columns(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ScanStore(str(db_path))
    result = ScanResult(
        task_id="save-task",
        scan_time="2026-03-23T00:00:00+00:00",
        options=ScanOptions(target="all"),
        summary=ScanSummary(duplicate_groups=3, reclaimable_size=4096, duplicate_files=5),
        groups=[],
        status="completed",
    )

    run_async(store.save(result))

    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT duplicate_groups, reclaimable_size FROM scan_results WHERE task_id = ?",
            ("save-task",),
        ).fetchone()

    assert row == (3, 4096)


def test_scan_store_list_history_orders_by_normalized_utc_not_lexicographic_string(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ScanStore(str(db_path))

    run_async(
        store.save(
            ScanResult(
                task_id="a-local-plus8",
                scan_time="2026-01-01T00:30:00+08:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(),
                groups=[],
                status="completed",
            )
        )
    )
    run_async(
        store.save(
            ScanResult(
                task_id="b-utc",
                scan_time="2025-12-31T17:00:00+00:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(),
                groups=[],
                status="completed",
            )
        )
    )

    entries, total = run_async(store.list_history())

    assert total == 2
    assert [entry.task_id for entry in entries] == ["b-utc", "a-local-plus8"]


def test_scan_store_get_cleanable_results_orders_by_normalized_utc_not_lexicographic_string(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ScanStore(str(db_path))

    run_async(
        store.save(
            ScanResult(
                task_id="a-local-plus8",
                scan_time="2026-01-01T00:30:00+08:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(duplicate_groups=2, reclaimable_size=1024),
                groups=[],
                status="completed",
            )
        )
    )
    run_async(
        store.save(
            ScanResult(
                task_id="b-utc",
                scan_time="2025-12-31T17:00:00+00:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(duplicate_groups=3, reclaimable_size=2048),
                groups=[],
                status="completed",
            )
        )
    )

    entries = run_async(store.get_cleanable_results(min_groups=1, min_reclaimable_size=0))

    assert [entry.task_id for entry in entries] == ["b-utc", "a-local-plus8"]


def test_scan_store_cleanup_old_records_uses_normalized_utc_cutoff(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ScanStore(str(db_path))

    run_async(
        store.save(
            ScanResult(
                task_id="old-local-plus8",
                scan_time="2026-01-01T00:30:00+08:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(),
                groups=[],
                status="completed",
            )
        )
    )
    run_async(
        store.save(
            ScanResult(
                task_id="newer-utc",
                scan_time="2025-12-31T17:00:00+00:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(),
                groups=[],
                status="completed",
            )
        )
    )

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            current = datetime(2025, 12, 31, 16, 45, tzinfo=timezone.utc)
            return current if tz is not None else current.replace(tzinfo=None)

    monkeypatch.setattr(scan_store_module, "datetime", FixedDateTime)

    deleted = run_async(store.cleanup_old_records(days=0))
    entries, total = run_async(store.list_history())

    assert deleted == 1
    assert total == 1
    assert [entry.task_id for entry in entries] == ["newer-utc"]


def test_scan_store_stats_latest_uses_normalized_utc_not_lexicographic_string(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = ScanStore(str(db_path))

    run_async(
        store.save(
            ScanResult(
                task_id="old-local-plus8",
                scan_time="2026-01-01T00:30:00+08:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(),
                groups=[],
                status="completed",
            )
        )
    )
    run_async(
        store.save(
            ScanResult(
                task_id="newer-utc",
                scan_time="2025-12-31T17:00:00+00:00",
                options=ScanOptions(target="all"),
                summary=ScanSummary(),
                groups=[],
                status="failed",
            )
        )
    )

    stats = run_async(store.get_stats())

    assert stats["latest"] == {
        "task_id": "newer-utc",
        "scan_time": "2025-12-31T17:00:00+00:00",
        "status": "failed",
    }


def test_scan_store_backfill_emits_observation(monkeypatch, tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    options_json = json.dumps(ScanOptions(target="115").to_dict(), ensure_ascii=False)
    summary_json = json.dumps(
        ScanSummary(duplicate_groups=2, reclaimable_size=2048, duplicate_files=4).to_dict(),
        ensure_ascii=False,
    )

    with sqlite3.connect(db_path) as conn:
        conn.execute(_legacy_schema_sql())
        conn.execute(
            """
            INSERT INTO scan_results (
                task_id, scan_time, options_json, summary_json, groups_json, status, error_message
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-observe",
                "2026-03-24T00:00:00+00:00",
                options_json,
                summary_json,
                "[]",
                "completed",
                "",
            ),
        )
        conn.commit()

    events = []

    def _fake_detail(msg, *args, **kwargs):
        events.append({"msg": msg, "args": args, "kwargs": kwargs})

    monkeypatch.setattr(scan_store_module.biz, "detail", _fake_detail)

    store = ScanStore(str(db_path))
    loaded = run_async(store.load("legacy-observe"))

    assert loaded is not None
    assert loaded.summary.duplicate_groups == 2
    assert loaded.summary.reclaimable_size == 2048
    assert any(item["kwargs"].get("事件") == "scan_results_summary_columns_backfilled" and item["kwargs"].get("rows_updated", 0) >= 1 for item in events)
