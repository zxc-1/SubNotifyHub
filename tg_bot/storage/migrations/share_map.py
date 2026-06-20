from __future__ import annotations

import sqlite3

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

SHARE_MAP_COLUMN_MIGRATIONS = (
    ("ALTER TABLE share_tmdb_map ADD COLUMN season INTEGER", "season"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN share_host TEXT", "share_host"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN strength TEXT", "strength"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN confidence REAL", "confidence"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_title TEXT", "evidence_title"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_year INTEGER", "evidence_year"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN file_sig TEXT", "file_sig"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN content_hash TEXT", "content_hash"),
)

SHARE_TMDB_MAP_V2_CREATE = """
CREATE TABLE IF NOT EXISTS share_tmdb_map_v2 (
    share_code TEXT NOT NULL,
    content_hash TEXT NOT NULL DEFAULT '',
    receive_code TEXT,
    share_host TEXT,
    tmdb_id INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    title TEXT,
    year INTEGER,
    season INTEGER,
    strength TEXT,
    confidence REAL,
    evidence_title TEXT,
    evidence_year INTEGER,
    file_sig TEXT,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (share_code, content_hash)
)
"""

SHARE_TMDB_MAP_V2_COPY = """
INSERT OR REPLACE INTO share_tmdb_map_v2 (
    share_code, content_hash, receive_code, share_host, tmdb_id, media_type, title, year, season,
    strength, confidence, evidence_title, evidence_year, file_sig, updated_at
)
SELECT
    share_code,
    (CASE
        WHEN (file_sig LIKE 'v2:%:%' OR file_sig LIKE 'v3:%:%')
          AND instr(substr(file_sig, 4), ':') > 0
        THEN substr(file_sig, 4, instr(substr(file_sig, 4), ':') - 1)
        ELSE COALESCE(NULLIF(file_sig, ''), '')
    END),
    receive_code,
    COALESCE(share_host, ''),
    tmdb_id,
    media_type,
    title,
    year,
    season,
    COALESCE(strength, 'strong'),
    confidence,
    COALESCE(evidence_title, ''),
    evidence_year,
    COALESCE(file_sig, ''),
    updated_at
FROM share_tmdb_map
"""

SHARE_TMDB_MAP_V2_COPY_MINIMAL = """
INSERT OR REPLACE INTO share_tmdb_map_v2 (
    share_code, content_hash, receive_code, tmdb_id, media_type, title, year, season, updated_at
)
SELECT
    share_code,
    '',
    receive_code,
    tmdb_id,
    media_type,
    title,
    year,
    season,
    updated_at
FROM share_tmdb_map
"""

SHARE_CONTENT_HASH_BACKFILL_CURRENT = """
UPDATE share_tmdb_map
SET content_hash = substr(content_hash, 4, instr(substr(content_hash, 4), ':') - 1)
WHERE (content_hash LIKE 'v2:%:%' OR content_hash LIKE 'v3:%:%')
  AND instr(substr(content_hash, 4), ':') > 0
"""

SHARE_CONTENT_HASH_BACKFILL_FILESIG = """
UPDATE share_tmdb_map
SET content_hash = substr(file_sig, 4, instr(substr(file_sig, 4), ':') - 1)
WHERE (content_hash IS NULL OR content_hash = '' OR content_hash = file_sig)
  AND (file_sig LIKE 'v2:%:%' OR file_sig LIKE 'v3:%:%')
  AND instr(substr(file_sig, 4), ':') > 0
"""


def ensure_share_map_columns(conn: sqlite3.Connection) -> None:
    try:
        cols = _table_columns(conn, "share_tmdb_map")
        for statement, column in SHARE_MAP_COLUMN_MIGRATIONS:
            if column in cols:
                continue
            try:
                conn.execute(statement)
            except Exception:
                biz.warn_once(
                    "⚠️ 非关键异常已忽略：ℹ️ share_tmdb_map 列迁移已抑制：无法添加新列到表中。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "可能原因：列已存在或数据库被锁定。"
                    "影响：该列功能可能不可用，但不影响核心功能",
                    列名=column,
                )
    except Exception:
        biz.detail("ℹ️ share_tmdb_map 迁移已跳过：无法读取表结构信息。可能原因：表不存在或数据库文件损坏。影响：部分新功能可能不可用")


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _backfill_share_content_hash(conn: sqlite3.Connection) -> None:
    rows_updated = 0
    try:
        cursor = conn.execute(SHARE_CONTENT_HASH_BACKFILL_CURRENT)
        rows_updated += max(int(cursor.rowcount or 0), 0)
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ share_tmdb_map content_hash 回填（步骤1）已抑制：无法从旧格式提取内容哈希。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：数据格式不符合预期或表结构不兼容。"
            "影响：部分旧记录可能无法正确去重",
        )

    try:
        cursor = conn.execute(SHARE_CONTENT_HASH_BACKFILL_FILESIG)
        rows_updated += max(int(cursor.rowcount or 0), 0)
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ share_tmdb_map content_hash 回填（步骤2）已抑制：无法从 file_sig 提取内容哈希。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：file_sig 格式不符合 v2/v3 规范。"
            "影响：部分旧记录可能无法正确去重",
        )
    if rows_updated > 0:
        biz.detail(
            "ℹ️ share_tmdb_map content_hash 回填命中：已为旧记录补齐稳定内容哈希。",
            事件="share_tmdb_map_content_hash_backfilled",
            rows_updated=rows_updated,
        )


