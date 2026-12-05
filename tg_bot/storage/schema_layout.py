"""SQLite schema layout definitions for tg_bot."""

from __future__ import annotations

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
    CREATE TABLE IF NOT EXISTS douban_hotlist_blacklist (
        media_type TEXT NOT NULL CHECK(media_type IN ('movie','tv')),
        tmdb_id INTEGER NOT NULL CHECK(tmdb_id > 0),
        title TEXT NOT NULL DEFAULT '',
        created_ts REAL,
        PRIMARY KEY(media_type, tmdb_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS douban_hotlist_runs (
        run_id TEXT PRIMARY KEY,
        chat_id INTEGER NOT NULL,
        list_key TEXT NOT NULL,
        source TEXT NOT NULL,
        started_ts REAL,
        completed_ts REAL NOT NULL,
        fetched INTEGER NOT NULL DEFAULT 0,
        created_ok INTEGER NOT NULL DEFAULT 0,
        created_fail INTEGER NOT NULL DEFAULT 0,
        already_subscribed INTEGER NOT NULL DEFAULT 0,
        rule_rejected INTEGER NOT NULL DEFAULT 0,
        metadata_pending INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL DEFAULT ''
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
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_runs_completed ON douban_hotlist_runs(completed_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_list ON douban_hotlist_seen(chat_id, list_key);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_ts ON douban_hotlist_seen(first_seen_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_seen_list_ts ON douban_hotlist_seen(chat_id, list_key, first_seen_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_v2_try_ts ON douban_hotlist_auto_state_v2(last_try_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_v2_next_retry ON douban_hotlist_auto_state_v2(next_retry_ts);",
    "CREATE INDEX IF NOT EXISTS idx_douban_hotlist_auto_state_try_ts ON douban_hotlist_auto_state(last_try_ts);",
    "CREATE INDEX IF NOT EXISTS idx_failed_update_ts ON failed_update(ts);",
    "CREATE INDEX IF NOT EXISTS idx_kv_cache_exp_ts ON kv_cache(exp_ts);",
)

PENDING_CHOICE_COLUMN_MIGRATIONS = (
    ("ALTER TABLE pending_choice ADD COLUMN season INTEGER", "season"),
    ("ALTER TABLE pending_choice ADD COLUMN evidence_title TEXT", "evidence_title"),
    ("ALTER TABLE pending_choice ADD COLUMN evidence_year INTEGER", "evidence_year"),
    ("ALTER TABLE pending_choice ADD COLUMN evidence_media_type TEXT", "evidence_media_type"),
    ("ALTER TABLE pending_choice ADD COLUMN file_sig TEXT", "file_sig"),
)
