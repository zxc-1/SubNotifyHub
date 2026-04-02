#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.benchmark import BenchmarkRun, summarize_benchmark_runs
from scripts.web_access_tools import (
    add_runtime_override_arguments,
    create_page_service,
    dump_report,
    load_structured_file,
    mapping_to_request,
    merge_case,
    runtime_overrides_from_args,
    snapshot_result_dict,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run a regression matrix through web_access")
    parser.add_argument("matrix_path", type=str, help="YAML/JSON regression matrix file")
    parser.add_argument("--stop-on-fail", action="store_true", help="Stop once a case fails")
    add_runtime_override_arguments(parser)
    return parser


def load_matrix_cases(path: str | Path) -> list[dict[str, Any]]:
    raw = load_structured_file(path) or {}
    if isinstance(raw, list):
        defaults: dict[str, Any] = {}
        cases = list(raw)
    elif isinstance(raw, dict):
        defaults = dict(raw.get("defaults") or {})
        cases = list(raw.get("cases") or [])
    else:
        raise ValueError("matrix file must be a mapping or list")

    normalized: list[dict[str, Any]] = []
    for index, raw_case in enumerate(cases, start=1):
        if not isinstance(raw_case, dict):
            raise ValueError(f"case #{index} must be a mapping")
        case = merge_case(defaults, raw_case, index=index)
        if not str(case.get("url") or "").strip():
            raise ValueError(f"case '{case['name']}' missing url")
        if not str(case.get("source") or "").strip():
            raise ValueError(f"case '{case['name']}' missing source")
        if not str(case.get("purpose") or "").strip():
            raise ValueError(f"case '{case['name']}' missing purpose")
        normalized.append(case)
    return normalized


async def run_matrix(args: argparse.Namespace) -> dict[str, Any]:
    service = create_page_service(overrides=runtime_overrides_from_args(args))
    cases = load_matrix_cases(args.matrix_path)
    results: list[BenchmarkRun] = []
    case_rows: list[dict[str, Any]] = []
    try:
        for index, case in enumerate(cases, start=1):
            request = mapping_to_request(case)
            snapshot = await service.open(request)
            results.append(BenchmarkRun(index=index, request_url=request.url, snapshot=snapshot))
            case_rows.append(
                {
                    "index": index,
                    "name": case["name"],
                    "request": {
                        "source": request.source,
                        "url": request.url,
                        "purpose": request.purpose,
                        "session_key": request.session_key,
                        "wait_selector": request.wait_selector,
                    },
                    "result": snapshot_result_dict(snapshot),
                }
            )
            if args.stop_on_fail and not snapshot.ok:
                break
        summary = summarize_benchmark_runs(results)
        report = {
            "summary": summary["totals"],
            "mode_distribution": summary["mode_distribution"],
            "page_state_distribution": summary["page_state_distribution"],
            "stealth_backend_distribution": summary["stealth_backend_distribution"],
            "cases": case_rows,
            "service": service.report(),
        }
        return report
    finally:
        await service.close()


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    report = asyncio.run(run_matrix(args))
    dump_report(report, compact_json=bool(args.json), output_path=str(args.output or ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
