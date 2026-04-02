#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import asyncio
import sys
from collections import Counter
from dataclasses import dataclass, replace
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
    percentile,
    runtime_overrides_from_args,
    snapshot_result_dict,
)
from web_access.models import PageSnapshot


@dataclass(slots=True)
class BenchmarkRun:
    index: int
    request_url: str
    snapshot: PageSnapshot


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Benchmark one web_access request repeatedly")
    add_common_request_arguments(parser, url_positional=True)
    add_runtime_override_arguments(parser)
    parser.add_argument("--iterations", type=int, default=3, help="Number of benchmark runs")
    parser.add_argument("--isolate-session", action="store_true", help="Suffix the session_key per run to force cold sessions")
    return parser


def summarize_benchmark_runs(results: list[BenchmarkRun]) -> dict[str, Any]:
    latencies = [float(run.snapshot.metadata.get("timing_total_ms") or 0.0) for run in results]
    total = len(results)
    success = sum(1 for run in results if run.snapshot.ok)
    mode_distribution = Counter(str(run.snapshot.mode or "") for run in results if str(run.snapshot.mode or ""))
    page_state_distribution = Counter(str(run.snapshot.page_state or "") for run in results if str(run.snapshot.page_state or ""))
    stealth_backend_distribution = Counter(
        str(run.snapshot.metadata.get("stealth_backend") or "") for run in results if str(run.snapshot.metadata.get("stealth_backend") or "")
    )
    return {
        "totals": {
            "total": total,
            "success_rate": round(float(success) / float(total), 4) if total else 0.0,
            "latency_p50_ms": percentile(latencies, 0.5),
            "latency_p95_ms": percentile(latencies, 0.95),
            "latency_max_ms": round(max(latencies), 3) if latencies else 0.0,
        },
        "mode_distribution": dict(mode_distribution),
        "page_state_distribution": dict(page_state_distribution),
        "stealth_backend_distribution": dict(stealth_backend_distribution),
        "runs": [
            {
                "index": run.index,
                "url": run.request_url,
                **snapshot_result_dict(run.snapshot),
            }
            for run in results
        ],
    }


async def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    service = create_page_service(overrides=runtime_overrides_from_args(args))
    base_request = namespace_to_request(args)
    results: list[BenchmarkRun] = []
    try:
        for index in range(1, max(1, int(args.iterations)) + 1):
            request = base_request
            if args.isolate_session and base_request.session_key:
                request = replace(base_request, session_key=f"{base_request.session_key}:run{index}")
            snapshot = await service.open(request)
            results.append(BenchmarkRun(index=index, request_url=request.url, snapshot=snapshot))
        report = summarize_benchmark_runs(results)
        report["request"] = {
            "source": base_request.source,
            "url": base_request.url,
            "purpose": base_request.purpose,
            "session_key": base_request.session_key,
            "iterations": max(1, int(args.iterations)),
            "isolate_session": bool(args.isolate_session),
        }
        report["service"] = service.report()
        return report
    finally:
        await service.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    report = asyncio.run(run_benchmark(args))
    dump_report(report, compact_json=bool(args.json), output_path=str(args.output or ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
