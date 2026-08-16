from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import aiosqlite

from services.dedup.models.index import StrmCatalogRow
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
    assert first_columns == second_columns


def test_strm_catalog_store_replace_snapshot_round_trips_identity_and_path_lookup(tmp_path: Path) -> None:
    db_path = tmp_path / "scan_history.db"
    store = StrmCatalogStore(db_path=db_path)
    rows = [
        _row(
            strm_path="/media/show/episode-01.strm",
            target_url="https://play.local/one",
            playback_identity="share-1:file-1",
            cloud115_file_id="file-1",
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
    missing = _run(store.resolve("missing"))

    assert by_identity == rows[0]
    assert by_path == rows[0]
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
