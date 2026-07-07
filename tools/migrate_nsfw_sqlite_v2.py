from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from services.crawler.import_mapper import build_import_identity, canonicalize_import_source
from services.crawler.import_models import LegacyNsfwRow

BTIH_RE = re.compile(r"btih:([a-fA-F0-9]{40})")
DDL_PATH = Path(__file__).resolve().parents[1] / "crawler" / "db" / "ddl_sqlite.sql"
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


@dataclass(slots=True)
class MigrationReport:
    source_rows: int
    article_rows: int
    article_meta_rows: int
    article_flags_rows: int
    duplicate_source_magnet_groups: int
    public_next_db: str
    crawler_next_db: str
    applied: bool


def migrate_nsfw_sqlite_v2(
    *,
    nsfw_db: str | Path,
    public_db: str | Path,
    backup_dir: str | Path,
    crawler_db: str | Path | None = None,
    dry_run: bool = False,
    apply: bool = False,
) -> MigrationReport:
    if bool(dry_run) == bool(apply):
        raise ValueError("choose exactly one mode: dry_run or apply")

    nsfw_path = Path(nsfw_db)
    public_path = Path(public_db)
    backup_path = Path(backup_dir)
    if not nsfw_path.exists():
        raise FileNotFoundError(f"nsfw_db not found: {nsfw_path}")

    rows = _read_source_rows(nsfw_path)
    duplicate_source_magnet_groups = _validate_source_rows(rows)

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if apply:
        public_next = public_path.with_name(f"{public_path.name}.next")
    else:
        backup_path.mkdir(parents=True, exist_ok=True)
        public_next = backup_path / f"{timestamp}-public.dry-run.next.db"

    _remove_sqlite_files(public_next)
    public_next.parent.mkdir(parents=True, exist_ok=True)

    report = _build_next_databases(
        rows=rows,
        public_next=public_next,
        duplicate_source_magnet_groups=duplicate_source_magnet_groups,
    )

    if apply:
        backup_path.mkdir(parents=True, exist_ok=True)
        _backup_sqlite_file(public_path, backup_path, timestamp, "public")
        public_path.parent.mkdir(parents=True, exist_ok=True)
        os.replace(public_next, public_path)
        _remove_sqlite_sidecars(public_next)
        report.applied = True

    return report


def _connect_readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _read_source_rows(path: Path) -> list[dict[str, Any]]:
    with _connect_readonly(path) as conn:
        table = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='nsfw'").fetchone()
        if not table:
            raise ValueError("missing_source_table:nsfw")
        columns = {str(row["name"]) for row in conn.execute("PRAGMA table_info('nsfw')").fetchall()}
        missing = sorted(NSFW_COLUMNS - columns)
        if missing:
            raise ValueError(f"missing_source_columns:{','.join(missing)}")
        return [dict(row) for row in conn.execute("SELECT * FROM nsfw ORDER BY rowid").fetchall()]


def _validate_source_rows(rows: list[dict[str, Any]]) -> int:
    detail_urls: dict[str, int] = {}
    source_tids: dict[tuple[str, int], int] = {}
    source_magnets: dict[tuple[str, str], int] = {}

    for index, row in enumerate(rows, start=1):
        title = _clean_text(row.get("title"))
        magnet = _clean_text(row.get("magnet"))
        source_raw = _clean_text(row.get("website"))
        if not title:
            raise ValueError(f"empty_required:title:row={index}")
        if not magnet:
            raise ValueError(f"empty_required:magnet:row={index}")
        if not source_raw:
            raise ValueError(f"empty_required:website:row={index}")
        try:
            source = canonicalize_import_source(source_raw)
        except Exception as exc:
            raise ValueError(f"invalid_import_source:row={index}") from exc

        identity = build_import_identity(_legacy_import_row(row))

        detail_url = _clean_text(row.get("detail_url"))
        if detail_url:
            detail_urls[detail_url] = detail_urls.get(detail_url, 0) + 1

        for tid in identity.source_tid_candidates:
            key = (source, tid)
            source_tids[key] = source_tids.get(key, 0) + 1

        source_magnet_key = (source, magnet)
        source_magnets[source_magnet_key] = source_magnets.get(source_magnet_key, 0) + 1

    if any(count > 1 for count in detail_urls.values()):
        raise ValueError("duplicate_detail_url")
    if any(count > 1 for count in source_tids.values()):
        raise ValueError("duplicate_source_tid")
    return sum(1 for count in source_magnets.values() if count > 1)


