#!/usr/bin/env python3
# ruff: noqa: E402
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.runtime_env import get_data_fallback_root
from integrations.webhook_outbox_shadow import SQLiteWebhookOutboxShadow


def _default_replay_db_path() -> str:
    return str(get_data_fallback_root() / "scripts" / "webhook_outbox" / "tg_bot.db")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Replay pending webhook outbox-shadow rows")
    p.add_argument("--db-path", type=str, default="", help="Shadow DB path override")
    p.add_argument("--limit", type=int, default=30, help="Max rows to replay")
    p.add_argument(
        "--max-attempts",
        type=int,
        default=0,
        help="Only claim rows with replay_attempts < N. 0 disables this filter",
    )
    p.add_argument(
        "--statuses",
        type=str,
        default="pending,failed",
        help="Comma-separated replay statuses to load (pending,failed,inflight,sent)",
    )
    p.add_argument(
        "--requeue-inflight-older-than",
        type=int,
        default=0,
        help="When >0 and --apply with inflight included, requeue stale inflight rows older than N seconds",
    )
    p.add_argument(
        "--requeue-inflight-to",
        type=str,
        default="failed",
        choices=("pending", "failed"),
        help="Target replay status for stale inflight rows (pending|failed)",
    )
    p.add_argument(
        "--requeue-inflight-batch-size",
        type=int,
        default=200,
        help="Max stale inflight rows to requeue per batch",
    )
    p.add_argument(
        "--requeue-inflight-max-batches",
        type=int,
        default=5,
        help="Max number of requeue batches per run",
    )
    p.add_argument(
        "--requeue-until-drained",
        action="store_true",
        help="Keep requeueing stale inflight rows until drained or budget reached",
    )
    p.add_argument(
        "--requeue-time-budget-seconds",
        type=int,
        default=8,
        help="Time budget (seconds) for --requeue-until-drained mode",
    )
    p.add_argument(
        "--fail-on-requeue-budget-hit",
        action="store_true",
        help="Return non-zero exit code when requeue-until-drained stops due to budget",
    )
    p.add_argument(
        "--fail-on-errors",
        action="store_true",
        help="Return non-zero exit code when replay run has failed rows",
    )
    p.add_argument(
        "--fail-on-stale-inflight",
        action="store_true",
        help="Return non-zero exit code when stale inflight rows remain after replay run",
    )
    p.add_argument(
        "--stale-inflight-seconds",
        type=int,
        default=300,
        help="Threshold (seconds) for stale inflight detection",
    )
    p.add_argument(
        "--min-success-rate",
        type=float,
        default=-1.0,
        help="Quality gate: minimum success rate in [0,1]. Negative disables this gate",
    )
    p.add_argument(
        "--min-processed",
        type=int,
        default=1,
        help="Only evaluate --min-success-rate when processed rows >= this value",
    )
    p.add_argument(
        "--max-error-details",
        type=int,
        default=50,
        help="Keep at most N per-row error details in output. 0 disables details",
    )
    p.add_argument("--apply", action="store_true", help="Execute replay. Default is preview only")
    p.add_argument("--json", action="store_true", help="Print result as JSON")
    return p


def _settings_for_store(db_path: str) -> Any:
    return SimpleNamespace(
        WEBHOOK_OUTBOX_SHADOW_ENABLED=True,
        WEBHOOK_OUTBOX_DB_PATH=db_path,
        TG_BOT_DB_PATH=db_path,
        WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES=128 * 1024,
    )


def _resolve_db_path(explicit: str) -> str:
    if explicit.strip():
        return explicit.strip()

    raw_shadow = str(os.getenv("WEBHOOK_OUTBOX_DB_PATH", "") or "").strip()
    raw_tg = str(os.getenv("TG_BOT_DB_PATH", "") or "").strip()
    from settings.runtime import get_settings, reload_settings, set_settings

    set_settings(None)
    reload_settings()
    s = get_settings()
    path = str(getattr(s, "WEBHOOK_OUTBOX_DB_PATH", "") or "").strip()
    if not path:
        path = str(getattr(s, "TG_BOT_DB_PATH", "") or "").strip()
    if not path:
        return _default_replay_db_path()
    if (not raw_shadow) and (not raw_tg) and path == str(get_data_fallback_root() / "tg_bot.db"):
        return _default_replay_db_path()
    return path


