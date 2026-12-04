from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

_TERMINAL_SUCCESS = {"success", "done", "completed"}
_TERMINAL_FAILURE = {"failed", "error", "cancelled", "timeout"}
_ACTIVE = {"running", "pending", "queued"}


@dataclass(slots=True)
class TaskRunView:
    last_run_ms: int | None
    last_count: int
    last_ok: bool
    run_status: str
    health_status: str
    spark: list[int]


def _safe_int(value: Any, default: int = 0) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        pass
    text = str(value).strip()
    if not text:
        return default
    try:
        return int(float(text))
    except (TypeError, ValueError, OverflowError):
        return default


def _summary_dict(summary: Any) -> dict[str, Any]:
    if isinstance(summary, dict):
        return summary
    if isinstance(summary, str) and summary:
        try:
            obj = json.loads(summary)
        except (TypeError, ValueError):
            return {}
        if isinstance(obj, dict):
            return obj
    return {}


def summary_saved(summary: Any) -> int:
    return max(0, _safe_int(_summary_dict(summary).get("saved"), 0))


def iso_to_ms(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return int(value.timestamp() * 1000)
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace(" ", "T")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def build_task_run_view(*, enabled: bool, runs: list[dict[str, Any]] | None) -> TaskRunView:
    rows = list(runs or [])
    last = rows[0] if rows else None
    status = str((last or {}).get("status") or "never").strip().lower() or "never"
    spark = [summary_saved(row.get("summary")) for row in reversed(rows[:7])]
    if len(spark) < 7:
        spark = ([0] * (7 - len(spark))) + spark

    latest_terminal = next((row for row in rows if str(row.get("status") or "").strip().lower() not in _ACTIVE), None)
    latest_terminal_status = str((latest_terminal or {}).get("status") or "").strip().lower()

    if not enabled:
        health = "idle"
        last_ok = latest_terminal_status not in _TERMINAL_FAILURE if latest_terminal else True
    elif status in _ACTIVE:
        health = "running"
        last_ok = latest_terminal_status not in _TERMINAL_FAILURE if latest_terminal else True
    elif status in _TERMINAL_FAILURE:
        health = "failed"
        last_ok = False
    elif status in _TERMINAL_SUCCESS:
        health = "success"
        last_ok = True
    else:
        health = "ready"
        last_ok = True

    return TaskRunView(
        last_run_ms=iso_to_ms((last or {}).get("started_at")) if last else None,
        last_count=summary_saved((last or {}).get("summary")) if last else 0,
        last_ok=last_ok,
        run_status=status,
        health_status=health,
        spark=spark,
    )


def build_live_run_payload(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    summary = _summary_dict(row.get("summary"))
    jobs_total = max(0, _safe_int(summary.get("jobs_total"), 0))
    jobs_pending = max(0, _safe_int(summary.get("jobs_pending"), 0))
    jobs_running = max(0, _safe_int(summary.get("jobs_running"), 0))
    done = max(0, jobs_total - jobs_pending - jobs_running)
    progress_text = f"{done} / {jobs_total}" if jobs_total > 0 else ""
    progress_pct = max(0, min(100, round(done / jobs_total * 100))) if jobs_total > 0 else 0
    return {
        "plan_id": str(row.get("plan_id") or ""),
        "plan_name": str(row.get("plan_name") or ""),
        "source": str(row.get("source") or ""),
        "section": str(row.get("section") or ""),
        "runStatus": "running",
        "healthStatus": "running",
        "progress_text": progress_text,
        "progress_pct": progress_pct,
        # 汇总在每个作业结束时刷新（crawler/runs/store.py），运行中就能看到本次已入库与失败作业数
        "jobs_total": jobs_total,
        "jobs_running": jobs_running,
        "jobs_failed": max(0, _safe_int(summary.get("jobs_failed"), 0)),
        "saved": summary_saved(summary),
        "started_ms": iso_to_ms(row.get("started_at")),
    }