def _build_next_databases(
    *,
    rows: list[dict[str, Any]],
    public_next: Path,
    duplicate_source_magnet_groups: int,
) -> MigrationReport:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("ATTACH DATABASE ? AS public", (str(public_next),))
        conn.executescript(_public_schema_sql())

        for row in rows:
            article_id = _insert_article(conn, row)
            _insert_article_meta(conn, article_id, row)
            _insert_article_flags(conn, article_id, row)
            _touch_section(conn, row)

        counts = _validate_next_databases(conn, expected_rows=len(rows))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return MigrationReport(
        source_rows=len(rows),
        article_rows=counts["article"],
        article_meta_rows=counts["article_meta"],
        article_flags_rows=counts["article_flags"],
        duplicate_source_magnet_groups=duplicate_source_magnet_groups,
        public_next_db=str(public_next),
        crawler_next_db="",
        applied=False,
    )


def _insert_article(conn: sqlite3.Connection, row: dict[str, Any]) -> int:
    created_at = _clean_text(row.get("create_time")) or None
    updated_at = _clean_text(row.get("update_time")) or created_at
    cur = conn.execute(
        """
        INSERT INTO public.article (
          tid, source, title, publish_date, magnet, magnet_hash, preview_images,
          detail_url, size, section, category, sub_type, number, first_seen_at,
          last_seen_at, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP),
                COALESCE(?, CURRENT_TIMESTAMP), COALESCE(?, CURRENT_TIMESTAMP),
                COALESCE(?, CURRENT_TIMESTAMP))
        """,
        (
            _coerce_int(row.get("tid")),
            _legacy_source(row),
            _clean_text(row.get("title")),
            _clean_text(row.get("publish_date")) or None,
            _clean_text(row.get("magnet")),
            _extract_btih(row.get("magnet")),
            _normalize_preview_images(row.get("preview_images")),
            _clean_text(row.get("detail_url")) or None,
            _coerce_int(row.get("size")),
            _clean_text(row.get("section")) or None,
            _clean_text(row.get("category")) or None,
            _clean_text(row.get("sub_type")) or None,
            _clean_text(row.get("number")) or None,
            created_at,
            updated_at,
            created_at,
            updated_at,
        ),
    )
    return int(cur.lastrowid)


def _insert_article_meta(conn: sqlite3.Connection, article_id: int, row: dict[str, Any]) -> None:
    raw = _extra_meta_fields(row)
    raw["article_identity"] = _article_identity_meta(row)
    conn.execute(
        """
        INSERT INTO public.article_meta (article_id, raw, updated_at)
        VALUES (?, ?, COALESCE(?, CURRENT_TIMESTAMP))
        """,
        (
            article_id,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
            _clean_text(row.get("update_time")) or None,
        ),
    )