def _parse_statuses(raw: str) -> list[str]:
    parts = [x.strip().lower() for x in str(raw or "").split(",")]
    return [x for x in parts if x in {"pending", "failed", "inflight", "sent"}] or ["pending", "failed"]


def _extract_api_status(resp: Any) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict):
            data = body.get("data")
            if isinstance(data, dict):
                return str(data.get("status") or "").strip().upper()
    except (TypeError, ValueError, AttributeError):
        pass
    return ""


def _prepare_replay_env() -> None:
    os.environ.setdefault("LOG_LEVEL", "ERROR")
    os.environ.setdefault("NOTIFIER_DRY_RUN", "1")
    os.environ.setdefault("NOTIFIER_WORKER_CONCURRENCY", "1")
    os.environ.setdefault("CRAWLER_ENABLED", "0")
    os.environ.setdefault("FORWARD_BRIDGE_ENABLED", "0")
    # Avoid replay loop writing new shadow rows.
    os.environ["WEBHOOK_OUTBOX_SHADOW_ENABLED"] = "0"


def _normalize_min_success_rate(raw: float) -> float:
    val = float(raw)
    if val < 0.0:
        return -1.0
    if val > 1.0:
        return 1.0
    return val


def _compute_success_rate(*, sent_rows: int, processed_rows: int) -> float:
    processed = max(0, int(processed_rows or 0))
    sent = max(0, int(sent_rows or 0))
    if processed <= 0:
        return 1.0
    if sent > processed:
        sent = processed
    return float(sent) / float(processed)


def _normalize_max_error_details(raw: int) -> int:
    return max(0, min(int(raw or 0), 500))


def _record_error(*, result: dict[str, Any], row_id: int, error: str, max_error_details: int) -> None:
    err = str(error or "unknown_error")
    counts = result.setdefault("error_counts", {})
    if isinstance(counts, dict):
        counts[err] = int(counts.get(err, 0) or 0) + 1
    result["error_total"] = int(result.get("error_total") or 0) + 1

    details = result.get("errors")
    if not isinstance(details, list):
        details = []
        result["errors"] = details
    cap = _normalize_max_error_details(max_error_details)
    if cap <= 0:
        if int(result.get("error_total") or 0) > 0:
            result["errors_truncated"] = True
        return
    if len(details) < cap:
        details.append({"id": int(row_id or 0), "error": err})
        return
    result["errors_truncated"] = True


