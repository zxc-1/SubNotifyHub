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


def _create_nsfw_db(path: Path) -> None:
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
    conn.execute(
        """
        INSERT INTO nsfw (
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
