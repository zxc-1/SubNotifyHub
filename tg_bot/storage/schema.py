"""SQLite schema & migrations for tg_bot.

P1-4 refactor: extracted from tg_bot/storage.py.
"""

from __future__ import annotations

import sqlite3
import time

from core.logging import get_biz_logger

from . import db as _db
from .db import _release_conn
from .migrations import MIGRATION_REGISTRY

biz = get_biz_logger(__name__)

_MIGRATION_REGISTRY = MIGRATION_REGISTRY

CORE_TABLE_STATEMENTS = (
    """
    CREATE TABLE IF NOT EXISTS share_tmdb_map (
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
    """,
    """
    CREATE TABLE IF NOT EXISTS pending_choice (
        token TEXT PRIMARY KEY,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        share_url TEXT NOT NULL,
        share_host TEXT,
        share_code TEXT,
        receive_code TEXT,
        season INTEGER,
        evidence_title TEXT,
        evidence_year INTEGER,
        evidence_media_type TEXT,
        file_sig TEXT,
        candidates_json TEXT NOT NULL,
        created_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pending_rule_input (
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        owner_chat_id INTEGER NOT NULL,
        list_key TEXT NOT NULL,
        list_url TEXT,
        chat_type TEXT,
        message_id INTEGER NOT NULL,
        panel_token TEXT NOT NULL,
        field TEXT NOT NULL,
        extra TEXT,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (chat_id, user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS title_tmdb_map (
        fp TEXT PRIMARY KEY,
        tmdb_id INTEGER NOT NULL,
        media_type TEXT NOT NULL,
        title TEXT,
        year INTEGER,
        season INTEGER,
        confidence REAL,
        source TEXT,
        updated_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS series_tmdb_map (
        sk TEXT PRIMARY KEY,
        tmdb_id INTEGER NOT NULL,
        media_type TEXT NOT NULL,
        title TEXT,
        year INTEGER,
        confidence REAL,
        source TEXT,
        hit_count INTEGER NOT NULL DEFAULT 0,
        updated_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS offline_dedup (
        k TEXT PRIMARY KEY,
        ts REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS offline_seen (
        k TEXT PRIMARY KEY,
        cnt INTEGER NOT NULL,
        first_ts REAL,
        last_ts REAL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS pending_offline_dup (
        token TEXT PRIMARY KEY,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        url TEXT NOT NULL,
        k TEXT NOT NULL,
        wp_path_id INTEGER,
        cnt INTEGER NOT NULL,
        created_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tg_user_settings (
        user_id INTEGER PRIMARY KEY,
        lixian_dir_pick_mode TEXT,
        updated_at INTEGER NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tg_session (
        scope TEXT NOT NULL,
        token TEXT NOT NULL,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        data_json TEXT NOT NULL,
        ttl_sec INTEGER NOT NULL,
        sliding INTEGER NOT NULL,
        created_ts REAL NOT NULL,
        touched_ts REAL NOT NULL,
        exp_ts REAL NOT NULL,
        PRIMARY KEY (scope, token)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tg_callback_token (
        token TEXT PRIMARY KEY,
        payload_json TEXT NOT NULL,
        created_ts REAL NOT NULL,
        exp_ts REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tg_job (
        job_id TEXT PRIMARY KEY,
        chat_id INTEGER NOT NULL,
        user_id INTEGER NOT NULL,
        job_type TEXT NOT NULL,
        status TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        progress REAL NOT NULL DEFAULT 0,
        message TEXT,
        result_json TEXT,
        cancel_requested INTEGER NOT NULL DEFAULT 0,
        created_ts REAL NOT NULL,
        updated_ts REAL NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_subscription (
        chat_id INTEGER NOT NULL,
        list_key TEXT NOT NULL,
        list_url TEXT,
        mode TEXT,
        filters_json TEXT,
        created_ts REAL,
        updated_ts REAL,
        PRIMARY KEY(chat_id, list_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_snapshot (
        list_key TEXT PRIMARY KEY,
        list_title TEXT,
        last_success_ts REAL,
        last_items_json TEXT,
        last_hash TEXT,
        last_error_ts REAL,
        last_error_reason TEXT,
        last_error_detail TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_ignore (
        chat_id INTEGER NOT NULL,
        list_key TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        created_ts REAL,
        PRIMARY KEY(chat_id, list_key, subject_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_seen (
        chat_id INTEGER NOT NULL,
        list_key TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        first_seen_ts REAL,
        source TEXT,
        PRIMARY KEY(chat_id, list_key, subject_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_auto_state_v2 (
        list_key TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        prefer_media_type TEXT NOT NULL DEFAULT '',
        last_try_ts REAL,
        attempt_count INTEGER,
        last_ok INTEGER,
        last_reason TEXT,
        next_retry_ts REAL,
        PRIMARY KEY(list_key, subject_id, prefer_media_type)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_auto_state (
        list_key TEXT NOT NULL,
        subject_id TEXT NOT NULL,
        last_try_ts REAL,
        attempt_count INTEGER,
        last_ok INTEGER,
        last_reason TEXT,
        PRIMARY KEY(list_key, subject_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS failed_update (
        update_id INTEGER PRIMARY KEY,
        chat_id INTEGER,
        ts INTEGER NOT NULL,
        error TEXT,
        trace TEXT,
        payload TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS kv_cache (
        k TEXT PRIMARY KEY,
        v TEXT NOT NULL,
        exp_ts INTEGER
    )
    """,
)

