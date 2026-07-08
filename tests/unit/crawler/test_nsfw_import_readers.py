from __future__ import annotations

import csv
import sqlite3
from pathlib import Path

import pytest

from services.crawler.import_models import ImportValidationError
from services.crawler.import_readers import read_legacy_nsfw_csv, read_legacy_nsfw_sqlite

NSFW_COLUMNS = [
    "tid",
    "number",
    "title",
    "publish_date",
    "magnet",
    "preview_images",
    "detail_url",
    "size",
    "section",
    "category",
    "website",
    "create_time",
    "update_time",
    "sub_type",
    "emby",
]


def _create_nsfw_db(path: Path, *, table_name: str = "nsfw") -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        f"""
        CREATE TABLE {table_name} (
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
    conn.execute(
        f"""
        INSERT INTO {table_name} (
          tid, number, title, publish_date, magnet, preview_images, detail_url,
          size, section, category, website, create_time, update_time, sub_type, emby
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            10406690000,
            "ABC-001",
            "Title A",
            "2026-01-01",
            "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
            "https://img/a.jpg",
            "https://x1080x.example/forum.php?mod=viewthread&tid=1040669&extra=page%3D1",
            1024,
            "Section",
            "Category",
            "x1080x",
            "2026-01-02 03:04:05",
            "2026-01-03 03:04:05",
            "movie",
            1,
        ),
    )
    conn.commit()
    conn.close()


def _create_public_article_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE article (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          tid INTEGER,
          source TEXT NOT NULL,
          title TEXT NOT NULL,
          publish_date TEXT,
          magnet TEXT NOT NULL,
          magnet_hash TEXT,
          preview_images TEXT NOT NULL DEFAULT '[]',
          cover_url TEXT,
          detail_url TEXT,
          size INTEGER,
          section TEXT,
          category TEXT,
          sub_type TEXT,
          number TEXT,
          status TEXT NOT NULL DEFAULT 'active',
          first_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          last_seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
          updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE article_flags (
          article_id INTEGER PRIMARY KEY,
          emby INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        INSERT INTO article (
          tid, source, title, publish_date, magnet, preview_images, detail_url,
          size, section, category, sub_type, number, created_at, updated_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            3366044,
            "sehuatang",
            "当前库数据",
            "2026-07-01",
            "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
            '["https://img/a.jpg"]',
            "https://www.sehuatang.org/thread-3366044-1-1.html",
            2048,
            "亚洲有码",
            "中文字幕",
            "movie",
            "ABC-002",
            "2026-07-02 03:04:05",
            "2026-07-03 03:04:05",
        ),
    )
    conn.execute("INSERT INTO article_flags (article_id, emby) VALUES (1, 1)")
    conn.commit()
    conn.close()


def test_sqlite_reader_streams_legacy_nsfw_rows(tmp_path: Path) -> None:
    nsfw = tmp_path / "nsfw.db"
    _create_nsfw_db(nsfw)

    result = read_legacy_nsfw_sqlite(nsfw, original_filename="legacy.db")
    assert not isinstance(result.rows, list)
    rows = list(result.rows)

    assert result.warnings == []
    assert len(rows) == 1
    assert rows[0].row_number == 1
    assert rows[0].original_filename == "legacy.db"
    assert rows[0].tid == 10406690000
    assert rows[0].website == "x1080x"
    assert rows[0].sub_type == "movie"


def test_sqlite_reader_accepts_case_variant_nsfw_table_name(tmp_path: Path) -> None:
    nsfw = tmp_path / "NSFW.DB"
    _create_nsfw_db(nsfw, table_name="NSFW")

    result = read_legacy_nsfw_sqlite(nsfw, original_filename="NSFW.DB")
    rows = list(result.rows)

    assert len(rows) == 1
    assert rows[0].original_filename == "NSFW.DB"
    assert rows[0].title == "Title A"


def test_sqlite_reader_detects_compatible_nsfw_table_by_columns(tmp_path: Path) -> None:
    nsfw = tmp_path / "legacy-data.db"
    _create_nsfw_db(nsfw, table_name="legacy_rows")

    result = read_legacy_nsfw_sqlite(nsfw, original_filename="legacy-data.db")
    rows = list(result.rows)

    assert len(rows) == 1
    assert rows[0].website == "x1080x"
    assert rows[0].title == "Title A"


def test_sqlite_reader_imports_current_public_article_database(tmp_path: Path) -> None:
    public_db = tmp_path / "public.db"
    _create_public_article_db(public_db)

    result = read_legacy_nsfw_sqlite(public_db, original_filename="public.db")
    rows = list(result.rows)

    assert len(rows) == 1
    assert rows[0].tid == 3366044
    assert rows[0].website == "sehuatang"
    assert rows[0].title == "当前库数据"
    assert rows[0].preview_images == '["https://img/a.jpg"]'
    assert rows[0].create_time == "2026-07-02 03:04:05"
    assert rows[0].update_time == "2026-07-03 03:04:05"
    assert rows[0].emby == 1


def test_csv_reader_accepts_unordered_columns(tmp_path: Path) -> None:
    csv_path = tmp_path / "legacy.csv"
    shuffled = ["website", "title", "tid", "magnet", "detail_url", "sub_type", "preview_images", "number"]
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=shuffled)
        writer.writeheader()
        writer.writerow(
            {
                "website": "SHT",
                "title": "Title A",
                "tid": "3366044",
                "magnet": "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
                "detail_url": "https://www.sehuatang.org/thread-3366044-1-1.html",
                "sub_type": "movie",
                "preview_images": "",
                "number": "ABC-001",
            }
        )

    result = read_legacy_nsfw_csv(csv_path, original_filename="legacy.csv")
    assert not isinstance(result.rows, list)
    rows = list(result.rows)

    assert len(rows) == 1
    assert rows[0].row_number == 1
    assert rows[0].website == "SHT"
    assert rows[0].tid == 3366044
    assert rows[0].sub_type == "movie"


