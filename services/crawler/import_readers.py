from __future__ import annotations

import csv
import sqlite3
from pathlib import Path
from typing import Any

from services.crawler.import_models import ImportIssue, ImportValidationError, LegacyNsfwRow, LegacyReadResult

NSFW_COLUMNS = {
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
}

CSV_REQUIRED_COLUMNS = {"website", "title", "magnet"}


def read_legacy_nsfw_sqlite(path: str | Path, *, original_filename: str) -> LegacyReadResult:
    db_path = Path(path)
    if _read_header(db_path, 16) != b"SQLite format 3\x00":
        raise ImportValidationError("INVALID_IMPORT_FILE", "invalid sqlite header")

    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        table = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='nsfw'").fetchone()
        if not table:
            raise ImportValidationError("INVALID_IMPORT_FILE", "missing nsfw table", details={"table": "nsfw"})
        columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info('nsfw')").fetchall()}
        missing = sorted(NSFW_COLUMNS - columns)
        if missing:
            raise ImportValidationError("INVALID_IMPORT_FILE", "missing nsfw columns", details={"missing_columns": missing})
        return LegacyReadResult(rows=_iter_sqlite_rows(db_path, original_filename=original_filename))
    finally:
        conn.close()


def read_legacy_nsfw_csv(path: str | Path, *, original_filename: str) -> LegacyReadResult:
    csv_path = Path(path)
    csv.field_size_limit(max(csv.field_size_limit(), 128 * 1024 * 1024))
    encoding = _detect_csv_encoding(csv_path)
    warnings: list[ImportIssue] = []
    with csv_path.open(newline="", encoding=encoding) as fh:
        reader = csv.DictReader(fh)
        columns = {str(name or "").strip() for name in (reader.fieldnames or [])}
        missing_required = sorted(CSV_REQUIRED_COLUMNS - columns)
        if missing_required:
            raise ImportValidationError("INVALID_IMPORT_FILE", "missing csv columns", details={"missing_columns": missing_required})
        if "sub_type" not in columns:
            warnings.append(
                ImportIssue(
                    code="MISSING_OPTIONAL_IMPORT_COLUMN",
                    message="missing optional csv column: sub_type",
                    details={"column": "sub_type"},
                )
            )
    return LegacyReadResult(rows=_iter_csv_rows(csv_path, original_filename=original_filename, encoding=encoding), warnings=warnings)


def _detect_csv_encoding(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            with path.open(newline="", encoding=encoding) as fh:
                _ = csv.DictReader(fh).fieldnames
        except UnicodeDecodeError:
            continue
        return encoding
    raise ImportValidationError("INVALID_IMPORT_FILE", "cannot decode csv file")


def _iter_sqlite_rows(path: Path, *, original_filename: str):
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        for index, row in enumerate(conn.execute("SELECT * FROM nsfw ORDER BY rowid"), start=1):
            yield _row_from_mapping(dict(row), row_number=index, original_filename=original_filename)
    finally:
        conn.close()


def _iter_csv_rows(path: Path, *, original_filename: str, encoding: str):
    with path.open(newline="", encoding=encoding) as fh:
        reader = csv.DictReader(fh)
        for index, row in enumerate(reader, start=1):
            yield _row_from_mapping(row, row_number=index, original_filename=original_filename)


def _read_header(path: Path, size: int) -> bytes:
    try:
        with path.open("rb") as fh:
            return fh.read(size)
    except OSError as exc:
        raise ImportValidationError("INVALID_IMPORT_FILE", "cannot read import file") from exc


def _row_from_mapping(data: dict[str, Any], *, row_number: int, original_filename: str) -> LegacyNsfwRow:
    return LegacyNsfwRow(
        row_number=row_number,
        original_filename=original_filename,
        tid=_to_int(data.get("tid")),
        number=_to_text(data.get("number")),
        title=_to_text(data.get("title")),
        publish_date=_to_text(data.get("publish_date")),
        magnet=_to_text(data.get("magnet")),
        preview_images=_to_text(data.get("preview_images")),
        detail_url=_to_text(data.get("detail_url")),
        size=_to_int(data.get("size")),
        section=_to_text(data.get("section")),
        category=_to_text(data.get("category")),
        website=_to_text(data.get("website")),
        create_time=_to_text(data.get("create_time")),
        update_time=_to_text(data.get("update_time")),
        sub_type=_to_text(data.get("sub_type")),
        emby=_to_int(data.get("emby")),
        extra=_extra_fields(data),
    )


def _extra_fields(data: dict[str, Any]) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, value in data.items():
        name = str(key or "").strip()
        if not name or name in NSFW_COLUMNS:
            continue
        text = _to_text(value)
        if text is not None:
            out[name] = text
    return out


def _to_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _to_int(value: Any) -> int | None:
    text = _to_text(value)
    if text is None:
        return None
    try:
        return int(text)
    except ValueError:
        return None