CORE_INDEX_STATEMENTS = (
    "CREATE INDEX IF NOT EXISTS idx_tg_session_exp ON tg_session(exp_ts);",
    "CREATE INDEX IF NOT EXISTS idx_tg_session_chat ON tg_session(chat_id);",
    "CREATE INDEX IF NOT EXISTS idx_tg_callback_token_exp ON tg_callback_token(exp_ts);",
    "CREATE INDEX IF NOT EXISTS idx_tg_job_chat ON tg_job(chat_id);",
    "CREATE INDEX IF NOT EXISTS idx_tg_job_updated ON tg_job(updated_ts);",
    "CREATE INDEX IF NOT EXISTS idx_pending_choice_chat ON pending_choice(chat_id);",
    "CREATE INDEX IF NOT EXISTS idx_pending_choice_user ON pending_choice(user_id);",
    "CREATE INDEX IF NOT EXISTS idx_pending_choice_created ON pending_choice(created_at);",
    "CREATE INDEX IF NOT EXISTS idx_pending_rule_input_owner ON pending_rule_input(owner_chat_id);",
    "CREATE INDEX IF NOT EXISTS idx_pending_rule_input_list ON pending_rule_input(list_key);",
    "CREATE INDEX IF NOT EXISTS idx_pending_rule_input_created ON pending_rule_input(created_at);",
    "CREATE INDEX IF NOT EXISTS idx_title_map_updated ON title_tmdb_map(updated_at);",
    "CREATE INDEX IF NOT EXISTS idx_offline_dedup_ts ON offline_dedup(ts);",
    "CREATE INDEX IF NOT EXISTS idx_offline_seen_last_ts ON offline_seen(last_ts);",
    "CREATE INDEX IF NOT EXISTS idx_pending_offline_dup_created ON pending_offline_dup(created_at);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_subscription_list_key ON douban_hotlist_subscription(list_key);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_ignore_list ON douban_hotlist_ignore(chat_id, list_key);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_ignore_ts ON douban_hotlist_ignore(created_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_ignore_list_ts ON douban_hotlist_ignore(chat_id, list_key, created_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_list ON douban_hotlist_seen(chat_id, list_key);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_ts ON douban_hotlist_seen(first_seen_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_list_ts ON douban_hotlist_seen(chat_id, list_key, first_seen_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_v2_try_ts ON douban_hotlist_auto_state_v2(last_try_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_v2_next_retry ON douban_hotlist_auto_state_v2(next_retry_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_try_ts ON douban_hotlist_auto_state(last_try_ts);",
    "CREATE INDEX IF NOT EXISTS idx_failed_update_ts ON failed_update(ts);",
    "CREATE INDEX IF NOT EXISTS idx_kv_cache_exp_ts ON kv_cache(exp_ts);",
)

