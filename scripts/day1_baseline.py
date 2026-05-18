#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.runtime_env import get_data_fallback_root


@dataclass
class ReplayStats:
    name: str
    total_requests: int
    accepted: int
    duplicate: int
    queue_full: int
    failed: int
    notifier_calls: int
    duration_sec: float


class FakeNotifier:
    def __init__(self) -> None:
        self.calls = 0

    async def send(self, _content: Any) -> None:
        self.calls += 1


def _debug_output_root() -> Path:
    return get_data_fallback_root() / "baseline" / "day1"


def sample_payload(item_id: str) -> dict[str, Any]:
    return {
        "Event": "library.new",
        "LibraryName": "Movies",
        "Item": {
            "Id": item_id,
            "Type": "Movie",
            "Name": f"Baseline-{item_id}",
        },
    }


def parse_api_status(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    data = body.get("data")
    if not isinstance(data, dict):
        return ""
    return str(data.get("status") or "").strip().upper()


def parse_error_code(body: Any) -> str:
    if not isinstance(body, dict):
        return ""
    err = body.get("error")
    if not isinstance(err, dict):
        return ""
    return str(err.get("code") or "").strip().upper()


def compact_health_snapshot(health_body: Any) -> dict[str, Any]:
    if not isinstance(health_body, dict):
        return {}
    payload = health_body.get("data") if isinstance(health_body.get("data"), dict) else health_body
    worker = payload.get("worker") if isinstance(payload, dict) and isinstance(payload.get("worker"), dict) else {}
    metrics = payload.get("metrics") if isinstance(payload, dict) and isinstance(payload.get("metrics"), dict) else {}
    counters = metrics.get("counters") if isinstance(metrics.get("counters"), dict) else {}
    hists = metrics.get("hists") if isinstance(metrics.get("hists"), dict) else {}

    counter_keys = [
        "enqueue_success",
        "enqueue_duplicate_dropped",
        "enqueue_full",
        "enqueue_dropped",
        "notify_success",
        "notify_retry_scheduled",
        "notify_failed_permanent",
        "notify_deadletter_written",
        'external_error_total{service="telegram"}',
        'external_error_total{service="tmdb"}',
    ]
    hist_keys = ["queue_wait_ms", "queue_total_delay_ms", "notify_handle_ms", "enqueue_put_ms"]

    return {
        "worker": worker,
        "counters": {k: counters.get(k, 0) for k in counter_keys},
        "hists": {k: hists.get(k, {}) for k in hist_keys},
    }


def replay_round(
    *,
    app: Any,
    unique_events: int,
    duplicate_events: int,
    duplicate_source_mod: int,
    settle_timeout_sec: float,
    name: str,
) -> tuple[ReplayStats, dict[str, Any]]:
    notifier = FakeNotifier()
    accepted = 0
    duplicate = 0
    queue_full = 0
    failed = 0
    total = 0

    t0 = time.monotonic()
    with TestClient(app) as client:
        client.app.state.notifier = notifier

        for i in range(unique_events):
            total += 1
            resp = client.post("/emby/webhook", json=sample_payload(f"item-{i:04d}"))
            body = resp.json()
            status = parse_api_status(body)
            if resp.status_code == 200 and status == "ACCEPTED":
                accepted += 1
            elif resp.status_code == 200 and status == "DUPLICATE":
                duplicate += 1
            elif resp.status_code == 503 and parse_error_code(body) == "QUEUE_FULL":
                queue_full += 1
            else:
                failed += 1

        base = max(1, duplicate_source_mod)
        for i in range(duplicate_events):
            total += 1
            item_id = f"item-{(i % base):04d}"
            resp = client.post("/emby/webhook", json=sample_payload(item_id))
            body = resp.json()
            status = parse_api_status(body)
            if resp.status_code == 200 and status == "ACCEPTED":
                accepted += 1
            elif resp.status_code == 200 and status == "DUPLICATE":
                duplicate += 1
            elif resp.status_code == 503 and parse_error_code(body) == "QUEUE_FULL":
                queue_full += 1
            else:
                failed += 1

        deadline = time.monotonic() + max(0.2, settle_timeout_sec)
        while notifier.calls < accepted and time.monotonic() < deadline:
            time.sleep(0.05)

        health_body = client.get("/health").json()

    elapsed = time.monotonic() - t0
    stats = ReplayStats(
        name=name,
        total_requests=total,
        accepted=accepted,
        duplicate=duplicate,
        queue_full=queue_full,
        failed=failed,
        notifier_calls=notifier.calls,
        duration_sec=round(elapsed, 3),
    )
    return stats, compact_health_snapshot(health_body)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Day 1 baseline: webhook replay + restart drill")
    parser.add_argument("--events", type=int, default=100, help="Unique webhook events in phase 1")
    parser.add_argument("--duplicates", type=int, default=20, help="Duplicate webhook events in phase 1")
    parser.add_argument("--post-restart-duplicates", type=int, default=20, help="Duplicate webhook events after restart")
    parser.add_argument("--duplicate-source-mod", type=int, default=10, help="Duplicate replay ID range size")
    parser.add_argument("--settle-timeout-sec", type=float, default=4.0, help="Wait time for async worker settle")
    parser.add_argument(
        "--report-file",
        type=str,
        default="",
        help="Output JSON file path, default: data/baseline/day1-baseline-<timestamp>.json",
    )
    return parser


def prepare_env_defaults() -> dict[str, str]:
    debug_root = _debug_output_root()
    defaults = {
        "APP_ROLE": "all",
        "LOG_LEVEL": "ERROR",
        "NOTIFIER_DRY_RUN": "1",
        "NOTIFIER_WORKER_CONCURRENCY": "1",
        "NOTIFIER_MAX_QUEUE_SIZE": "200",
        "NOTIFIER_ENQUEUE_TIMEOUT": "1",
        "FORWARD_BRIDGE_ENABLED": "0",
        "CRAWLER_ENABLED": "0",
        "TG_BOT_DB_PATH": str(debug_root / "tg_bot.db"),
    }
    for key, value in defaults.items():
        os.environ.setdefault(key, value)
    return defaults


def report_path_from_args(raw: str) -> Path:
    if raw.strip():
        return Path(raw.strip())
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return _debug_output_root() / f"day1-baseline-{stamp}.json"


def reset_runtime_settings() -> None:
    from settings.runtime import reload_settings, set_settings

    set_settings(None)
    reload_settings()


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    defaults = prepare_env_defaults()

    reset_runtime_settings()
    from core.bootstrap import create_app

    phase1_stats, phase1_health = replay_round(
        app=create_app(),
        unique_events=max(0, args.events),
        duplicate_events=max(0, args.duplicates),
        duplicate_source_mod=max(1, args.duplicate_source_mod),
        settle_timeout_sec=max(0.2, args.settle_timeout_sec),
        name="phase1_before_restart",
    )

    t_restart_begin = time.monotonic()
    reset_runtime_settings()
    phase2_stats, phase2_health = replay_round(
        app=create_app(),
        unique_events=0,
        duplicate_events=max(0, args.post_restart_duplicates),
        duplicate_source_mod=max(1, args.duplicate_source_mod),
        settle_timeout_sec=max(0.2, args.settle_timeout_sec),
        name="phase2_after_restart",
    )
    restart_recover_ms = round((time.monotonic() - t_restart_begin) * 1000.0, 2)

    total_requests = phase1_stats.total_requests + phase2_stats.total_requests
    total_accepted = phase1_stats.accepted + phase2_stats.accepted
    total_duplicate = phase1_stats.duplicate + phase2_stats.duplicate
    total_failed = phase1_stats.failed + phase2_stats.failed + phase1_stats.queue_full + phase2_stats.queue_full
    ingress_ok = total_accepted + total_duplicate

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_kind": "day1_functional",
        "posture": "single-container",
        "role": "all",
        "env_defaults_applied": defaults,
        "inputs": {
            "events": args.events,
            "duplicates": args.duplicates,
            "post_restart_duplicates": args.post_restart_duplicates,
            "duplicate_source_mod": args.duplicate_source_mod,
            "settle_timeout_sec": args.settle_timeout_sec,
        },
        "phase_results": [asdict(phase1_stats), asdict(phase2_stats)],
        "health_snapshots": {
            "phase1_before_restart": phase1_health,
            "phase2_after_restart": phase2_health,
        },
        "summary": {
            "total_requests": total_requests,
            "ingress_ok": ingress_ok,
            "accepted": total_accepted,
            "duplicate": total_duplicate,
            "failed_or_queue_full": total_failed,
            "ingress_success_rate": round((ingress_ok / total_requests) if total_requests else 0.0, 6),
            "duplicate_rate": round((total_duplicate / total_requests) if total_requests else 0.0, 6),
            "post_restart_duplicate_drop_rate": round(
                (phase2_stats.duplicate / phase2_stats.total_requests) if phase2_stats.total_requests else 0.0,
                6,
            ),
            "restart_recover_ms": restart_recover_ms,
        },
    }

    output = report_path_from_args(args.report_file)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[day1-baseline] report: {output}")
    print(
        "[day1-baseline] total={total} ok={ok} accepted={acc} dup={dup} fail={fail} restart_ms={rt}".format(
            total=report["summary"]["total_requests"],
            ok=report["summary"]["ingress_ok"],
            acc=report["summary"]["accepted"],
            dup=report["summary"]["duplicate"],
            fail=report["summary"]["failed_or_queue_full"],
            rt=report["summary"]["restart_recover_ms"],
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
