from __future__ import annotations

import sqlite3
import time

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _ensure_legacy_offline_seen_index(conn: sqlite3.Connection) -> None:
    try:
        cols = _table_columns(conn, "offline_seen")
        if "ts" in cols:
            conn.execute("CREATE INDEX IF NOT EXISTS idx_offline_seen_ts ON offline_seen(ts);")
    except Exception:
        biz.detail(
            "ℹ️ 旧版 offline_seen 索引创建已跳过：无法为旧版 ts 列创建索引。可能原因：表结构已更新或列不存在。影响：不影响功能，新版使用 first_ts/last_ts 列",
        )


def _migrate_offline_seen_columns(conn: sqlite3.Connection) -> None:
    try:
        cols = _table_columns(conn, "offline_seen")
        if "first_ts" not in cols:
            conn.execute("ALTER TABLE offline_seen ADD COLUMN first_ts REAL")
        if "last_ts" not in cols:
            conn.execute("ALTER TABLE offline_seen ADD COLUMN last_ts REAL")
        if "ts" in cols:
            conn.execute("UPDATE offline_seen SET first_ts=COALESCE(first_ts, ts), last_ts=COALESCE(last_ts, ts)")
        now = float(time.time())
        conn.execute(
            "UPDATE offline_seen SET first_ts=COALESCE(first_ts, ?), last_ts=COALESCE(last_ts, ?) WHERE first_ts IS NULL OR last_ts IS NULL",
            (now, now),
        )
    except Exception:
        biz.detail(
            "ℹ️ offline_seen 迁移已跳过：无法升级时间戳列结构。可能原因：表结构不兼容或数据库被锁定。影响：离线去重功能可能使用旧的时间戳格式",
        )


def _migrate_pending_offline_dup_columns(conn: sqlite3.Connection) -> None:
    try:
        cols = _table_columns(conn, "pending_offline_dup")
        if "k" not in cols:
            conn.execute("ALTER TABLE pending_offline_dup ADD COLUMN k TEXT")
            if "key" in cols:
                conn.execute("UPDATE pending_offline_dup SET k=key WHERE k IS NULL OR k='' ")
        if "wp_path_id" not in cols:
            conn.execute("ALTER TABLE pending_offline_dup ADD COLUMN wp_path_id INTEGER")
    except Exception:
        biz.detail(
            "ℹ️ pending_offline_dup 迁移已跳过：无法添加新列。可能原因：表结构不兼容或数据库被锁定。影响：离线重复确认功能可能受限",
        )
