"""Inspect and apply native media retention."""

import argparse
import asyncio
import json
from contextlib import ExitStack
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.jobs.retention import RetentionService, offline_maintenance_guard
from services.media_workflows.migrations import _required as _schema_required


async def _run(args: argparse.Namespace) -> dict:
    with ExitStack() as stack:
        if args.action == "retention-apply":
            try:
                stack.enter_context(offline_maintenance_guard(args.db))
            except FileNotFoundError as exc:
                raise _schema_required() from exc
        db = await Db.open(args.db)
        try:
            retention = RetentionService(db)
            if args.action == "status":
                return await retention.status()
            if args.action == "retention-preview":
                return await retention.preview()
            return await retention.apply(args.digest)
        finally:
            await db.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("status", "retention-preview", "retention-apply"):
        command = actions.add_parser(action)
        command.add_argument("--db", type=Path, required=True)
        if action == "retention-apply":
            command.add_argument("--digest", required=True)
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(_run(args))
    except MediaWorkflowError as exc:
        print(json.dumps({"code": exc.code, "message": exc.message}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
