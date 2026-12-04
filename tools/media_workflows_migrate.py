"""Explicit schema check, migration and backup for the native media database."""

import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.migrations import apply_migrations, backup_database, check_schema


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "apply", "backup"):
        command = commands.add_parser(name)
        command.add_argument("--db", type=Path, required=True)
        if name == "backup":
            command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "backup":
            backup_database(args.db, args.output)
            print(json.dumps({"backup": str(args.output)}))
        else:
            fn = apply_migrations if args.command == "apply" else check_schema
            report = asyncio.run(fn(args.db))
            print(json.dumps({"applied": report.applied, "current_version": report.current_version}))
    except MediaWorkflowError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.DatabaseError) as exc:
        print(f"Media database {args.command} failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
