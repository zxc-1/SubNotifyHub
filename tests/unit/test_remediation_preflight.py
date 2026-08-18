from __future__ import annotations

import json
import sqlite3
from argparse import Namespace
from pathlib import Path

from tools import remediation_preflight as preflight


def _db(path: Path, statements: list[str]) -> None:
    with sqlite3.connect(path) as conn:
        for statement in statements:
            conn.execute(statement)
        conn.commit()


def _args(tmp_path: Path, *, require_v2: bool = False) -> Namespace:
    crawler = tmp_path / "crawler.db"
    public = tmp_path / "public.db"
    dedup = tmp_path / "dedup.db"
    _db(crawler, ["CREATE TABLE schema_migrations (id TEXT)", "CREATE TABLE crawler_delivery_tasks (id TEXT, status TEXT)"])
    _db(public, ["CREATE TABLE article (id INTEGER)", "CREATE TABLE article_flags (id INTEGER)"])
    _db(dedup, ["CREATE TABLE scan_results (id INTEGER)"])
    media = tmp_path / "media"
    media.mkdir()
    quarantine = tmp_path / "quarantine"
    return Namespace(
        crawler_db=str(crawler),
        public_db=str(public),
        dedup_db=str(dedup),
        media_root=[str(media)],
        quarantine_root=str(quarantine),
        require_v2=require_v2,
        json=str(tmp_path / "report.json"),
    )


def test_preflight_checks_are_read_only_and_writes_report(tmp_path: Path) -> None:
    args = _args(tmp_path)
    assert preflight.run(args) == 0
    report = json.loads(Path(args.json).read_text(encoding="utf-8"))
    assert report["checks"]["check_database_exists"]["ok"] is True
    assert report["checks"]["check_required_tables"]["ok"] is True


def test_pending_task_without_id_fails_gate(tmp_path: Path) -> None:
    args = _args(tmp_path)
    with sqlite3.connect(args.crawler_db) as conn:
        conn.execute("INSERT INTO crawler_delivery_tasks (id, status) VALUES ('', 'pending')")
        conn.commit()
    assert preflight.run(args) == 2
    report = json.loads(Path(args.json).read_text(encoding="utf-8"))
    result = report["checks"]["check_pending_delivery_tasks_have_ids"]
    assert result["ok"] is False
    assert result["code"] == "TASK_ID_MISSING"


def test_require_v2_reports_missing_migration_tables(tmp_path: Path) -> None:
    args = _args(tmp_path, require_v2=True)
    assert preflight.run(args) == 2
    report = json.loads(Path(args.json).read_text(encoding="utf-8"))
    result = report["checks"]["check_required_tables"]
    assert result["ok"] is False
    assert "strm_catalog" in result["details"]["missing"]["dedup"]
