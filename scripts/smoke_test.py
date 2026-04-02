#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.web_access_tools import (
    add_common_request_arguments,
    add_runtime_override_arguments,
    create_page_service,
    dump_report,
    namespace_to_request,
    runtime_overrides_from_args,
    snapshot_result_dict,
)
from web_access.models import PageRequest, PageSnapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a single web_access page request smoke test")
    add_common_request_arguments(parser, url_positional=True)
    add_runtime_override_arguments(parser)
    return parser


def build_smoke_report(*, request: PageRequest, snapshot: PageSnapshot, elapsed_ms: float) -> dict[str, Any]:
    return {
        "request": {
            "source": request.source,
            "url": request.url,
            "purpose": request.purpose,
            "referer": request.referer,
            "session_key": request.session_key,
            "wait_selector": request.wait_selector,
            "force_mode": request.force_mode,
            "stealth_backend": request.stealth_backend,
            "runtime_hints": dict(request.runtime_hints or {}),
            "metadata": dict(request.metadata or {}),
        },
        "result": snapshot_result_dict(snapshot, elapsed_ms=elapsed_ms),
    }


async def run_smoke(args: argparse.Namespace) -> dict[str, Any]:
    service = create_page_service(overrides=runtime_overrides_from_args(args))
    request = namespace_to_request(args)
    started_at = time.perf_counter()
    try:
        snapshot = await service.open(request)
        report = build_smoke_report(
            request=request,
            snapshot=snapshot,
            elapsed_ms=(time.perf_counter() - started_at) * 1000.0,
        )
        report["service"] = service.report()
        return report
    finally:
        await service.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    report = asyncio.run(run_smoke(args))
    dump_report(report, compact_json=bool(args.json), output_path=str(args.output or ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