def _sorted_error_counts(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    pairs: list[tuple[str, int]] = []
    for k, v in raw.items():
        key = str(k or "")
        if not key:
            continue
        pairs.append((key, int(v or 0)))
    pairs.sort(key=lambda kv: (-kv[1], kv[0]))
    return {k: v for k, v in pairs}


def _determine_exit_code(
    *,
    apply: bool,
    fail_on_errors: bool,
    failed_rows: int,
    fail_on_stale_inflight: bool,
    stale_inflight_rows: int,
    fail_on_requeue_budget_hit: bool = False,
    requeue_budget_hit: bool = False,
    min_success_rate: float = -1.0,
    min_processed: int = 1,
    processed_rows: int = 0,
    success_rate: float = 1.0,
) -> int:
    if not apply:
        return 0
    if not fail_on_errors:
        pass
    elif int(failed_rows or 0) > 0:
        return 2
    if fail_on_stale_inflight and int(stale_inflight_rows or 0) > 0:
        return 3
    if fail_on_requeue_budget_hit and bool(requeue_budget_hit):
        return 5
    if float(min_success_rate) >= 0.0:
        processed_threshold = max(0, int(min_processed or 0))
        processed = max(0, int(processed_rows or 0))
        if processed >= processed_threshold and float(success_rate) < float(min_success_rate):
            return 4
    return 0


def _run_requeue_batches(
    *,
    store: Any,
    statuses: list[str],
    requeue_seconds: int,
    requeue_target: str,
    batch_size: int,
    max_batches: int,
    until_drained: bool,
    time_budget_seconds: int,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "requeued_inflight": 0,
        "requeue_batches_run": 0,
        "requeue_budget_hit": False,
    }
    if "inflight" not in statuses or requeue_seconds <= 0:
        return result

    batch = max(1, min(int(batch_size or 1), 5000))
    batches = max(1, min(int(max_batches or 1), 100))
    budget = max(1, int(time_budget_seconds or 1))
    deadline = time.monotonic() + budget if until_drained else None
    hard_cap = 1000 if until_drained else batches

    for _ in range(hard_cap):
        moved = int(
            store.requeue_stale_inflight(
                older_than_seconds=requeue_seconds,
                to_status=requeue_target,
                reason=f"inflight_stale_requeued_to_{requeue_target}_after_{requeue_seconds}s",
                max_rows=batch,
            )
            or 0
        )
        result["requeue_batches_run"] = int(result["requeue_batches_run"]) + 1
        result["requeued_inflight"] = int(result["requeued_inflight"]) + moved
        if moved < batch:
            break
        if until_drained and deadline is not None and time.monotonic() >= deadline:
            result["requeue_budget_hit"] = True
            break
    return result


def _build_initial_result(*, db_path: str, args: Any, statuses: list[str], before: Any) -> dict[str, Any]:
    return {
        "db_path": db_path,
        "apply": bool(args.apply),
        "max_attempts": max(0, int(args.max_attempts or 0)),
        "max_error_details": _normalize_max_error_details(int(args.max_error_details or 0)),
        "fail_on_errors": bool(args.fail_on_errors),
        "fail_on_stale_inflight": bool(args.fail_on_stale_inflight),
        "fail_on_requeue_budget_hit": bool(args.fail_on_requeue_budget_hit),
        "min_success_rate": _normalize_min_success_rate(float(args.min_success_rate)),
        "min_processed": max(0, int(args.min_processed or 0)),
        "selected_statuses": statuses,
        "selected_rows": 0,
        "stale_inflight_seconds": max(1, int(args.stale_inflight_seconds or 1)),
        "requeue_until_drained": bool(args.requeue_until_drained),
        "requeue_time_budget_seconds": max(1, int(args.requeue_time_budget_seconds or 1)),
        "before": before,
        "processed": 0,
        "sent": 0,
        "failed": 0,
        "skipped": 0,
        "error_total": 0,
        "errors_truncated": False,
        "error_counts": {},
        "errors": [],
    }


def _record_stale_inflight_before(*, store: Any, result: dict[str, Any]) -> None:
    stale_threshold_s = int(result["stale_inflight_seconds"])
    result["stale_inflight_before"] = int(store.count_stale_inflight(older_than_seconds=stale_threshold_s))


def _print_preview_result(*, result: dict[str, Any], before: Any, db_path: str, json_output: bool) -> None:
    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(f"[webhook-outbox-replay] preview rows={result['selected_rows']} db={db_path}")
    print(f"[webhook-outbox-replay] before={json.dumps(before, ensure_ascii=False)}")
    if result["preview_ids"]:
        print(f"[webhook-outbox-replay] preview_ids={result['preview_ids']}")


def _run_preview_mode(*, store: Any, result: dict[str, Any], args: Any, statuses: list[str], before: Any, db_path: str, started: float) -> int:
    rows = store.list_for_replay(limit=max(1, int(args.limit or 1)), statuses=statuses)
    result["selected_rows"] = len(rows)
    result["preview_ids"] = [int(r.get("id") or 0) for r in rows[:20]]
    result["success_rate"] = _compute_success_rate(
        sent_rows=int(result.get("sent") or 0),
        processed_rows=int(result.get("processed") or 0),
    )
    result["stale_inflight_after"] = int(result["stale_inflight_before"])
    result["run_duration_ms"] = int((time.monotonic() - started) * 1000)
    result["exit_code"] = 0
    result["exit_reason"] = "ok"
    _print_preview_result(result=result, before=before, db_path=db_path, json_output=bool(args.json))
    return 0


def _maybe_requeue_stale_inflight(*, store: Any, result: dict[str, Any], args: Any, statuses: list[str]) -> None:
    requeue_seconds = max(0, int(args.requeue_inflight_older_than or 0))
    requeue_target = str(args.requeue_inflight_to or "failed").strip().lower()
    if "inflight" not in statuses or requeue_seconds <= 0:
        return

    batch_size = max(1, min(int(args.requeue_inflight_batch_size or 1), 5000))
    max_batches = max(1, min(int(args.requeue_inflight_max_batches or 1), 100))
    budget_seconds = max(1, int(args.requeue_time_budget_seconds or 1))
    requeue_info = _run_requeue_batches(
        store=store,
        statuses=statuses,
        requeue_seconds=requeue_seconds,
        requeue_target=requeue_target,
        batch_size=batch_size,
        max_batches=max_batches,
        until_drained=bool(args.requeue_until_drained),
        time_budget_seconds=budget_seconds,
    )
    result["requeued_inflight"] = int(requeue_info.get("requeued_inflight") or 0)
    result["requeue_inflight_to"] = requeue_target
    result["requeue_inflight_batch_size"] = int(batch_size)
    result["requeue_inflight_max_batches"] = int(max_batches)
    result["requeue_batches_run"] = int(requeue_info.get("requeue_batches_run") or 0)
    result["requeue_budget_hit"] = bool(requeue_info.get("requeue_budget_hit"))


def _claim_rows_for_replay(*, store: Any, result: dict[str, Any], args: Any, statuses: list[str]) -> list[dict[str, Any]]:
    claim_statuses = [s for s in statuses if s in {"pending", "failed"}]
    rows: list[dict[str, Any]] = []
    if claim_statuses:
        rows = store.claim_for_replay(
            limit=max(1, int(args.limit or 1)),
            statuses=claim_statuses,
            max_attempts=max(0, int(result["max_attempts"])),
        )
    result["selected_rows"] = len(rows)
    result["claim_statuses"] = claim_statuses
    return rows


def _mark_row_failed(*, store: Any, result: dict[str, Any], row_id: int, error: str) -> None:
    store.mark_replay_result(row_id=row_id, sent=False, error=error)
    result["failed"] += 1
    result["processed"] += 1
    _record_error(
        result=result,
        row_id=row_id,
        error=error,
        max_error_details=int(result["max_error_details"]),
    )


def _load_replay_payload(*, store: Any, result: dict[str, Any], row: dict[str, Any]) -> tuple[bool, Any]:
    row_id = int(row.get("id") or 0)
    payload_text = str(row.get("payload_json") or "")
    try:
        payload = json.loads(payload_text)
    except Exception:
        _mark_row_failed(store=store, result=result, row_id=row_id, error="payload_json_invalid")
        return False, None
    if isinstance(payload, dict) and bool(payload.get("_truncated")):
        _mark_row_failed(store=store, result=result, row_id=row_id, error="payload_json_truncated")
        return False, None
    return True, payload


def _process_replay_response(*, store: Any, result: dict[str, Any], row_id: int, resp: Any) -> None:
    api_status = _extract_api_status(resp)
    if bool(resp.status_code == 200 and api_status in {"ACCEPTED", "DUPLICATE"}):
        store.mark_replay_result(row_id=row_id, sent=True)
        result["sent"] += 1
    else:
        reason = f"http_{resp.status_code}:{api_status or 'UNKNOWN'}"
        store.mark_replay_result(row_id=row_id, sent=False, error=reason)
        result["failed"] += 1
        _record_error(
            result=result,
            row_id=row_id,
            error=reason,
            max_error_details=int(result["max_error_details"]),
        )
    result["processed"] += 1


def _process_replay_row(*, store: Any, result: dict[str, Any], row: dict[str, Any], client: TestClient) -> None:
    row_id = int(row.get("id") or 0)
    payload_ok, payload = _load_replay_payload(store=store, result=result, row=row)
    if not payload_ok:
        return

    try:
        resp = client.post("/emby/webhook", json=payload)
        _process_replay_response(store=store, result=result, row_id=row_id, resp=resp)
    except Exception as e:
        _mark_row_failed(store=store, result=result, row_id=row_id, error=f"replay_exception:{type(e).__name__}")


def _create_replay_app() -> Any:
    from core.bootstrap import create_app
    from settings.runtime import reload_settings, set_settings

    set_settings(None)
    reload_settings()
    return create_app()


def _run_apply_mode(*, store: Any, result: dict[str, Any], rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    app = _create_replay_app()
    with TestClient(app) as client:
        for row in rows:
            _process_replay_row(store=store, result=result, row=row, client=client)


def _exit_reason(exit_code: int) -> str:
    if exit_code == 2:
        return "failed_rows_detected"
    if exit_code == 3:
        return "stale_inflight_detected"
    if exit_code == 4:
        return "success_rate_below_threshold"
    if exit_code == 5:
        return "requeue_budget_hit"
    return "ok"


def _finalize_result(*, store: Any, result: dict[str, Any], args: Any, started: float) -> int:
    result["after"] = store.summarize()
    result["error_counts"] = _sorted_error_counts(result.get("error_counts"))
    result["success_rate"] = _compute_success_rate(
        sent_rows=int(result.get("sent") or 0),
        processed_rows=int(result.get("processed") or 0),
    )
    result["stale_inflight_after"] = int(store.count_stale_inflight(older_than_seconds=int(result["stale_inflight_seconds"])))
    result["run_duration_ms"] = int((time.monotonic() - started) * 1000)
    exit_code = _determine_exit_code(
        apply=bool(args.apply),
        fail_on_errors=bool(args.fail_on_errors),
        failed_rows=int(result.get("failed") or 0),
        fail_on_stale_inflight=bool(args.fail_on_stale_inflight),
        stale_inflight_rows=int(result.get("stale_inflight_after") or 0),
        fail_on_requeue_budget_hit=bool(args.fail_on_requeue_budget_hit),
        requeue_budget_hit=bool(result.get("requeue_budget_hit")),
        min_success_rate=float(result.get("min_success_rate") or -1.0),
        min_processed=int(result.get("min_processed") or 0),
        processed_rows=int(result.get("processed") or 0),
        success_rate=float(result.get("success_rate") or 0.0),
    )
    result["exit_reason"] = _exit_reason(exit_code)
    result["exit_code"] = int(exit_code)
    return int(exit_code)


def _print_apply_result(*, result: dict[str, Any], before: Any, db_path: str, exit_code: int, json_output: bool) -> None:
    if json_output:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    print(
        "[webhook-outbox-replay] processed={processed} sent={sent} failed={failed} db={db}".format(
            processed=result["processed"],
            sent=result["sent"],
            failed=result["failed"],
            db=db_path,
        )
    )
    print(f"[webhook-outbox-replay] before={json.dumps(before, ensure_ascii=False)}")
    print(f"[webhook-outbox-replay] after={json.dumps(result['after'], ensure_ascii=False)}")
    if result["error_counts"]:
        top_errors = list(result["error_counts"].items())[:5]
        print(f"[webhook-outbox-replay] top_errors={top_errors}")
    if exit_code != 0:
        print(
            "[webhook-outbox-replay] exit_code={code} reason={reason}".format(
                code=int(exit_code),
                reason=str(result.get("exit_reason") or "unknown"),
            )
        )


def main() -> int:
    started = time.monotonic()
    args = build_parser().parse_args()
    db_path = _resolve_db_path(args.db_path)
    print(f"[webhook-outbox-replay] using db={db_path}", file=sys.stderr)
    store = SQLiteWebhookOutboxShadow(settings=_settings_for_store(db_path))
    try:
        statuses = _parse_statuses(args.statuses)
        before = store.summarize()
        result = _build_initial_result(db_path=db_path, args=args, statuses=statuses, before=before)
        _record_stale_inflight_before(store=store, result=result)
        if not args.apply:
            return _run_preview_mode(store=store, result=result, args=args, statuses=statuses, before=before, db_path=db_path, started=started)

        _prepare_replay_env()
        _maybe_requeue_stale_inflight(store=store, result=result, args=args, statuses=statuses)
        rows = _claim_rows_for_replay(store=store, result=result, args=args, statuses=statuses)
        _run_apply_mode(store=store, result=result, rows=rows)
        exit_code = _finalize_result(store=store, result=result, args=args, started=started)
        _print_apply_result(result=result, before=before, db_path=db_path, exit_code=exit_code, json_output=bool(args.json))
        return int(exit_code)
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
