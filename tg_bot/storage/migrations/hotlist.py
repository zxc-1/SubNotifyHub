from __future__ import annotations

import sqlite3

from core.logging import get_biz_logger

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