SHARE_MAP_COLUMN_MIGRATIONS = (
    ("ALTER TABLE share_tmdb_map ADD COLUMN season INTEGER", "season"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN strength TEXT", "strength"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN confidence REAL", "confidence"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_title TEXT", "evidence_title"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_year INTEGER", "evidence_year"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN file_sig TEXT", "file_sig"),
    ("ALTER TABLE share_tmdb_map ADD COLUMN content_hash TEXT", "content_hash"),
)

PENDING_CHOICE_COLUMN_MIGRATIONS = (
    ("ALTER TABLE pending_choice ADD COLUMN season INTEGER", "season"),
    ("ALTER TABLE pending_choice ADD COLUMN evidence_title TEXT", "evidence_title"),
    ("ALTER TABLE pending_choice ADD COLUMN evidence_year INTEGER", "evidence_year"),
    ("ALTER TABLE pending_choice ADD COLUMN evidence_media_type TEXT", "evidence_media_type"),
    ("ALTER TABLE pending_choice ADD COLUMN file_sig TEXT", "file_sig"),
)

SHARE_TMDB_MAP_V2_CREATE = """
CREATE TABLE IF NOT EXISTS share_tmdb_map_v2 (
    share_code TEXT NOT NULL,
    content_hash TEXT NOT NULL DEFAULT '',
    receive_code TEXT,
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
    share_code, content_hash, receive_code, tmdb_id, media_type, title, year, season,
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

HOTLIST_AUTO_STATE_BACKFILL = """
INSERT OR IGNORE INTO douban_hotlist_auto_state_v2(
    list_key, subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts
)
SELECT list_key, subject_id, '', last_try_ts, attempt_count, last_ok, last_reason, NULL
FROM douban_hotlist_auto_state
"""


def _can_skip_init(db_path: str) -> bool:
    if not (_db._DB_INITIALIZED and _db._DB_INITIALIZED_FOR == db_path):
        return False
    try:
        conn = _db._conn()
        try:
            row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='failed_update' LIMIT 1").fetchone()
        finally:
            _release_conn(conn)
        return bool(row)
    except sqlite3.Error as exc:
        biz.detail(
            "ℹ️ 数据库表检查失败：无法验证 failed_update 表是否存在，将执行完整初始化。"
            "可能原因：数据库文件损坏或被其他进程锁定。"
            "影响：初始化时间可能稍长，但不影响功能",
            数据库路径=db_path,
            错误=str(exc),
        )
        return False


def init_db() -> None:
    """Initialize tg_bot sqlite schema (idempotent)."""
    db_path = _db._db_path()
    if _can_skip_init(db_path):
        return

    with _db._INIT_LOCK:
        db_path = _db._db_path()
        if _db._DB_INITIALIZED and _db._DB_INITIALIZED_FOR == db_path:
            return

        conn = _db._conn()
        try:
            ensure_core_tables(conn)
            ensure_optional_columns(conn)
            ensure_indexes(conn)
            ensure_migration_markers(conn)
            conn.commit()
            _db._DB_INITIALIZED = True
            _db._DB_INITIALIZED_FOR = db_path
        finally:
            try:
                _release_conn(conn)
            except Exception as exc:
                biz.detail(
                    "ℹ️ 数据库连接释放失败：无法正常释放数据库连接回池。可能原因：连接已被其他操作关闭或连接池状态异常。影响：可能导致连接泄漏，建议重启应用",
                    数据库路径=db_path,
                    错误=str(exc),
                )


def ensure_core_tables(conn: sqlite3.Connection) -> None:
    for statement in CORE_TABLE_STATEMENTS:
        conn.execute(statement)


def ensure_indexes(conn: sqlite3.Connection) -> None:
    for statement in CORE_INDEX_STATEMENTS:
        conn.execute(statement)
    _ensure_legacy_offline_seen_index(conn)


def ensure_optional_columns(conn: sqlite3.Connection) -> None:
    _ensure_columns(
        conn,
        table="share_tmdb_map",
        migrations=SHARE_MAP_COLUMN_MIGRATIONS,
        warn_message=(
            "⚠️ 非关键异常已忽略：ℹ️ share_tmdb_map 列迁移已抑制：无法添加新列到表中。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "可能原因：列已存在或数据库被锁定。"
            "影响：该列功能可能不可用，但不影响核心功能"
        ),
        detail_message="ℹ️ share_tmdb_map 迁移已跳过：无法读取表结构信息。可能原因：表不存在或数据库文件损坏。影响：部分新功能可能不可用",
    )
    _ensure_columns(
        conn,
        table="pending_choice",
        migrations=PENDING_CHOICE_COLUMN_MIGRATIONS,
        warn_message=(
            "⚠️ 非关键异常已忽略：ℹ️ pending_choice 列迁移已抑制：无法添加新列。"
            "可能原因：列已存在或数据库被锁定。"
            "影响：该列功能可能不可用。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        ),
        detail_message=("ℹ️ pending_choice 迁移已跳过：无法读取表结构信息。可能原因：表不存在或数据库文件损坏。影响：选择面板功能可能受限"),
    )
    _migrate_offline_seen_columns(conn)
    _migrate_pending_offline_dup_columns(conn)
    _migrate_failed_update_columns(conn)


def ensure_migration_markers(conn: sqlite3.Connection) -> None:
    _backfill_share_content_hash(conn)
    _rebuild_share_tmdb_map_if_needed(conn)
    _migrate_hotlist_auto_state(conn)


def _ensure_columns(
    conn: sqlite3.Connection,
    *,
    table: str,
    migrations: tuple[tuple[str, str], ...],
    warn_message: str,
    detail_message: str,
) -> None:
    try:
        cols = _table_columns(conn, table)
        for statement, column in migrations:
            if column in cols:
                continue
            try:
                conn.execute(statement)
            except Exception:
                biz.warn_once(warn_message, 列名=column)
    except Exception:
        biz.detail(detail_message)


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
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='share_tmdb_map'")
    except Exception:
        try:
            conn.execute(f"ALTER TABLE {backup} RENAME TO share_tmdb_map")
        except Exception:
            biz.detail(
                "ℹ️ share_tmdb_map 重建：恢复失败。可能原因：备份表已损坏或被删除。影响：share_tmdb_map 表可能不可用，需要手动修复",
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


def _migrate_failed_update_columns(conn: sqlite3.Connection) -> None:
    try:
        cols = _table_columns(conn, "failed_update")
        if "trace" not in cols:
            conn.execute("ALTER TABLE failed_update ADD COLUMN trace TEXT")
    except Exception:
        biz.warn_once(
            "⚠️ 非关键异常已忽略：ℹ️ failed_update trace 列迁移已抑制：无法添加堆栈跟踪列。"
            "可能原因：列已存在或数据库被锁定。"
            "影响：失败更新记录将不包含完整堆栈信息。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
        )