def _insert_article_flags(conn: sqlite3.Connection, article_id: int, row: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO public.article_flags (article_id, emby, created_at, updated_at)
        VALUES (?, ?, COALESCE(?, CURRENT_TIMESTAMP), COALESCE(?, CURRENT_TIMESTAMP))
        """,
        (
            article_id,
            1 if (_coerce_int(row.get("emby")) or 0) else 0,
            _clean_text(row.get("create_time")) or None,
            _clean_text(row.get("update_time")) or None,
        ),
    )


def _touch_section(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    source = _legacy_source(row)
    section = _clean_text(row.get("section"))
    if not source or not section:
        return
    conn.execute(
        """
        INSERT INTO public.crawler_section (source, name, last_seen_at)
        VALUES (?, ?, COALESCE(?, CURRENT_TIMESTAMP))
        ON CONFLICT (source, name) DO UPDATE SET last_seen_at = excluded.last_seen_at
        """,
        (source, section, _clean_text(row.get("update_time")) or None),
    )


def _validate_next_databases(conn: sqlite3.Connection, *, expected_rows: int) -> dict[str, int]:
    counts = {
        "article": _count(conn, "public.article"),
        "article_meta": _count(conn, "public.article_meta"),
        "article_flags": _count(conn, "public.article_flags"),
    }
    if counts["article"] != expected_rows:
        raise ValueError(f"article_count_mismatch:{counts['article']}!={expected_rows}")
    if counts["article_meta"] != expected_rows:
        raise ValueError(f"article_meta_count_mismatch:{counts['article_meta']}!={expected_rows}")
    if counts["article_flags"] != expected_rows:
        raise ValueError(f"article_flags_count_mismatch:{counts['article_flags']}!={expected_rows}")

    public_fk = conn.execute("PRAGMA public.foreign_key_check").fetchall()
    if public_fk:
        raise ValueError("foreign_key_check_failed")
    return counts


def _public_schema_sql() -> str:
    ddl = DDL_PATH.read_text(encoding="utf-8")
    marker = "\nCREATE TABLE IF NOT EXISTS crawler."
    if marker not in ddl:
        raise ValueError("crawler_schema_marker_not_found")
    return ddl.split(marker, 1)[0]


def _extra_meta_fields(row: dict[str, Any]) -> dict[str, Any]:
    raw: dict[str, Any] = {}
    for key, value in row.items():
        if key in NSFW_COLUMNS or key.startswith("__"):
            continue
        if value is None:
            continue
        if isinstance(value, str):
            value = value.strip()
            if not value:
                continue
        raw[str(key)] = value
    return raw


def _article_identity_meta(row: dict[str, Any]) -> dict[str, object]:
    identity = build_import_identity(_legacy_import_row(row))
    return {
        "canonical_detail_url": identity.identity_canonical_detail_url,
        "legacy_detail_url": identity.stored_detail_url,
        "source_tid_candidates": identity.source_tid_candidates,
    }


def _legacy_import_row(row: dict[str, Any]) -> LegacyNsfwRow:
    return LegacyNsfwRow(
        row_number=int(row.get("__row_number") or 0),
        original_filename="nsfw.db",
        tid=_coerce_int(row.get("tid")),
        number=_clean_text(row.get("number")) or None,
        title=_clean_text(row.get("title")) or None,
        publish_date=_clean_text(row.get("publish_date")) or None,
        magnet=_clean_text(row.get("magnet")) or None,
        preview_images=_clean_text(row.get("preview_images")) or None,
        detail_url=_clean_text(row.get("detail_url")) or None,
        size=_coerce_int(row.get("size")),
        section=_clean_text(row.get("section")) or None,
        category=_clean_text(row.get("category")) or None,
        website=_clean_text(row.get("website")) or None,
        create_time=_clean_text(row.get("create_time")) or None,
        update_time=_clean_text(row.get("update_time")) or None,
        sub_type=_clean_text(row.get("sub_type")) or None,
        emby=_coerce_int(row.get("emby")),
        extra=_extra_meta_fields(row),
    )


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _normalize_preview_images(value: Any) -> str:
    if value is None:
        return "[]"
    if isinstance(value, list):
        return _json_list(value)
    text = str(value).strip()
    if not text:
        return "[]"
    try:
        loaded = json.loads(text)
    except Exception:
        return _json_list([text])
    if isinstance(loaded, list):
        return _json_list(loaded)
    if isinstance(loaded, str) and loaded.strip():
        return _json_list([loaded])
    return "[]"


def _json_list(values: Iterable[Any]) -> str:
    out = [str(value).strip() for value in values if str(value).strip()]
    return json.dumps(out, ensure_ascii=False)


def _extract_btih(value: Any) -> str | None:
    match = BTIH_RE.search(str(value or ""))
    return match.group(1).lower() if match else None


def _legacy_source(row: dict[str, Any]) -> str:
    return canonicalize_import_source(_clean_text(row.get("website")))


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _coerce_int(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except Exception:
        return None


def _backup_sqlite_file(path: Path, backup_dir: Path, timestamp: str, label: str) -> None:
    if not path.exists():
        return
    backup_base = backup_dir / f"{timestamp}-{label}.db"
    shutil.copy2(path, backup_base)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{path}{suffix}")
        if sidecar.exists():
            shutil.copy2(sidecar, backup_dir / f"{timestamp}-{label}.db{suffix}")


def _remove_sqlite_files(path: Path) -> None:
    if path.exists():
        path.unlink()
    _remove_sqlite_sidecars(path)


def _remove_sqlite_sidecars(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{path}{suffix}")
        if sidecar.exists():
            sidecar.unlink()


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Migrate legacy nsfw.db rows into SQLite V2 public database.")
    parser.add_argument("--nsfw-db", required=True, type=Path)
    parser.add_argument("--public-db", required=True, type=Path)
    parser.add_argument("--crawler-db", required=False, type=Path, help="Deprecated; accepted for old commands but not modified.")
    parser.add_argument("--backup-dir", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    report = migrate_nsfw_sqlite_v2(
        nsfw_db=args.nsfw_db,
        public_db=args.public_db,
        crawler_db=args.crawler_db,
        backup_dir=args.backup_dir,
        dry_run=args.dry_run,
        apply=args.apply,
    )
    print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
