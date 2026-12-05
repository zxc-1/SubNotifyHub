"""Read-side projections of durable jobs: public results, history rows, step details and list cursors."""

import binascii
import json
from base64 import urlsafe_b64decode
from collections.abc import Collection
from sqlite3 import Row

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.db import SqlTransaction
from services.media_workflows.jobs.display import job_display
from services.media_workflows.jobs.step_labels import maintenance_operation_label, step_label
from services.media_workflows.search.site_links import validated_site_entry
from services.media_workflows.stores.events import clean_event_text, timestamp
from services.media_workflows.stores.job_errors import default_message, public_error

_OPEN_STEPS = frozenset({"pending", "running", "waiting"})
_UNRESOLVED_RECEIPTS = frozenset({"dispatched", "unknown"})
_COUNT_KEYS = ("processed", "total", "unit")
_MAINTENANCE_STEP = "maintenance:"
_LOOKUP_CHUNK = 500


def _history_view(row: Row) -> dict:
    return {
        "job_id": row["job_id"],
        "kind": row["kind"],
        "subject_ref": row["subject_ref"],
        **job_display(row["kind"], row["input_json"]),
        "state": row["state"],
        "started_at": timestamp(row["started_at_ms"]),
        "finished_at": timestamp(row["finished_at_ms"]),
        "active_duration_ms": row["active_elapsed_ms"],
        "wall_duration_ms": max(0, row["finished_at_ms"] - row["created_at_ms"]),
        "error_code": (public_error(row["state"], row["error_code"], None) or {}).get("code"),
    }


def folded_task_name(kind: str, input_json: str) -> str:
    """The task_name a job shows in lists, case-folded; history search calls it from SQL."""
    return job_display(kind, input_json)["task_name"].casefold()


def _shown_processed(processed: int, total: int | None, checkpoint: dict) -> int | None:
    """A step that counts nothing still stores processed=0, the column default; it shows null instead.

    Counted means a total, a positive count, or a latest checkpoint that names a count; a step that counted
    zero and then checkpointed without count fields also shows null.
    """
    counted = total is not None or processed > 0 or any(key in checkpoint for key in _COUNT_KEYS)
    return processed if counted else None


async def _operation_labels_in(tx: SqlTransaction, steps: list[Row]) -> dict[tuple[str, str], str]:
    """Names for maintenance steps checkpointed before their checkpoints carried a label, from the operation each step's receipt records.

    A maintenance step's key is also its operation receipt's key, so the lookup goes through the receipt primary key.
    """
    unnamed = [step["step_key"] for step in steps if step["step_key"].startswith(_MAINTENANCE_STEP) and "label" not in json.loads(step["checkpoint_json"])]
    labels: dict[tuple[str, str], str] = {}
    for start in range(0, len(unnamed), _LOOKUP_CHUNK):
        keys = unnamed[start : start + _LOOKUP_CHUNK]
        rows = await tx.fetchall(
            f"SELECT job_id,step_key,intent_json FROM mw_operation_receipts WHERE operation_key IN ({','.join('?' for _ in keys)})", tuple(keys)
        )
        for row in rows:
            if label := maintenance_operation_label(json.loads(row["intent_json"])):
                labels[row["job_id"], row["step_key"]] = label
    return labels


def _step_progress(step: Row, label: str | None = None) -> dict:
    checkpoint = json.loads(step["checkpoint_json"])
    return {
        "phase": step["step_key"],
        "label": label or step_label(step["step_key"], checkpoint),
        "processed": _shown_processed(step["processed"], step["total"], checkpoint),
        "total": step["total"],
        "unit": _public_result(checkpoint.get("unit")),
    }


def with_previous_counts(payload: dict, previous: Row | None, processed: int, total: int | None) -> dict:
    """The checkpoint a step stores: the count fields its previous checkpoint wrote stay unless this one rewrites them.

    Whether a step counted is read from its latest checkpoint (_shown_processed), so without this a step that
    counted zero and then only reported its state would show null, and a counted step would lose its unit.
    processed and total keep the values the step row carries over anyway.
    """
    if previous is None:
        return payload
    earlier = json.loads(previous["checkpoint_json"])
    current = {"processed": processed, "total": total, "unit": earlier.get("unit")}
    carried = {key: current[key] for key in _COUNT_KEYS if key in earlier and key not in payload}
    return {**payload, **carried} if carried else payload


def checkpoint_progress(step_key: str, payload: dict, processed: int, total: int | None) -> dict:
    """The progress the job.updated event of one checkpoint carries."""
    shown = _shown_processed(processed, total, payload)
    return {"phase": step_key, "label": step_label(step_key, payload), "processed": shown, "total": total, "unit": payload.get("unit")}


async def job_progress_in(tx: SqlTransaction, job_ids: list[str]) -> dict[str, dict | None]:
    """The progress each job's detail view shows, i.e. its most recently updated step, read for a whole page at once."""
    progress: dict[str, dict | None] = dict.fromkeys(job_ids)
    if not job_ids:
        return progress
    marks = ",".join("?" for _ in job_ids)
    rows = await tx.fetchall(
        f"""SELECT s.job_id,s.step_key,s.processed,s.total,s.checkpoint_json
            FROM (SELECT rowid AS step_row,row_number() OVER (PARTITION BY job_id ORDER BY updated_at_ms DESC,ordinal DESC) AS position
                  FROM mw_job_steps WHERE job_id IN ({marks})) latest
            JOIN mw_job_steps s ON s.rowid=latest.step_row
            WHERE latest.position=1""",
        tuple(job_ids),
    )
    labels = await _operation_labels_in(tx, rows)
    for row in rows:
        progress[row["job_id"]] = _step_progress(row, labels.get((row["job_id"], row["step_key"])))
    return progress


