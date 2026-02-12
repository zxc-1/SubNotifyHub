from __future__ import annotations

"""SQLite schema & migrations for tg_bot.

P1-4 refactor: extracted from tg_bot/storage.py.
"""
import sqlite3
import time

from core.logging import get_biz_logger
from . import db as _db
from .db import _release_conn

biz = get_biz_logger(__name__)


def init_db() -> None:
    """Initialize tg_bot sqlite schema (idempotent)."""
    dbp = _db._db_path()
    if _db._DB_INITIALIZED and _db._DB_INITIALIZED_FOR == dbp:
        # Defense-in-depth: settings/env/path can change at runtime (tests, hot reload).
        # Even when the path looks the same, ensure critical tables exist before short-circuiting.
        try:
            c = _db._conn()
            try:
                row = c.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='failed_update' LIMIT 1"
                ).fetchone()
            finally:
                _release_conn(c)
            if row:
                return
        except sqlite3.Error as e:
            # Fall through to full init.
            biz.detail(
                "ℹ️ 数据库表检查失败：无法验证 failed_update 表是否存在，将执行完整初始化。"
                "可能原因：数据库文件损坏或被其他进程锁定。"
                "影响：初始化时间可能稍长，但不影响功能",
                数据库路径=dbp,
                错误=str(e),
            )

    with _db._INIT_LOCK:
        dbp = _db._db_path()
        if _db._DB_INITIALIZED and _db._DB_INITIALIZED_FOR == dbp:
            return

        c = _db._conn()
        try:
            c.execute(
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
                """
            )
            c.execute(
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
                """
            )

            # Pending text input for hotlist rule editor (TG-side).
            # Keyed by (chat_id, user_id) to keep the UX simple: the next message from
            # the user in the same chat will be treated as the answer.
            c.execute(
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
                """
            )

            c.execute(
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
                """
            )

            # Global series-level mapping (cross share codes)
            c.execute(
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
                """
            )

            c.execute(
                """
                CREATE TABLE IF NOT EXISTS offline_dedup (
                    k TEXT PRIMARY KEY,
                    ts REAL NOT NULL
                )
                """
            )

            c.execute(
                """
                CREATE TABLE IF NOT EXISTS offline_seen (
                    k TEXT PRIMARY KEY,
                    cnt INTEGER NOT NULL,
                    first_ts REAL,
                    last_ts REAL
                )
                """
            )

            c.execute(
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
                """
            )

            c.execute(
                """
                CREATE TABLE IF NOT EXISTS tg_user_settings (
                    user_id INTEGER PRIMARY KEY,
                    lixian_dir_pick_mode TEXT,
                    updated_at INTEGER NOT NULL
                )
                """
            )

            # v1.6.2+: Sessions (inline keyboard flows) persistence
            c.execute(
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
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_tg_session_exp ON tg_session(exp_ts);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_tg_session_chat ON tg_session(chat_id);")

            # v1.6.2+: Callback-data token store (when payload is too long for Telegram limit)
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS tg_callback_token (
                    token TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_ts REAL NOT NULL,
                    exp_ts REAL NOT NULL
                )
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_tg_callback_token_exp ON tg_callback_token(exp_ts);")

            # v1.6.2+: Long-running jobs (best-effort, cancellable)
            c.execute(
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
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_tg_job_chat ON tg_job(chat_id);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_tg_job_updated ON tg_job(updated_ts);")

            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_choice_chat ON pending_choice(chat_id);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_choice_user ON pending_choice(user_id);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_choice_created ON pending_choice(created_at);")

            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_rule_input_owner ON pending_rule_input(owner_chat_id);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_rule_input_list ON pending_rule_input(list_key);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_pending_rule_input_created ON pending_rule_input(created_at);")

            c.execute("CREATE INDEX IF NOT EXISTS idx_title_map_updated ON title_tmdb_map(updated_at);")

            c.execute("CREATE INDEX IF NOT EXISTS idx_offline_dedup_ts ON offline_dedup(ts);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_offline_seen_last_ts ON offline_seen(last_ts);")
            # Older DBs used a legacy `ts` column on offline_seen; newer schema uses first_ts/last_ts.
            # Only create the legacy index when the column exists (avoid noisy startup exceptions).
            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(offline_seen)").fetchall()}
                if "ts" in cols:
                    c.execute("CREATE INDEX IF NOT EXISTS idx_offline_seen_ts ON offline_seen(ts);")
            except Exception:
                biz.detail(
                    "ℹ️ 旧版 offline_seen 索引创建已跳过：无法为旧版 ts 列创建索引。"
                    "可能原因：表结构已更新或列不存在。"
                    "影响：不影响功能，新版使用 first_ts/last_ts 列",
                )
            c.execute(
                "CREATE INDEX IF NOT EXISTS idx_pending_offline_dup_created ON pending_offline_dup(created_at);"
            )

            # --- schema migrations for older DBs (best-effort) ---
            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(share_tmdb_map)").fetchall()}
                for stmt, col in (
                    ("ALTER TABLE share_tmdb_map ADD COLUMN season INTEGER", "season"),
                    ("ALTER TABLE share_tmdb_map ADD COLUMN strength TEXT", "strength"),
                    ("ALTER TABLE share_tmdb_map ADD COLUMN confidence REAL", "confidence"),
                    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_title TEXT", "evidence_title"),
                    ("ALTER TABLE share_tmdb_map ADD COLUMN evidence_year INTEGER", "evidence_year"),
                    ("ALTER TABLE share_tmdb_map ADD COLUMN file_sig TEXT", "file_sig"),
                    ("ALTER TABLE share_tmdb_map ADD COLUMN content_hash TEXT", "content_hash"),
                ):
                    if col not in cols:
                        try:
                            c.execute(stmt)
                        except Exception:
                            biz.detail(
                                "ℹ️ share_tmdb_map 列迁移已抑制：无法添加新列到表中。"
                                "可能原因：列已存在或数据库被锁定。"
                                "影响：该列功能可能不可用，但不影响核心功能",
                                列名=col,
                            )
            except Exception:
                biz.detail(
                    "ℹ️ share_tmdb_map 迁移已跳过：无法读取表结构信息。"
                    "可能原因：表不存在或数据库文件损坏。"
                    "影响：部分新功能可能不可用",
                )

            # Backfill/fix `content_hash` for existing rows.
            # Historical bug: `content_hash` was populated with the whole `file_sig` (v2:<content>:<hint>),
            # which is unstable and breaks de-dup. We only want the *content* part.
            try:
                # 1) If content_hash itself looks like v2/v3 signature, extract its content part.
                c.execute(
                    """
                    UPDATE share_tmdb_map
                    SET content_hash = substr(content_hash, 4, instr(substr(content_hash, 4), ':') - 1)
                    WHERE (content_hash LIKE 'v2:%:%' OR content_hash LIKE 'v3:%:%')
                      AND instr(substr(content_hash, 4), ':') > 0
                    """
                )
            except Exception:
                biz.detail(
                    "ℹ️ share_tmdb_map content_hash 回填（步骤1）已抑制：无法从旧格式提取内容哈希。"
                    "可能原因：数据格式不符合预期或表结构不兼容。"
                    "影响：部分旧记录可能无法正确去重",
                )

            try:
                # 2) If content_hash is empty or still equals file_sig, try extracting from file_sig.
                # (Some older DBs migrated file_sig->content_hash directly.)
                c.execute(
                    """
                    UPDATE share_tmdb_map
                    SET content_hash = substr(file_sig, 4, instr(substr(file_sig, 4), ':') - 1)
                    WHERE (content_hash IS NULL OR content_hash = '' OR content_hash = file_sig)
                      AND (file_sig LIKE 'v2:%:%' OR file_sig LIKE 'v3:%:%')
                      AND instr(substr(file_sig, 4), ':') > 0
                    """
                )
            except Exception:
                biz.detail(
                    "ℹ️ share_tmdb_map content_hash 回填（步骤2）已抑制：无法从 file_sig 提取内容哈希。"
                    "可能原因：file_sig 格式不符合 v2/v3 规范。"
                    "影响：部分旧记录可能无法正确去重",
                )

            # Rebuild share_tmdb_map if this is an older DB where share_code was the only PRIMARY KEY.
            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(share_tmdb_map)").fetchall()}
                needs_rebuild = ("content_hash" in cols) is False
                if not needs_rebuild:
                    try:
                        info = c.execute("PRAGMA table_info(share_tmdb_map)").fetchall()
                        pk_cols = [r[1] for r in info if int(r[5] or 0) > 0]
                        if pk_cols == ["share_code"]:
                            needs_rebuild = True
                    except Exception:
                        biz.detail(
                            "ℹ️ share_tmdb_map 主键探测失败：无法确定当前主键结构。"
                            "可能原因：PRAGMA 查询失败或表结构异常。"
                            "影响：将跳过表重建，可能导致去重功能不完整",
                        )
                if needs_rebuild:
                    c.execute(
                        """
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
                    )
                    try:
                        c.execute(
                            """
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
                        )
                    except sqlite3.OperationalError as e:
                        biz.detail(
                            "ℹ️ share_tmdb_map 重建：完整迁移失败，尝试最小迁移。"
                            "可能原因：旧表缺少某些列或数据类型不兼容。"
                            "影响：部分历史数据可能丢失，但核心功能不受影响",
                            错误=str(e),
                        )
                        c.execute(
                            """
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
                        )
                    bak = "share_tmdb_map_bak"
                    try:
                        c.execute(f"DROP TABLE IF EXISTS {bak}")
                    except Exception:
                        biz.detail(
                            "ℹ️ share_tmdb_map 重建：删除备份表失败。"
                            "可能原因：备份表不存在或被其他进程锁定。"
                            "影响：可能残留旧备份表，不影响功能",
                        )

                    try:
                        c.execute(f"ALTER TABLE share_tmdb_map RENAME TO {bak}")
                        c.execute("ALTER TABLE share_tmdb_map_v2 RENAME TO share_tmdb_map")
                    except Exception:
                        biz.detail(
                            "ℹ️ share_tmdb_map 重建：表交换失败。"
                            "可能原因：表被锁定或磁盘空间不足。"
                            "影响：将尝试恢复原表，数据可能不完整",
                        )
                        try:
                            c.execute(
                                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='share_tmdb_map'"
                            )
                        except Exception:
                            try:
                                c.execute(f"ALTER TABLE {bak} RENAME TO share_tmdb_map")
                            except Exception:
                                biz.detail(
                                    "ℹ️ share_tmdb_map 重建：恢复失败。"
                                    "可能原因：备份表已损坏或被删除。"
                                    "影响：share_tmdb_map 表可能不可用，需要手动修复",
                                )
                        raise

                    try:
                        c.execute(f"DROP TABLE IF EXISTS {bak}")
                    except Exception:
                        biz.detail(
                            "ℹ️ share_tmdb_map 重建：清理备份表失败。"
                            "可能原因：表被锁定或权限不足。"
                            "影响：残留备份表占用空间，不影响功能",
                        )
            except Exception:
                biz.detail(
                    "ℹ️ share_tmdb_map 重建已跳过：无法完成表结构升级。"
                    "可能原因：数据库文件损坏或权限问题。"
                    "影响：使用旧表结构，部分去重功能可能不完整",
                )

            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(pending_choice)").fetchall()}
                for stmt, col in (
                    ("ALTER TABLE pending_choice ADD COLUMN season INTEGER", "season"),
                    ("ALTER TABLE pending_choice ADD COLUMN evidence_title TEXT", "evidence_title"),
                    ("ALTER TABLE pending_choice ADD COLUMN evidence_year INTEGER", "evidence_year"),
                    ("ALTER TABLE pending_choice ADD COLUMN evidence_media_type TEXT", "evidence_media_type"),
                    ("ALTER TABLE pending_choice ADD COLUMN file_sig TEXT", "file_sig"),
                ):
                    if col not in cols:
                        try:
                            c.execute(stmt)
                        except Exception:
                            biz.detail(
                                "ℹ️ pending_choice 列迁移已抑制：无法添加新列。"
                                "可能原因：列已存在或数据库被锁定。"
                                "影响：该列功能可能不可用",
                                列名=col,
                            )
            except Exception:
                biz.detail(
                    "ℹ️ pending_choice 迁移已跳过：无法读取表结构信息。"
                    "可能原因：表不存在或数据库文件损坏。"
                    "影响：选择面板功能可能受限",
                )

            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(offline_seen)").fetchall()}
                if "first_ts" not in cols:
                    c.execute("ALTER TABLE offline_seen ADD COLUMN first_ts REAL")
                if "last_ts" not in cols:
                    c.execute("ALTER TABLE offline_seen ADD COLUMN last_ts REAL")
                if "ts" in cols:
                    c.execute(
                        "UPDATE offline_seen SET first_ts=COALESCE(first_ts, ts), last_ts=COALESCE(last_ts, ts)"
                    )
                c.execute(
                    "UPDATE offline_seen SET first_ts=COALESCE(first_ts, ?), last_ts=COALESCE(last_ts, ?) WHERE first_ts IS NULL OR last_ts IS NULL",
                    (float(time.time()), float(time.time())),
                )
            except Exception:
                biz.detail(
                    "ℹ️ offline_seen 迁移已跳过：无法升级时间戳列结构。"
                    "可能原因：表结构不兼容或数据库被锁定。"
                    "影响：离线去重功能可能使用旧的时间戳格式",
                )

            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(pending_offline_dup)").fetchall()}
                if "k" not in cols:
                    c.execute("ALTER TABLE pending_offline_dup ADD COLUMN k TEXT")
                    if "key" in cols:
                        c.execute("UPDATE pending_offline_dup SET k=key WHERE k IS NULL OR k='' ")
                if "wp_path_id" not in cols:
                    c.execute("ALTER TABLE pending_offline_dup ADD COLUMN wp_path_id INTEGER")
            except Exception:
                biz.detail(
                    "ℹ️ pending_offline_dup 迁移已跳过：无法添加新列。"
                    "可能原因：表结构不兼容或数据库被锁定。"
                    "影响：离线重复确认功能可能受限",
                )



            # Douban hotlist (subject_collection) subscriptions
            c.execute(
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
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_subscription_list_key ON douban_hotlist_subscription(list_key);")

            c.execute(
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
                """
            )

            c.execute(
                """
                CREATE TABLE IF NOT EXISTS douban_hotlist_ignore (
                    chat_id INTEGER NOT NULL,
                    list_key TEXT NOT NULL,
                    subject_id TEXT NOT NULL,
                    created_ts REAL,
                    PRIMARY KEY(chat_id, list_key, subject_id)
                )
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_ignore_list ON douban_hotlist_ignore(chat_id, list_key);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_ignore_ts ON douban_hotlist_ignore(created_ts);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_ignore_list_ts ON douban_hotlist_ignore(chat_id, list_key, created_ts);")

            # Seen set for hotlist items per subscriber.
            # This is the source of truth for "new-only" subscriptions and prevents
            # false "new" signals caused by rank shuffles.
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS douban_hotlist_seen (
                    chat_id INTEGER NOT NULL,
                    list_key TEXT NOT NULL,
                    subject_id TEXT NOT NULL,
                    first_seen_ts REAL,
                    source TEXT,
                    PRIMARY KEY(chat_id, list_key, subject_id)
                )
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_list ON douban_hotlist_seen(chat_id, list_key);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_ts ON douban_hotlist_seen(first_seen_ts);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_list_ts ON douban_hotlist_seen(chat_id, list_key, first_seen_ts);")


            # Auto-create attempt state for hotlist subjects.
            # v2 is keyed by (list_key, subject_id, prefer_media_type) so movie/tv attempts don't pollute each other.
            # It also stores next_retry_ts so poll loop can decide retry with a single comparison.
            c.execute(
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
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_v2_try_ts ON douban_hotlist_auto_state_v2(last_try_ts);")
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_v2_next_retry ON douban_hotlist_auto_state_v2(next_retry_ts);")

            # Backward-compat: keep creating v1 table if other code expects it.
            c.execute(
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
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_try_ts ON douban_hotlist_auto_state(last_try_ts);")

            # Best-effort migration: copy v1 rows into v2 (prefer_media_type='') if v2 empty.
            try:
                row = c.execute("SELECT COUNT(1) FROM douban_hotlist_auto_state_v2").fetchone()
                v2_cnt = int(row[0] or 0) if row else 0
                if v2_cnt == 0:
                    # If v1 exists with data, migrate.
                    row2 = c.execute("SELECT COUNT(1) FROM douban_hotlist_auto_state").fetchone()
                    v1_cnt = int(row2[0] or 0) if row2 else 0
                    if v1_cnt > 0:
                        c.execute(
                            """
                            INSERT OR IGNORE INTO douban_hotlist_auto_state_v2(
                                list_key, subject_id, prefer_media_type, last_try_ts, attempt_count, last_ok, last_reason, next_retry_ts
                            )
                            SELECT list_key, subject_id, '', last_try_ts, attempt_count, last_ok, last_reason, NULL
                            FROM douban_hotlist_auto_state
                            """
                        )
            except Exception:
                # Migration is best-effort; ignore failures (locked DB, etc.).
                pass
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS failed_update (
                    update_id INTEGER PRIMARY KEY,
                    chat_id INTEGER,
                    ts INTEGER NOT NULL,
                    error TEXT,
                    trace TEXT,
                    payload TEXT
                )
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_failed_update_ts ON failed_update(ts);")
            # Migration: add trace column for full traceback (best-effort, idempotent).
            try:
                cols = {r[1] for r in c.execute("PRAGMA table_info(failed_update)").fetchall()}
                if "trace" not in cols:
                    c.execute("ALTER TABLE failed_update ADD COLUMN trace TEXT")
            except Exception:
                biz.detail(
                    "ℹ️ failed_update trace 列迁移已抑制：无法添加堆栈跟踪列。"
                    "可能原因：列已存在或数据库被锁定。"
                    "影响：失败更新记录将不包含完整堆栈信息",
                )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS kv_cache (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL,
                    exp_ts INTEGER
                )
                """
            )
            c.execute("CREATE INDEX IF NOT EXISTS idx_kv_cache_exp_ts ON kv_cache(exp_ts);")
            c.commit()
            _db._DB_INITIALIZED = True
            _db._DB_INITIALIZED_FOR = dbp
        finally:
            try:
                _release_conn(c)
            except Exception as e:
                biz.detail(
                    "ℹ️ 数据库连接释放失败：无法正常释放数据库连接回池。"
                    "可能原因：连接已被其他操作关闭或连接池状态异常。"
                    "影响：可能导致连接泄漏，建议重启应用",
                    数据库路径=dbp,
                    错误=str(e),
                )
