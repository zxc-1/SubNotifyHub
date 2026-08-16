"""Read-only release gate for the three runtime SQLite databases."""

from __future__ import annotations

import argparse
import json
import sqlite3
from argparse import Namespace
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True, slots=True)
class CheckResult:
    ok: bool
    code: str
    details: dict[str, object]


def _database_paths(args: Namespace) -> dict[str, Path]:
    return {
        "crawler": Path(args.crawler_db).expanduser(),
        "public": Path(args.public_db).expanduser(),
        "dedup": Path(args.dedup_db).expanduser(),
    }


def _connect_read_only(path: Path) -> sqlite3.Connection:
    # URI mode=ro makes accidental writes fail at the SQLite layer.
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=ON")
    return conn


def _media_roots(args: Namespace) -> list[Path]:
    raw = getattr(args, "media_root", [])
    if isinstance(raw, (str, Path)):
        raw = [raw]
    return [Path(value).expanduser() for value in raw]


def check_database_exists(args: Namespace) -> CheckResult:
    paths = _database_paths(args)
    missing = {name: str(path) for name, path in paths.items() if not path.is_file()}
    return CheckResult(not missing, "DB_MISSING" if missing else "OK", {"missing": missing})


def check_sqlite_integrity(args: Namespace) -> CheckResult:
    results: dict[str, str] = {}
    for name, path in _database_paths(args).items():
        if not path.is_file():
            results[name] = "missing"
            continue
        try:
            with _connect_read_only(path) as conn:
                results[name] = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
        except sqlite3.DatabaseError as exc:
            results[name] = f"error:{type(exc).__name__}"
    ok = bool(results) and all(value == "ok" for value in results.values())
    return CheckResult(ok, "SQLITE_INTEGRITY_FAILED" if not ok else "OK", {"results": results})


def check_required_tables(args: Namespace) -> CheckResult:
    required: dict[str, set[str]] = {
        "crawler": {"crawler_delivery_tasks", "schema_migrations"},
        "public": {"article", "article_flags"},
        "dedup": {"scan_results"},
    }
    if bool(getattr(args, "require_v2", False)):
        required["dedup"].update(
            {
                "strm_catalog",
                "dedup_result_groups",
                "dedup_result_files",
                "dedup_index_state",
                "dedup_clean_plans",
                "dedup_clean_steps",
                "remediation_schema_migrations",
            }
        )
    missing: dict[str, list[str]] = {}
    for name, path in _database_paths(args).items():
        if not path.is_file():
            missing[name] = sorted(required[name])
            continue
        try:
            with _connect_read_only(path) as conn:
                rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            actual = {str(row[0]) for row in rows}
        except sqlite3.DatabaseError:
            missing[name] = sorted(required[name])
            continue
        absent = sorted(required[name] - actual)
        if absent:
            missing[name] = absent
    return CheckResult(not missing, "REQUIRED_TABLE_MISSING" if missing else "OK", {"missing": missing})


def check_media_roots_are_absolute(args: Namespace) -> CheckResult:
    roots = _media_roots(args)
    bad = [str(root) for root in roots if not root.is_absolute()]
    missing = [str(root) for root in roots if root.is_absolute() and not root.is_dir()]
    ok = bool(roots) and not bad and not missing
    code = "MEDIA_ROOT_NOT_ABSOLUTE" if bad or not roots else ("MEDIA_ROOT_MISSING" if missing else "OK")
    return CheckResult(ok, code, {"bad": bad, "missing": missing, "count": len(roots)})


def check_quarantine_root_is_outside_media_roots(args: Namespace) -> CheckResult:
    raw_quarantine = Path(args.quarantine_root).expanduser()
    if not raw_quarantine.is_absolute():
        return CheckResult(False, "QUARANTINE_ROOT_NOT_ABSOLUTE", {"path": str(raw_quarantine)})
    quarantine = raw_quarantine.resolve(strict=False)
    roots = [root.resolve(strict=False) for root in _media_roots(args)]
    inside = [str(root) for root in roots if quarantine == root or quarantine.is_relative_to(root)]
    return CheckResult(not inside, "QUARANTINE_INSIDE_MEDIA_ROOT" if inside else "OK", {"inside": inside})


