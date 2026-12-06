"""Schema check, migration, backup and restore for the native media database, for troubleshooting.

The service prepares the database itself at start (services.media_workflows.migration_backup.prepare_database). apply
does the same by hand: with migrations pending it takes the exclusive maintenance lock, so it refuses to run while the
service has the database open, and writes the database and keyring.json, as one batch, into backups/ beside the
database first. restore puts such a batch back (see docs/superpowers/runbooks/native-media-backend.md).
"""

import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows import migrations
from services.media_workflows.jobs.retention import offline_maintenance_guard
from services.media_workflows.migration_backup import prepare_database, restore_backup
from services.media_workflows.migrations import backup_database, check_schema


def _apply(db: Path) -> dict:
    prepared = prepare_database(db)
    if prepared is None:
        return {"applied": [], "current_version": len(migrations.SCRIPTS), "backup": None}
    return {"applied": prepared.applied, "current_version": prepared.current_version, "backup": str(prepared.backup) if prepared.backup else None}


def _restore(db: Path, batch: Path) -> dict:
    if not db.parent.is_dir():
        raise MediaWorkflowError("MEDIA_SCHEMA_REQUIRED", "媒体数据库目录不存在")
    with offline_maintenance_guard(db):
        return restore_backup(db, batch)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "apply", "backup", "restore"):
        command = commands.add_parser(name)
        command.add_argument("--db", type=Path, required=True)
        if name == "backup":
            command.add_argument("--output", type=Path, required=True)
        if name == "restore":
            command.add_argument("--backup", type=Path, required=True, help="A batch directory that apply wrote into backups/")
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            backup_database(args.db, args.output)
            result = {"backup": str(args.output)}
        elif args.command == "apply":
            result = _apply(args.db)
        elif args.command == "restore":
            result = _restore(args.db, args.backup)
        else:
            report = asyncio.run(check_schema(args.db))
            result = {"applied": report.applied, "current_version": report.current_version}
        print(json.dumps(result, ensure_ascii=False))
    except MediaWorkflowError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.DatabaseError) as exc:
        print(f"Media database {args.command} failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
