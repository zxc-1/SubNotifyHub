from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from settings.runtime import reload_settings, set_settings
from tg_bot.storage import db as storage_db
from tg_bot.storage.migrations import share_map as share_map_migrations
from tg_bot.storage.tables import share_map


@pytest.fixture
def isolated_tg_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "tg_bot_prc.db"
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


def _capture_detail_events(monkeypatch: pytest.MonkeyPatch, module) -> list[dict]:
    events: list[dict] = []

    def _fake_detail(msg, *args, **kwargs):
        events.append({"msg": msg, "args": args, "kwargs": kwargs})

    monkeypatch.setattr(module.biz, "detail", _fake_detail)
    return events


def test_upsert_mapping_emits_observation_for_current_schema_without_host_fallback(
    monkeypatch: pytest.MonkeyPatch,
    isolated_tg_db: Path,
) -> None:
    with sqlite3.connect(isolated_tg_db) as conn:
        conn.execute(
            """
            CREATE TABLE share_tmdb_map (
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
        conn.commit()

    events = _capture_detail_events(monkeypatch, share_map)

    share_map.upsert_mapping(
        share_code="AbC123",
        receive_code="5678",
        share_host="115.com",
        tmdb_id=101,
        media_type="movie",
        title="Demo",
        year=2025,
        season=None,
        strength="strong",
        confidence=0.9,
        evidence_title="Demo",
        evidence_year=2025,
        file_sig="v2:stable-content-hash:hint-hash",
    )

    with sqlite3.connect(isolated_tg_db) as conn:
        row = conn.execute(
            """
            SELECT share_code, content_hash, receive_code, tmdb_id
            FROM share_tmdb_map
            WHERE share_code = ?
            """,
            ("abc123",),
        ).fetchone()

    assert row == ("abc123", "stable-content-hash", "5678", 101)
    assert any(
        item["kwargs"].get("事件") == "share_tmdb_map_fallback_used" and item["kwargs"].get("fallback_mode") == "current_schema_without_host" for item in events
    )


def test_upsert_mapping_emits_observation_for_legacy_schema_fallback(
    monkeypatch: pytest.MonkeyPatch,
    isolated_tg_db: Path,
) -> None:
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
                season INTEGER,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.commit()

    events = _capture_detail_events(monkeypatch, share_map)

    share_map.upsert_mapping(
        share_code="LegacyOnly",
        receive_code="2468",
        share_host="legacy.example",
        tmdb_id=202,
        media_type="tv",
        title="Legacy Demo",
        year=2024,
        season=2,
        strength="weak",
        confidence=0.5,
        evidence_title="Legacy Demo",
        evidence_year=2024,
        file_sig="v2:legacy-content-hash:hint-hash",
    )

    with sqlite3.connect(isolated_tg_db) as conn:
        row = conn.execute(
            """
            SELECT share_code, receive_code, tmdb_id, season
            FROM share_tmdb_map
            WHERE share_code = ?
            """,
            ("legacyonly",),
        ).fetchone()

    assert row == ("legacyonly", "2468", 202, 2)
    assert any(item["kwargs"].get("事件") == "share_tmdb_map_fallback_used" and item["kwargs"].get("fallback_mode") == "legacy_with_season" for item in events)


def test_backfill_share_content_hash_emits_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE share_tmdb_map (
            share_code TEXT PRIMARY KEY,
            content_hash TEXT,
            file_sig TEXT,
            updated_at INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO share_tmdb_map (share_code, content_hash, file_sig, updated_at)
        VALUES (?, ?, ?, ?)
        """,
        ("demo", "", "v2:backfilled-content-hash:hint", 1234567890),
    )
    conn.commit()

    events = _capture_detail_events(monkeypatch, share_map_migrations)

    share_map_migrations._backfill_share_content_hash(conn)

    row = conn.execute("SELECT content_hash FROM share_tmdb_map WHERE share_code = 'demo'").fetchone()

    assert row == ("backfilled-content-hash",)
    assert any(item["kwargs"].get("事件") == "share_tmdb_map_content_hash_backfilled" and item["kwargs"].get("rows_updated", 0) >= 1 for item in events)


def test_rebuild_share_tmdb_map_emits_observation(monkeypatch: pytest.MonkeyPatch) -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE share_tmdb_map (
            share_code TEXT PRIMARY KEY,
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
            updated_at INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        INSERT INTO share_tmdb_map (
            share_code, receive_code, tmdb_id, media_type, title, year,
            season, strength, confidence, evidence_title, evidence_year,
            file_sig, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "demo",
            "1357",
            303,
            "movie",
            "Demo",
            2023,
            1,
            "strong",
            0.95,
            "Demo",
            2023,
            "v2:rebuilt-content-hash:hint",
            1234567890,
        ),
    )
    conn.commit()

    events = _capture_detail_events(monkeypatch, share_map_migrations)

    share_map_migrations._rebuild_share_tmdb_map_if_needed(conn)

    pk_cols = [row[1] for row in conn.execute("PRAGMA table_info(share_tmdb_map)").fetchall() if int(row[5] or 0) > 0]
    row = conn.execute(
        "SELECT share_code, content_hash, receive_code, tmdb_id FROM share_tmdb_map WHERE share_code = ?",
        ("demo",),
    ).fetchone()

    assert pk_cols == ["share_code", "content_hash"]
    assert row == ("demo", "rebuilt-content-hash", "1357", 303)
    assert any(item["kwargs"].get("事件") == "share_tmdb_map_rebuilt" and item["kwargs"].get("backup_table") == "share_tmdb_map_bak" for item in events)


def test_swap_share_tmdb_tables_restores_backup_when_target_rename_fails() -> None:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """
        CREATE TABLE share_tmdb_map (
            share_code TEXT PRIMARY KEY,
            updated_at INTEGER NOT NULL
        )
        """
    )
    conn.execute("INSERT INTO share_tmdb_map (share_code, updated_at) VALUES ('demo', 123)")
    conn.commit()

    with pytest.raises(sqlite3.OperationalError):
        share_map_migrations._swap_share_tmdb_tables(conn, backup="share_tmdb_map_bak")

    row = conn.execute("SELECT share_code, updated_at FROM share_tmdb_map WHERE share_code='demo'").fetchone()
    backup = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='share_tmdb_map_bak'").fetchone()

    assert row == ("demo", 123)
    assert backup is None
