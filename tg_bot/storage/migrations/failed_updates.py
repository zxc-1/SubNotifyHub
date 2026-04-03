from __future__ import annotations

import sqlite3

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _migrate_failed_update_columns(conn: sqlite3.Connection) -> None:
    try:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(failed_update)").fetchall()}
        if "trace" not in cols:
            conn.execute("ALTER TABLE failed_update ADD COLUMN trace TEXT")
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ failed_update trace 列迁移已抑制：无法添加堆栈跟踪列。"
            "可能原因：列已存在或数据库被锁定。"
            "影响：失败更新记录将不包含完整堆栈信息。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        )
