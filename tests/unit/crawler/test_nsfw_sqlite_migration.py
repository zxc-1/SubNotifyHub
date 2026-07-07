from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from tools.migrate_nsfw_sqlite_v2 import migrate_nsfw_sqlite_v2


def _create_nsfw_db(path: Path, rows: list[tuple[object, ...]]) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE nsfw (
          tid INTEGER,
          number TEXT,
          title TEXT,
          publish_date TEXT,
          magnet TEXT,
          preview_images TEXT,
          detail_url TEXT,
          size INTEGER,
          section TEXT,
          category TEXT,
          website TEXT,
          create_time TEXT,
          update_time TEXT,
          sub_type TEXT,
          emby INTEGER
        )
        """
    )
    conn.executemany(
        """
        INSERT INTO nsfw (
          tid, number, title, publish_date, magnet, preview_images, detail_url,
          size, section, category, website, create_time, update_time, sub_type, emby
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        rows,
    )
    conn.commit()
    conn.close()


def test_migration_preserves_legacy_tid_and_generates_article_id(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    public = tmp_path / "public.db"
    crawler = tmp_path / "crawler.db"
    backup_dir = tmp_path / "backups"
    _create_nsfw_db(
        nsfw,
        [
            (
                100,
                "ABC-001",
                "Title A",
                "2026-01-01",
                "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "https://img/a.jpg",
                "https://example/a",
                1024,
                "Section",
                "Category",
                "sehuatang",
                "2026-01-02 03:04:05",
                "2026-01-03 03:04:05",
                "movie",
                1,
            ),
            (
                101,
                "ABC-002",
                "Title B",
                "2026-01-02",
                "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
                '["https://img/b.jpg"]',
                "https://example/b",
                2048,
                "Section",
                "Category",
                "sehuatang",
                "2026-01-04 03:04:05",
                "2026-01-05 03:04:05",
                "movie",
                0,
            ),
        ],
    )

    report = migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=public,
        crawler_db=crawler,
        backup_dir=backup_dir,
        apply=True,
    )
    assert report.source_rows == 2
    assert report.article_rows == 2

    conn = sqlite3.connect(public)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, tid, source, title, magnet_hash FROM article ORDER BY id").fetchall()
    assert [row["id"] for row in rows] == [1, 2]
    assert [row["tid"] for row in rows] == [100, 101]
    assert rows[0]["source"] == "sehuatang"
    assert rows[0]["magnet_hash"] == "0123456789abcdef0123456789abcdef01234567"

    flags = conn.execute("SELECT article_id, emby FROM article_flags ORDER BY article_id").fetchall()
    assert [(row["article_id"], row["emby"]) for row in flags] == [(1, 1), (2, 0)]

    meta = conn.execute("SELECT raw FROM article_meta WHERE article_id=1").fetchone()["raw"]
    meta_obj = json.loads(meta)
    assert meta_obj == {
        "article_identity": {
            "canonical_detail_url": "https://example/forum.php?mod=viewthread&tid=100",
            "legacy_detail_url": "https://example/a",
            "source_tid_candidates": [100],
        }
    }
    assert "source_db" not in meta_obj
    assert "legacy_tid" not in meta_obj
    assert "legacy_website" not in meta_obj
    assert "emby" not in meta_obj
    assert "magnet" not in meta_obj
    assert "preview_images" not in meta_obj
    assert "title" not in meta_obj
    conn.close()