def test_csv_reader_warns_when_sub_type_column_is_missing(tmp_path: Path) -> None:
    csv_path = tmp_path / "legacy.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["website", "title", "tid", "magnet", "detail_url"])
        writer.writeheader()
        writer.writerow(
            {
                "website": "sehuatang",
                "title": "Title A",
                "tid": "3366044",
                "magnet": "magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98",
                "detail_url": "https://www.sehuatang.org/thread-3366044-1-1.html",
            }
        )

    result = read_legacy_nsfw_csv(csv_path, original_filename="legacy.csv")
    rows = list(result.rows)

    assert [warning.code for warning in result.warnings] == ["MISSING_OPTIONAL_IMPORT_COLUMN"]
    assert result.warnings[0].details == {"column": "sub_type"}
    assert rows[0].sub_type is None


def test_csv_reader_accepts_tid_only_identity_without_detail_url_column(tmp_path: Path) -> None:
    csv_path = tmp_path / "legacy.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["website", "title", "tid", "magnet"])
        writer.writeheader()
        writer.writerow(
            {
                "website": "sehuatang",
                "title": "Title A",
                "tid": "3366044",
                "magnet": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
            }
        )

    result = read_legacy_nsfw_csv(csv_path, original_filename="legacy.csv")
    rows = list(result.rows)

    assert rows[0].tid == 3366044
    assert rows[0].detail_url is None


def test_csv_reader_accepts_detail_url_only_identity_without_tid_column(tmp_path: Path) -> None:
    csv_path = tmp_path / "legacy.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=["website", "title", "magnet", "detail_url"])
        writer.writeheader()
        writer.writerow(
            {
                "website": "sehuatang",
                "title": "Title A",
                "magnet": "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                "detail_url": "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044",
            }
        )

    result = read_legacy_nsfw_csv(csv_path, original_filename="legacy.csv")
    rows = list(result.rows)

    assert rows[0].tid is None
    assert rows[0].detail_url == "https://www.sehuatang.org/forum.php?mod=viewthread&tid=3366044"


def test_csv_reader_falls_back_to_gb18030_encoding(tmp_path: Path) -> None:
    csv_path = tmp_path / "legacy-gb18030.csv"
    csv_path.write_bytes(
        (
            "website,title,tid,magnet,detail_url,sub_type\n"
            "sehuatang,中文标题,3366044,magnet:?xt=urn:btih:fedcba9876543210fedcba9876543210fedcba98,"
            "https://www.sehuatang.org/thread-3366044-1-1.html,movie\n"
        ).encode("gb18030")
    )

    rows = list(read_legacy_nsfw_csv(csv_path, original_filename="legacy-gb18030.csv").rows)

    assert rows[0].title == "中文标题"


def test_reader_rejects_disguised_file_with_invalid_header(tmp_path: Path) -> None:
    fake_db = tmp_path / "legacy.db"
    fake_db.write_text("tid,title,website\n1,Title,sehuatang\n", encoding="utf-8")

    with pytest.raises(ImportValidationError) as excinfo:
        read_legacy_nsfw_sqlite(fake_db, original_filename="legacy.db")

    assert excinfo.value.code == "INVALID_IMPORT_FILE"
