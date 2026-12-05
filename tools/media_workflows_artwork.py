"""Fill in subscription posters, backdrops and years from TMDB, for subscriptions saved before migration 019.

New runs record artwork themselves; this backfills the rest. It runs beside the service (shared maintenance lock, so
not during apply / restore) and reads TMDB_API_KEY from the environment or .env like the service. Only subscriptions
without any artwork are read unless --refresh is given. Prints a JSON summary; the exit code is 1 when TMDB could
not answer for some subscription, those keep what they had.

    PYTHONPATH=. .venv/bin/python3.12 -m tools.media_workflows_artwork backfill --db /data/media_workflows/runtime.db
"""

import argparse
import asyncio
import json
import sqlite3
import sys
from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db
from services.media_workflows.jobs.retention import runtime_maintenance_guard
from services.media_workflows.migrations import check_schema
from services.media_workflows.subscriptions.artwork import backfill_artwork


def _tmdb():
    """The service's TMDB adapter over the shared HTTP client."""
    from integrations.httpx_adapter import HttpxAsyncClientAdapter
    from integrations.media_workflows.tmdb import TmdbAdapter
    from integrations.tmdb_gateway import DefaultTmdbGateway
    from settings.runtime import get_settings
    from settings.timeouts import TimeoutCategory, get_timeout
    from settings.urls import get_tmdb_api_url

    gateway = DefaultTmdbGateway(
        http=HttpxAsyncClientAdapter(), settings=get_settings(), build_api_url=get_tmdb_api_url, timeout_s=get_timeout(TimeoutCategory.TMDB_API)
    )
    return TmdbAdapter(gateway)


async def _backfill(path: Path, refresh: bool) -> dict:
    from core.http import close_http_client

    await check_schema(path)
    db = await Db.open(path)
    try:
        return await backfill_artwork(db, _tmdb(), refresh=refresh)
    finally:
        await db.close()
        await close_http_client()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    backfill = commands.add_parser("backfill", help="Read TMDB details for subscriptions without artwork")
    backfill.add_argument("--db", type=Path, required=True)
    backfill.add_argument("--refresh", action="store_true", help="Read every subscription again, not only those without artwork")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        print("MEDIA_SCHEMA_REQUIRED: 媒体数据库不存在，请先执行迁移", file=sys.stderr)
        return 1
    try:
        with runtime_maintenance_guard(args.db):
            result = asyncio.run(_backfill(args.db, args.refresh))
    except MediaWorkflowError as exc:
        print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.DatabaseError) as exc:
        print(f"Media artwork backfill failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