def test_migration_rejects_duplicate_detail_url(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    _create_nsfw_db(
        nsfw,
        [
            (
                1,
                "N1",
                "A",
                "2026-01-01",
                "magnet:a",
                "",
                "https://dup",
                1,
                "S",
                "C",
                "sehuatang",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            ),
            (
                2,
                "N2",
                "B",
                "2026-01-02",
                "magnet:b",
                "",
                "https://dup",
                1,
                "S",
                "C",
                "sehuatang",
                "2026-01-02",
                "2026-01-02",
                "movie",
                0,
            ),
        ],
    )

    with pytest.raises(ValueError, match="duplicate_detail_url"):
        migrate_nsfw_sqlite_v2(
            nsfw_db=nsfw,
            public_db=tmp_path / "public.db",
            crawler_db=tmp_path / "crawler.db",
            backup_dir=tmp_path / "backups",
            dry_run=True,
        )


def test_migration_allows_duplicate_source_magnet(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    _create_nsfw_db(
        nsfw,
        [
            (
                1,
                "N1",
                "A",
                "2026-01-01",
                "magnet:same",
                "",
                "https://a",
                1,
                "S",
                "C",
                "sehuatang",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            ),
            (
                2,
                "N2",
                "B",
                "2026-01-02",
                "magnet:same",
                "",
                "https://b",
                1,
                "S",
                "C",
                "sehuatang",
                "2026-01-02",
                "2026-01-02",
                "movie",
                0,
            ),
        ],
    )

    report = migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=tmp_path / "public.db",
        crawler_db=tmp_path / "crawler.db",
        backup_dir=tmp_path / "backups",
        dry_run=True,
    )
    assert report.source_rows == 2
    assert report.duplicate_source_magnet_groups == 1


def test_migration_reuses_import_source_alias_canonicalization(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    public = tmp_path / "public.db"
    _create_nsfw_db(
        nsfw,
        [
            (
                3366044,
                "N1",
                "A",
                "2026-01-01",
                "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "",
                "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
                1,
                "S",
                "C",
                " SHT ",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            )
        ],
    )

    migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=public,
        crawler_db=tmp_path / "crawler.db",
        backup_dir=tmp_path / "backups",
        apply=True,
    )

    conn = sqlite3.connect(public)
    try:
        assert conn.execute("SELECT source FROM article").fetchone()[0] == "sehuatang"
    finally:
        conn.close()


def test_migration_reuses_import_identity_for_x1080x_legacy_tid_alias(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    public = tmp_path / "public.db"
    raw_detail_url = "https://x1080x.example/forum.php?mod=viewthread&tid=1040669&extra=page%3D1"
    _create_nsfw_db(
        nsfw,
        [
            (
                10406690000,
                "X-001",
                "X1080X Title",
                "2026-01-01",
                "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "",
                raw_detail_url,
                1,
                "S",
                "C",
                "x1080",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            )
        ],
    )

    migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=public,
        crawler_db=tmp_path / "crawler.db",
        backup_dir=tmp_path / "backups",
        apply=True,
    )

    conn = sqlite3.connect(public)
    try:
        row = conn.execute(
            """
            SELECT a.source, a.tid, a.detail_url, m.raw
            FROM article a
            JOIN article_meta m ON m.article_id = a.id
            """
        ).fetchone()
        assert row[0] == "x1080x"
        assert row[1] == 10406690000
        assert row[2] == raw_detail_url
        raw = json.loads(row[3])
        assert raw["article_identity"] == {
            "canonical_detail_url": "https://x1080x.example/forum.php?mod=viewthread&tid=1040669",
            "legacy_detail_url": raw_detail_url,
            "source_tid_candidates": [1040669, 10406690000],
        }
    finally:
        conn.close()


def test_migration_rejects_duplicate_x1080x_tid_alias_candidates(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    _create_nsfw_db(
        nsfw,
        [
            (
                1040669,
                "X-001",
                "X1080X Title A",
                "2026-01-01",
                "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "",
                "",
                1,
                "S",
                "C",
                "x1080x",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            ),
            (
                10406690000,
                "X-002",
                "X1080X Title B",
                "2026-01-01",
                "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
                "",
                "",
                1,
                "S",
                "C",
                "x1080",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            ),
        ],
    )

    with pytest.raises(ValueError, match="duplicate_source_tid"):
        migrate_nsfw_sqlite_v2(
            nsfw_db=nsfw,
            public_db=tmp_path / "public.db",
            crawler_db=tmp_path / "crawler.db",
            backup_dir=tmp_path / "backups",
            dry_run=True,
        )


def test_apply_migrates_only_public_db_and_preserves_existing_crawler_db(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    public = tmp_path / "public.db"
    crawler = tmp_path / "crawler.db"
    backup_dir = tmp_path / "backups"
    _create_nsfw_db(
        nsfw,
        [
            (
                1,
                "N1",
                "A",
                "2026-01-01",
                "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "",
                "https://a",
                1,
                "S",
                "C",
                "sehuatang",
                "2026-01-01",
                "2026-01-01",
                "movie",
                0,
            )
        ],
    )
    existing = sqlite3.connect(crawler)
    existing.execute("CREATE TABLE sentinel (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
    existing.execute("INSERT INTO sentinel (id, value) VALUES (1, 'keep-me')")
    existing.commit()
    existing.close()

    report = migrate_nsfw_sqlite_v2(
        nsfw_db=nsfw,
        public_db=public,
        crawler_db=crawler,
        backup_dir=backup_dir,
        apply=True,
    )

    assert report.applied is True
    assert report.crawler_next_db == ""
    assert not crawler.with_name(f"{crawler.name}.next").exists()
    assert not list(backup_dir.glob("*crawler*.db"))

    kept = sqlite3.connect(crawler)
    try:
        assert kept.execute("SELECT value FROM sentinel WHERE id=1").fetchone()[0] == "keep-me"
    finally:
        kept.close()
