from __future__ import annotations

import sqlite3

from core.logging import get_biz_logger
from douban_hotlist.builtins import get_builtin_title
from douban_hotlist.utils import canonical_list_url, extract_list_key

biz = get_biz_logger(__name__)

HOTLIST_AUTO_STATE_BACKFILL = """
INSERT OR IGNORE INTO douban_hotlist_auto_state_v2(
    list_key, subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts
)
SELECT list_key, subject_id, '', last_try_ts, attempt_count, last_ok, last_reason, NULL
FROM douban_hotlist_auto_state
"""


def _migrate_hotlist_auto_state(conn: sqlite3.Connection) -> None:
    try:
        row = conn.execute("SELECT COUNT(1) FROM douban_hotlist_auto_state_v2").fetchone()
        v2_count = int(row[0] or 0) if row else 0
        if v2_count != 0:
            return
        row_v1 = conn.execute("SELECT COUNT(1) FROM douban_hotlist_auto_state").fetchone()
        v1_count = int(row_v1[0] or 0) if row_v1 else 0
        if v1_count > 0:
            conn.execute(HOTLIST_AUTO_STATE_BACKFILL)
    except Exception:
        biz.warn_once(
            "⚠️ 数据库迁移已忽略异常：auto_state_v2 回填失败（不影响启动，但可能影响自动订阅重试状态）。建议：如频繁出现请检查数据库是否被锁定/磁盘权限。",
            key="db_schema:migrate_auto_state_v2",
            exc_info=True,
        )


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1", (table,)).fetchone()
    return bool(row)


def _legacy_key_pairs(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    if not _table_exists(conn, "douban_hotlist_subscription"):
        return []
    rows = conn.execute("SELECT DISTINCT list_key FROM douban_hotlist_subscription").fetchall()
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows or []:
        old_key = str((row or [""])[0] or "").strip()
        new_key = extract_list_key(old_key)
        if not old_key or not new_key or old_key == new_key:
            continue
        pair = (old_key, new_key)
        if pair not in seen:
            seen.add(pair)
            pairs.append(pair)
    return pairs


def _move_subscription_key(conn: sqlite3.Connection, old_key: str, new_key: str) -> None:
    canonical_url = canonical_list_url(new_key)
    rows = conn.execute(
        """
        SELECT chat_id, list_url, mode, filters_json, created_ts, updated_ts
        FROM douban_hotlist_subscription
        WHERE list_key=?
        """,
        (old_key,),
    ).fetchall()
    for row in rows or []:
        chat_id = int(row[0] or 0)
        existing = conn.execute(
            "SELECT 1 FROM douban_hotlist_subscription WHERE chat_id=? AND list_key=? LIMIT 1",
            (chat_id, new_key),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO douban_hotlist_subscription(chat_id, list_key, list_url, mode, filters_json, created_ts, updated_ts)
                VALUES(?,?,?,?,?,?,?)
                """,
                (chat_id, new_key, canonical_url, row[2], row[3], row[4], row[5]),
            )
        else:
            conn.execute(
                """
                UPDATE douban_hotlist_subscription
                SET list_url=?, updated_ts=MAX(COALESCE(updated_ts, 0), COALESCE(?, 0))
                WHERE chat_id=? AND list_key=?
                """,
                (canonical_url, row[5], chat_id, new_key),
            )
    conn.execute("DELETE FROM douban_hotlist_subscription WHERE list_key=?", (old_key,))


def _move_snapshot_key(conn: sqlite3.Connection, old_key: str, new_key: str) -> None:
    if not _table_exists(conn, "douban_hotlist_snapshot"):
        return
    row = conn.execute(
        """
        SELECT list_title, last_success_ts, last_items_json, last_hash, last_error_ts, last_error_reason, last_error_detail
        FROM douban_hotlist_snapshot WHERE list_key=? LIMIT 1
        """,
        (old_key,),
    ).fetchone()
    if not row:
        return
    title = str(row[0] or "").strip()
    builtin_title = get_builtin_title(new_key)
    if builtin_title and (not title or title.startswith("Douban Hotlist ")):
        title = builtin_title
    existing = conn.execute("SELECT 1 FROM douban_hotlist_snapshot WHERE list_key=? LIMIT 1", (new_key,)).fetchone()
    if not existing:
        conn.execute(
            """
            INSERT INTO douban_hotlist_snapshot(
                list_key, list_title, last_success_ts, last_items_json, last_hash,
                last_error_ts, last_error_reason, last_error_detail
            )
            VALUES(?,?,?,?,?,?,?,?)
            """,
            (new_key, title, row[1], row[2], row[3], row[4], row[5], row[6]),
        )
    elif title:
        conn.execute(
            """
            UPDATE douban_hotlist_snapshot
            SET list_title=CASE
                WHEN list_title IS NULL OR list_title='' OR list_title LIKE 'Douban Hotlist %' THEN ?
                ELSE list_title
            END
            WHERE list_key=?
            """,
            (title, new_key),
        )
    conn.execute("DELETE FROM douban_hotlist_snapshot WHERE list_key=?", (old_key,))


def _move_pair_table_key(conn: sqlite3.Connection, table: str, old_key: str, new_key: str, columns: str) -> None:
    if not _table_exists(conn, table):
        return
    select_cols = columns.split(", ")
    placeholders = ",".join(["?"] * len(select_cols))
    rows = conn.execute(f"SELECT {columns} FROM {table} WHERE list_key=?", (old_key,)).fetchall()
    for row in rows or []:
        values = list(row)
        values[select_cols.index("list_key")] = new_key
        conn.execute(f"INSERT OR IGNORE INTO {table}({columns}) VALUES({placeholders})", tuple(values))
    conn.execute(f"DELETE FROM {table} WHERE list_key=?", (old_key,))


def _migrate_hotlist_list_keys(conn: sqlite3.Connection) -> None:
    try:
        for old_key, new_key in _legacy_key_pairs(conn):
            _move_subscription_key(conn, old_key, new_key)
            _move_snapshot_key(conn, old_key, new_key)
            _move_pair_table_key(conn, "douban_hotlist_seen", old_key, new_key, "chat_id, list_key, subject_id, first_seen_ts, source")
            _move_pair_table_key(conn, "douban_hotlist_ignore", old_key, new_key, "chat_id, list_key, subject_id, created_ts")
            _move_pair_table_key(
                conn,
                "douban_hotlist_auto_state_v2",
                old_key,
                new_key,
                "list_key, subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts",
            )
            _move_pair_table_key(conn, "douban_hotlist_auto_state", old_key, new_key, "list_key, subject_id, last_try_ts, attempt_count, last_ok, last_reason")
    except Exception:
        biz.warn_once(
            "⚠️ 数据库迁移已忽略异常：热榜 URL list_key 归一化失败。建议：检查 douban_hotlist_* 表数据。",
            key="db_schema:migrate_hotlist_list_keys",
            exc_info=True,
        )