def check_quarantine_same_filesystem(args: Namespace) -> CheckResult:
    quarantine = Path(args.quarantine_root).expanduser().resolve(strict=False)
    if not quarantine.is_absolute():
        return CheckResult(False, "QUARANTINE_ROOT_NOT_ABSOLUTE", {"path": str(quarantine)})
    try:
        if not quarantine.exists() and not quarantine.parent.exists():
            return CheckResult(False, "QUARANTINE_PARENT_MISSING", {"path": str(quarantine.parent)})
        quarantine_device = (quarantine if quarantine.exists() else quarantine.parent).stat().st_dev
        mismatched: list[str] = []
        for root in _media_roots(args):
            if not root.is_dir():
                return CheckResult(False, "MEDIA_ROOT_MISSING", {"path": str(root)})
            if root.stat().st_dev != quarantine_device:
                mismatched.append(str(root))
    except OSError as exc:
        return CheckResult(False, "FILESYSTEM_STAT_FAILED", {"exception": type(exc).__name__})
    return CheckResult(not mismatched, "QUARANTINE_CROSS_DEVICE" if mismatched else "OK", {"mismatched": mismatched})


def check_pending_delivery_tasks_have_ids(args: Namespace) -> CheckResult:
    crawler_db = _database_paths(args)["crawler"]
    if not crawler_db.is_file():
        return CheckResult(False, "DB_MISSING", {"database": "crawler"})
    try:
        with _connect_read_only(crawler_db) as conn:
            columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(crawler_delivery_tasks)").fetchall()}
            if "id" not in columns:
                return CheckResult(False, "TASK_ID_COLUMN_MISSING", {"table": "crawler_delivery_tasks"})
            if "status" not in columns:
                return CheckResult(False, "TASK_STATUS_COLUMN_MISSING", {"table": "crawler_delivery_tasks"})
            count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM crawler_delivery_tasks WHERE status IN ('pending','running','submitted') AND (id IS NULL OR id='')"
                ).fetchone()[0]
            )
    except sqlite3.DatabaseError as exc:
        return CheckResult(False, "PREFLIGHT_DB_QUERY_FAILED", {"exception": type(exc).__name__})
    return CheckResult(count == 0, "TASK_ID_MISSING" if count else "OK", {"count": count})


CHECKS: list[Callable[[Namespace], CheckResult]] = [
    check_database_exists,
    check_sqlite_integrity,
    check_required_tables,
    check_media_roots_are_absolute,
    check_quarantine_root_is_outside_media_roots,
    check_quarantine_same_filesystem,
    check_pending_delivery_tasks_have_ids,
]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crawler-db", required=True)
    parser.add_argument("--public-db", required=True)
    parser.add_argument("--dedup-db", required=True)
    parser.add_argument("--media-root", action="append", required=True)
    parser.add_argument("--quarantine-root", required=True)
    parser.add_argument("--require-v2", action="store_true")
    parser.add_argument("--json", required=True)
    return parser


def run(args: Namespace) -> int:
    report: dict[str, object] = {
        "databases": {name: str(path) for name, path in _database_paths(args).items()},
        "checks": {},
    }
    checks_report = report["checks"]
    assert isinstance(checks_report, dict)
    all_ok = True
    for check in CHECKS:
        try:
            result = check(args)
        except (OSError, sqlite3.DatabaseError, ValueError, TypeError) as exc:
            result = CheckResult(False, "PREFLIGHT_CHECK_FAILED", {"exception": type(exc).__name__})
        checks_report[check.__name__] = asdict(result)
        all_ok = all_ok and result.ok
    output = Path(args.json).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return 0 if all_ok else 2


if __name__ == "__main__":
    raise SystemExit(run(build_parser().parse_args()))
