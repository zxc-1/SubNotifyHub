from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db as storage_db
from tg_bot.storage import schema


@pytest.fixture
def isolated_tg_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "tg_bot_pr5.db"
    os.environ["TG_BOT_DB_PATH"] = str(db_path)
    set_settings(None)
    reload_settings()
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    yield db_path
    storage_db.close_db()
    storage_db._DB_INITIALIZED = False
    storage_db._DB_INITIALIZED_FOR = ""
    os.environ.pop("TG_BOT_DB_PATH", None)
    set_settings(None)
    reload_settings()


def _columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def test_init_db_is_idempotent(isolated_tg_db: Path) -> None:
    schema.init_db()
    schema.init_db()

    with sqlite3.connect(isolated_tg_db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

    assert {"share_tmdb_map", "pending_choice", "failed_update", "kv_cache"}.issubset(tables)
    assert {"content_hash", "season", "file_sig"}.issubset(_columns(isolated_tg_db, "share_tmdb_map"))
    assert "trace" in _columns(isolated_tg_db, "failed_update")


def test_init_db_repairs_missing_required_table_after_initialized_flag(isolated_tg_db: Path) -> None:
    schema.init_db()

    with sqlite3.connect(isolated_tg_db) as conn:
        conn.execute("DROP TABLE failed_update")
        conn.commit()

    schema.init_db()

    with sqlite3.connect(isolated_tg_db) as conn:
        row = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='failed_update'").fetchone()

    assert row == (1,)


def test_init_db_migrates_old_schema_columns(isolated_tg_db: Path) -> None:
    with sqlite3.connect(isolated_tg_db) as conn:
        conn.execute(
            """
            CREATE TABLE share_tmdb_map (
                share_code TEXT PRIMARY KEY,
                receive_code TEXT,
                tmdb_id INTEGER NOT NULL,
                media_type TEXT NOT NULL,
                title TEXT,
                year INTEGER,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE pending_choice (
                token TEXT PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                share_url TEXT NOT NULL,
                candidates_json TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE offline_seen (
                k TEXT PRIMARY KEY,
                cnt INTEGER NOT NULL,
                ts REAL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE pending_offline_dup (
                token TEXT PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                url TEXT NOT NULL,
                key TEXT,
                cnt INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE failed_update (
                update_id INTEGER PRIMARY KEY,
                chat_id INTEGER,
                ts INTEGER NOT NULL,
                error TEXT,
                payload TEXT
            )
            """
        )
        conn.execute("INSERT INTO offline_seen (k, cnt, ts) VALUES ('row-1', 1, 123.0)")
        conn.commit()

    schema.init_db()

    share_cols = _columns(isolated_tg_db, "share_tmdb_map")
    pending_choice_cols = _columns(isolated_tg_db, "pending_choice")
    pending_dup_cols = _columns(isolated_tg_db, "pending_offline_dup")
    failed_update_cols = _columns(isolated_tg_db, "failed_update")
    offline_seen_cols = _columns(isolated_tg_db, "offline_seen")

    assert {"content_hash", "share_host", "season", "strength", "file_sig"}.issubset(share_cols)
    assert {"season", "evidence_title", "file_sig"}.issubset(pending_choice_cols)
    assert {"k", "wp_path_id"}.issubset(pending_dup_cols)
    assert "trace" in failed_update_cols
    assert {"first_ts", "last_ts"}.issubset(offline_seen_cols)

    with sqlite3.connect(isolated_tg_db) as conn:
        first_ts, last_ts = conn.execute("SELECT first_ts, last_ts FROM offline_seen WHERE k='row-1'").fetchone()

    assert first_ts == pytest.approx(123.0)
    assert last_ts == pytest.approx(123.0)