def closed_step_state(step_state: str, job_state: str, receipt_states: list[str]) -> str:
    """The state a step shows: once its job has finished, an open step closes by its operation receipts, else by the job outcome.

    Only the view closes it. The stored state stays open: checkpoint_in never rewrites a confirmed step,
    and handlers decide from stored states what a retry has to redo.
    """
    if step_state not in _OPEN_STEPS or job_state not in TERMINAL_JOB_STATES:
        return step_state
    if "rejected" in receipt_states:
        return "failed"
    if any(state in _UNRESOLVED_RECEIPTS for state in receipt_states):
        # 取消的任务可以带着没核实的操作结束，这一步做没做成说不准
        return "unknown"
    if receipt_states and all(state == "confirmed" for state in receipt_states):
        return "confirmed"
    if step_state == "pending" or job_state == "cancelled":
        return "skipped"
    return "confirmed" if job_state == "succeeded" else "failed"


def _step_view(step: Row, job_state: str, receipt_states: list[str], label: str | None = None) -> dict:
    checkpoint = json.loads(step["checkpoint_json"])
    return {
        "key": step["step_key"],
        "label": label or step_label(step["step_key"], checkpoint),
        "state": closed_step_state(step["state"], job_state, receipt_states),
        "processed": _shown_processed(step["processed"], step["total"], checkpoint),
        "total": step["total"],
        "error": {"code": step["error_code"], "message": default_message(step["error_code"])} if step["error_code"] else None,
    }


async def job_detail_in(tx: SqlTransaction, job_id: str, job_state: str) -> dict:
    """Steps, current progress and attempts shown on a job's detail view."""
    steps = await tx.fetchall("SELECT * FROM mw_job_steps WHERE job_id=? ORDER BY ordinal", (job_id,))
    receipts: dict[str, list[str]] = {}
    if job_state in TERMINAL_JOB_STATES:
        for row in await tx.fetchall("SELECT step_key,state FROM mw_operation_receipts WHERE job_id=?", (job_id,)):
            receipts.setdefault(row["step_key"], []).append(row["state"])
    labels = await _operation_labels_in(tx, steps)
    detail: dict = {"steps": [_step_view(step, job_state, receipts.get(step["step_key"], []), labels.get((job_id, step["step_key"]))) for step in steps]}
    current_step = max(steps, key=lambda step: (step["updated_at_ms"], step["ordinal"]), default=None)
    detail["progress"] = _step_progress(current_step, labels.get((job_id, current_step["step_key"]))) if current_step is not None else None
    attempts = await tx.fetchall("SELECT * FROM mw_job_attempts WHERE job_id=? ORDER BY attempt_no", (job_id,))
    detail["attempts"] = [_attempt_view(item) for item in attempts]
    return detail


def _attempt_view(row: Row) -> dict:
    attempt = dict(row)
    attempt.pop("job_id")
    attempt["trigger_context"] = json.loads(attempt.pop("trigger_context_json"))
    attempt["started_at"] = timestamp(attempt["started_at_ms"])
    attempt["finished_at"] = timestamp(attempt["finished_at_ms"])
    return attempt


def _state_filter(state: str | Collection[str] | None) -> str | list[str] | None:
    """One state stays a plain value, so cursors issued before multi-state filters stay valid."""
    if state is None or isinstance(state, str):
        return state
    states = sorted(set(state))
    if not states or not all(isinstance(value, str) for value in states):
        raise MediaWorkflowError("VALIDATION_ERROR", "Invalid job state filter")
    return states[0] if len(states) == 1 else states


def _column_filters(filters: dict, now: int) -> tuple[list[str], list]:
    conditions, parameters = ["j.created_at_ms<=?"], [now]
    for column, value in filters.items():
        if column == "trace_id":
            continue
        if isinstance(value, list):
            conditions.append(f"j.{column} IN ({','.join('?' for _ in value)})")
            parameters.extend(value)
        else:
            conditions.append(f"j.{column}=?")
            parameters.append(value)
    return conditions, parameters


def _decode_cursor(cursor: str, key: list, size: int) -> tuple[int, int, list]:
    try:
        if len(cursor) > 8192:
            raise ValueError
        saved_key, now, position, fields = json.loads(urlsafe_b64decode(cursor))
        if (
            saved_key != key
            or type(now) is not int
            or not 0 <= now < 2**63
            or type(position) is not int
            or position <= 0
            or not isinstance(fields, list)
            or len(fields) != size
            or not isinstance(fields[-1], str)
            or any(type(value) is not int or not -(2**63) <= value < 2**63 for value in fields[:-1])
        ):
            raise ValueError
    except (ValueError, TypeError, UnicodeError, binascii.Error) as exc:
        raise MediaWorkflowError("VALIDATION_ERROR", "Invalid or incompatible job cursor") from exc
    return now, position, fields


def _public_result(value: object) -> object:
    if isinstance(value, str):
        return clean_event_text(value)
    if isinstance(value, list):
        return [_public_result(item) for item in value]
    if isinstance(value, dict):
        public = {
            key: _public_result(item)
            for key, item in value.items()
            if clean_event_text(key + "=") != "[已隐藏]" and not key.casefold().endswith(("_url", "_token", "_secret"))
        }
        if "user_entry_url" in value and (entry := validated_site_entry(value.get("source_id"), value["user_entry_url"])):
            public["user_entry_url"] = entry
        return public
    return value
