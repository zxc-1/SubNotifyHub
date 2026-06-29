from __future__ import annotations

import sqlite3

from tg_bot.storage.migrations.hotlist import _migrate_hotlist_list_keys


def test_migrate_hotlist_list_keys_normalizes_url_primary_keys() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE douban_hotlist_subscription (
            chat_id INTEGER NOT NULL,
            list_key TEXT NOT NULL,
            list_url TEXT,
            mode TEXT,
            filters_json TEXT,
            created_ts REAL,
            updated_ts REAL,
            PRIMARY KEY(chat_id, list_key)
        );
        CREATE TABLE douban_hotlist_snapshot (
            list_key TEXT PRIMARY KEY,
            list_title TEXT,
            last_success_ts REAL,
            last_items_json TEXT,
            last_hash TEXT,
            last_error_ts REAL,
            last_error_reason TEXT,
            last_error_detail TEXT
        );
        CREATE TABLE douban_hotlist_seen (
            chat_id INTEGER NOT NULL,
            list_key TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            first_seen_ts REAL,
            source TEXT,
            PRIMARY KEY(chat_id, list_key, subject_id)
        );
        CREATE TABLE douban_hotlist_ignore (
            chat_id INTEGER NOT NULL,
            list_key TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            created_ts REAL,
            PRIMARY KEY(chat_id, list_key, subject_id)
        );
        CREATE TABLE douban_hotlist_auto_state_v2 (
            list_key TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            prefer_media_type TEXT NOT NULL DEFAULT '',
            last_try_ts REAL,
            attempt_count INTEGER,
            last_ok INTEGER,
            last_reason TEXT,
            next_retry_ts REAL,
            PRIMARY KEY(list_key, subject_id, prefer_media_type)
        );
        CREATE TABLE douban_hotlist_auto_state (
            list_key TEXT NOT NULL,
            subject_id TEXT NOT NULL,
            last_try_ts REAL,
            attempt_count INTEGER,
            last_ok INTEGER,
            last_reason TEXT,
            PRIMARY KEY(list_key, subject_id)
        );
        """
    )
    legacy_key = "https://m.douban.com/subject_collection/movie_real_time_hotest/"
    conn.execute(
        "INSERT INTO douban_hotlist_subscription VALUES(?,?,?,?,?,?,?)",
        (100, legacy_key, legacy_key, "incremental", "{}", 1.0, 2.0),
    )
    conn.execute(
        "INSERT INTO douban_hotlist_snapshot VALUES(?,?,?,?,?,?,?,?)",
        (legacy_key, "Douban Hotlist movie_real_time_hotest", 3.0, "[]", "hash", None, "", ""),
    )
    conn.execute("INSERT INTO douban_hotlist_seen VALUES(?,?,?,?,?)", (100, legacy_key, "sid-1", 4.0, "poll"))
    conn.execute("INSERT INTO douban_hotlist_ignore VALUES(?,?,?,?)", (100, legacy_key, "sid-2", 5.0))
    conn.execute("INSERT INTO douban_hotlist_auto_state_v2 VALUES(?,?,?,?,?,?,?,?)", (legacy_key, "sid-3", "movie", 6.0, 1, 0, "x", 7.0))
    conn.execute("INSERT INTO douban_hotlist_auto_state VALUES(?,?,?,?,?,?)", (legacy_key, "sid-4", 8.0, 2, 1, "ok"))

    _migrate_hotlist_list_keys(conn)

    assert conn.execute("SELECT list_key, list_url FROM douban_hotlist_subscription").fetchall() == [
        ("movie_real_time_hotest", "https://m.douban.com/subject_collection/movie_real_time_hotest/")
    ]
    assert conn.execute("SELECT list_key, list_title FROM douban_hotlist_snapshot").fetchall() == [("movie_real_time_hotest", "实时热门电影")]
    assert conn.execute("SELECT list_key FROM douban_hotlist_seen").fetchall() == [("movie_real_time_hotest",)]
    assert conn.execute("SELECT list_key FROM douban_hotlist_ignore").fetchall() == [("movie_real_time_hotest",)]
    assert conn.execute("SELECT list_key FROM douban_hotlist_auto_state_v2").fetchall() == [("movie_real_time_hotest",)]
    assert conn.execute("SELECT list_key FROM douban_hotlist_auto_state").fetchall() == [("movie_real_time_hotest",)]
