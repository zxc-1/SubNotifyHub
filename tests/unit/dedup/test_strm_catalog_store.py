from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import aiosqlite

from services.dedup.models.index import StrmCatalogRow
from services.dedup.stores import scan_store
from services.dedup.stores.strm_catalog_store import StrmCatalogStore


def _run(coro):
    return asyncio.run(coro)


def _columns(db_path: Path, table: str) -> set[str]:
    with sqlite3.connect(db_path) as conn:
        return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _seed_legacy_catalog_schema(db_path: Path) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE strm_catalog (
                strm_path TEXT PRIMARY KEY,
                target_url TEXT NOT NULL DEFAULT '',
                playback_identity TEXT NOT NULL DEFAULT '',
                cloud115_file_id TEXT,
                cloud115_parent_cid INTEGER,
                ownership_hint TEXT NOT NULL DEFAULT '',
                media_key TEXT NOT NULL DEFAULT '',
                loose_key TEXT NOT NULL DEFAULT '',
                poster_path TEXT,
                mtime_ns INTEGER,
                size_bytes INTEGER NOT NULL DEFAULT 0,
                indexed_at TEXT NOT NULL
            );
            """
        )
        conn.commit()


def _row(
    *,
    strm_path: str,
    target_url: str,
    playback_identity: str,
    cloud115_reference: str | None = None,
    cloud115_file_id: str | None = None,
    cloud115_parent_cid: int | None = None,
    ownership_hint: str = "",
    verified_account_identity: str | None = None,
    media_key: str = "",
    loose_key: str = "",
    poster_path: str | None = None,
    mtime_ns: int | None = None,
    size_bytes: int = 0,
    indexed_at: str = "2026-08-16T00:00:00+00:00",
) -> StrmCatalogRow:
    return StrmCatalogRow(
        strm_path=strm_path,
        target_url=target_url,
        playback_identity=playback_identity,
        cloud115_reference=cloud115_reference,
        cloud115_file_id=cloud115_file_id,
        cloud115_parent_cid=cloud115_parent_cid,
        ownership_hint=ownership_hint,
        verified_account_identity=verified_account_identity,
        media_key=media_key,
        loose_key=loose_key,
        poster_path=poster_path,
        mtime_ns=mtime_ns,
        size_bytes=size_bytes,
        indexed_at=indexed_at,
    )


def test_strm_catalog_store_migrates_legacy_schema_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    _seed_legacy_catalog_schema(db_path)
    store = StrmCatalogStore(db_path=db_path)

    assert _run(store.resolve("share-1:file-1")) is None
    first_columns = _columns(db_path, "strm_catalog")
    assert _run(store.resolve("share-1:file-1")) is None
    second_columns = _columns(db_path, "strm_catalog")

    assert "verified_account_identity" in first_columns
    assert "cloud115_reference" in first_columns
    assert first_columns == second_columns


def test_schema_column_helper_reports_only_the_single_migration_write(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with aiosqlite.connect(tmp_path / "schema.db") as conn:
            await conn.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")

            existing = await scan_store._ensure_table_column(conn, "sample", "id", "ALTER TABLE sample ADD COLUMN id INTEGER")
            added = await scan_store._ensure_table_column(conn, "sample", "value", "ALTER TABLE sample ADD COLUMN value TEXT")
            repeated = await scan_store._ensure_table_column(conn, "sample", "value", "ALTER TABLE sample ADD COLUMN value TEXT")

            assert existing is False
            assert added is True
            assert repeated is False

    _run(scenario())


def test_strm_catalog_store_migration_never_leaves_legacy_pickcode_as_writable_fid(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    _seed_legacy_catalog_schema(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO strm_catalog (
                strm_path, target_url, playback_identity, cloud115_file_id,
                cloud115_parent_cid, ownership_hint, media_key, loose_key,
                size_bytes, indexed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "/media/emby/Movie.strm",
                "https://media.example/play?fileId=pickcode42",
                ":pickcode42",
                "pickcode42",
                None,
                "owned",
                "movie",
                "movie",
                1,
                "2026-08-17T00:00:00+00:00",
            ),
        )
        conn.commit()

    row = _run(StrmCatalogStore(db_path=db_path).get_by_path("/media/emby/Movie.strm"))

    assert row is not None
    assert row.cloud115_reference == "pickcode42"
    assert row.cloud115_file_id is None


def test_strm_catalog_store_replace_snapshot_round_trips_identity_and_path_lookup(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = StrmCatalogStore(db_path=db_path)
    rows = [
        _row(
            strm_path="/media/show/episode-01.strm",
            target_url="https://play.local/one",
            playback_identity="share-1:file-1",
            cloud115_reference="pickcode-1",
            cloud115_file_id="42001",
            cloud115_parent_cid=991,
            ownership_hint="owner",
            verified_account_identity="acct-1",
            media_key="show-episode-01",
            loose_key="showepisode01",
            poster_path="/media/show/poster.jpg",
            mtime_ns=123456789,
            size_bytes=4567,
        ),
        _row(
            strm_path="/media/show/episode-02.strm",
            target_url="https://play.local/two",
            playback_identity="share-1:file-2",
            cloud115_file_id=None,
            cloud115_parent_cid=None,
            ownership_hint="owner",
            verified_account_identity=None,
            media_key="show-episode-02",
            loose_key="showepisode02",
            size_bytes=5678,
        ),
    ]

    _run(store.replace_snapshot(rows))

    by_identity = _run(store.resolve("share-1:file-1"))
    by_path = _run(store.get_by_path("/media/show/episode-01.strm"))
    by_cloud_reference = _run(store.get_by_cloud115_file_id("pickcode-1"))
    by_numeric_fid = _run(store.get_by_cloud115_file_id("42001"))
    missing = _run(store.resolve("missing"))

    assert by_identity == rows[0]
    assert by_path == rows[0]
    assert by_cloud_reference == rows[0]
    assert by_numeric_fid == rows[0]
    assert missing is None

    _run(store.replace_snapshot(rows[1:]))

    assert _run(store.get_by_path("/media/show/episode-01.strm")) is None
    assert _run(store.resolve("share-1:file-2")) == rows[1]


def test_strm_catalog_store_uses_external_connection_without_committing_it(tmp_path: Path) -> None:
    async def scenario() -> None:
        db_path = tmp_path / "scan_history.db"
        store = StrmCatalogStore(db_path=db_path)
        row = _row(
            strm_path="/media/shared.strm",
            target_url="https://play.local/shared",
            playback_identity="share-2:file-9",
            cloud115_file_id="file-9",
            cloud115_parent_cid=77,
            ownership_hint="owner",
            verified_account_identity="acct-2",
            media_key="shared",
            loose_key="shared",
            size_bytes=777,
        )

        async with aiosqlite.connect(db_path) as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("BEGIN")
            await store.replace_snapshot([row], connection=conn)
            cursor = await conn.execute(
                "SELECT playback_identity, verified_account_identity FROM strm_catalog WHERE strm_path = ?",
                ("/media/shared.strm",),
            )
            visible_row = await cursor.fetchone()
            assert dict(visible_row) == {
                "playback_identity": "share-2:file-9",
                "verified_account_identity": "acct-2",
            }
            await conn.rollback()

        assert await store.get_by_path("/media/shared.strm") is None
        assert await store.resolve("share-2:file-9") is None

    _run(scenario())