def _rebuild_share_tmdb_map_if_needed(conn: sqlite3.Connection) -> None:
    try:
        if not _share_tmdb_map_needs_rebuild(conn):
            return
        ensure_share_map_columns(conn)
        conn.execute(SHARE_TMDB_MAP_V2_CREATE)
        _copy_share_tmdb_rows(conn)
        _swap_share_tmdb_tables(conn, backup="share_tmdb_map_bak")
        biz.detail(
            "ℹ️ share_tmdb_map 表结构重建命中：旧单主键结构已收口到复合主键结构。",
            事件="share_tmdb_map_rebuilt",
            backup_table="share_tmdb_map_bak",
        )
    except Exception:
        biz.detail(
            "ℹ️ share_tmdb_map 重建已跳过：无法完成表结构升级。可能原因：数据库文件损坏或权限问题。影响：使用旧表结构，部分去重功能可能不完整",
        )


def _share_tmdb_map_needs_rebuild(conn: sqlite3.Connection) -> bool:
    cols = _table_columns(conn, "share_tmdb_map")
    if "content_hash" not in cols:
        return True
    try:
        info = conn.execute("PRAGMA table_info(share_tmdb_map)").fetchall()
        pk_cols = [row[1] for row in info if int(row[5] or 0) > 0]
        return pk_cols == ["share_code"]
    except Exception:
        biz.detail(
            "ℹ️ share_tmdb_map 主键探测失败：无法确定当前主键结构。可能原因：PRAGMA 查询失败或表结构异常。影响：将跳过表重建，可能导致去重功能不完整",
        )
        return False


def _copy_share_tmdb_rows(conn: sqlite3.Connection) -> None:
    try:
        conn.execute(SHARE_TMDB_MAP_V2_COPY)
    except sqlite3.OperationalError as exc:
        biz.detail(
            "ℹ️ share_tmdb_map 重建：完整迁移失败，尝试最小迁移。可能原因：旧表缺少某些列或数据类型不兼容。影响：部分历史数据可能丢失，但核心功能不受影响",
            错误=str(exc),
        )
        conn.execute(SHARE_TMDB_MAP_V2_COPY_MINIMAL)
        biz.detail(
            "ℹ️ share_tmdb_map 重建已降级到最小迁移：仅保留最核心字段。",
            事件="share_tmdb_map_copy_minimal_fallback_used",
            错误=str(exc),
        )


def _swap_share_tmdb_tables(conn: sqlite3.Connection, *, backup: str) -> None:
    try:
        conn.execute(f"DROP TABLE IF EXISTS {backup}")
    except Exception:
        biz.detail(
            "ℹ️ share_tmdb_map 重建：删除备份表失败。可能原因：备份表不存在或被其他进程锁定。影响：可能残留旧备份表，不影响功能",
        )

    try:
        conn.execute(f"ALTER TABLE share_tmdb_map RENAME TO {backup}")
        conn.execute("ALTER TABLE share_tmdb_map_v2 RENAME TO share_tmdb_map")
    except Exception:
        biz.detail(
            "ℹ️ share_tmdb_map 重建：表交换失败。可能原因：表被锁定或磁盘空间不足。影响：将尝试恢复原表，数据可能不完整",
        )
        _restore_share_tmdb_backup(conn, backup=backup)
        raise

    try:
        conn.execute(f"DROP TABLE IF EXISTS {backup}")
    except Exception:
        biz.detail(
            "ℹ️ share_tmdb_map 重建：清理备份表失败。可能原因：表被锁定或权限不足。影响：残留备份表占用空间，不影响功能",
        )


def _restore_share_tmdb_backup(conn: sqlite3.Connection, *, backup: str) -> None:
    try:
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='share_tmdb_map'").fetchone()
        if row:
            return
        conn.execute(f"ALTER TABLE {backup} RENAME TO share_tmdb_map")
    except Exception:
        try:
            conn.execute(f"ALTER TABLE {backup} RENAME TO share_tmdb_map")
        except Exception:
            biz.detail(
                "ℹ️ share_tmdb_map 重建：恢复失败。可能原因：备份表已损坏或被删除。影响：share_tmdb_map 表可能不可用，需要手动修复",
            )
