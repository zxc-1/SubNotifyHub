"""Persist structured, redacted media events in the caller's transaction."""

import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from html import unescape
from sqlite3 import Row
from time import time_ns
from urllib.parse import unquote

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from services.media_workflows.db import Db, SqlTransaction

EVENT_TYPES = frozenset(
    {
        "job.created",
        "job.updated",
        "job.finished",
        "subscription.updated",
        "analysis.updated",
        "strm.changed",
        "queue.updated",
        "operation.updated",
        "delivery.updated",
        "log.recorded",
    }
)
EVENT_LEVELS = frozenset({"INFO", "WARNING", "ERROR"})
_TEXT_FIELDS = frozenset(
    {
        "message",
        "remedy",
        "state",
        "kind",
        "outcome",
        "provider_id",
        "binding_id",
        "resource_kind",
        "acquisition_mode",
        "original_trace_id",
        "analysis_id",
        "artifact_id",
        "span_id",
        "exception_type",
        "source_id",
        "channel_id",
    }
)
_NUMBER_FIELDS = frozenset({"revision", "duration_ms", "source_rank", "policy_revision", "attempt_no", "query_index", "priority"})
_BOOL_FIELDS = frozenset({"retryable", "enable_rapid", "queue_paused", "scheduler_paused", "truncated"})
_PROGRESS_FIELDS = frozenset({"phase", "label", "processed", "total", "unit"})
_SAFE_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_.:-]{0,79}\Z")
_URL = re.compile(r"(?i)(?:[a-z][a-z0-9+.-]*://|www\.|(?<!\w)//)[^\s<>'\"]+")
_CREDENTIAL = re.compile(
    r"""(?ix)
    (?:\b(?:set[-_ ]?cookie|cookie|pass(?:word|code|wd)?|access[-_ ]?token|authorization|
       refresh[-_ ]?token|api[-_ ]?key|api[-_ ]?hash|token|secret|credential|session(?:[-_ ]?string)?|
       receive[-_ ]?code|pick[-_ ]?code|signature|pwd)["']?\s*[:=：]|\b(?:bearer|basic)\s+\S)
    | \b\d{5,}:[A-Za-z0-9_-]{12,}\b
    | (?:密码|验证码|口令|授权码|令牌)["']?\s*[:=：]
    """
)


def wall_time_ms() -> int:
    return time_ns() // 1_000_000


def timestamp(milliseconds: int | None) -> str | None:
    if milliseconds is None:
        return None
    return datetime.fromtimestamp(milliseconds / 1000, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def clean_event_text(value: str) -> str:
    decoded = value[:4000]
    for _ in range(8):
        expanded = unescape(unquote(decoded))
        if expanded == decoded:
            break
        decoded = expanded
    if _CREDENTIAL.search(decoded) or "%" in decoded and unquote(decoded) != decoded:
        return "[已隐藏]"
    return _URL.sub("[已隐藏]", decoded)[:1000]


def event_payload(payload: dict | None) -> dict:
    safe: dict = {}
    for key, value in (payload or {}).items():
        if key in _TEXT_FIELDS and isinstance(value, str):
            safe[key] = clean_event_text(value)
        elif key in _NUMBER_FIELDS and type(value) is int:
            safe[key] = value
        elif key in _BOOL_FIELDS and type(value) is bool:
            safe[key] = value
        elif key == "counts" and isinstance(value, dict):
            safe[key] = {
                name: count
                for name, count in value.items()
                if isinstance(name, str) and _SAFE_IDENTIFIER.fullmatch(name) and not _CREDENTIAL.search(name + "=") and type(count) is int and count >= 0
            }
        elif key == "progress" and isinstance(value, dict):
            safe[key] = {
                name: clean_event_text(item) if isinstance(item, str) else item
                for name, item in value.items()
                if name in _PROGRESS_FIELDS and (type(item) in {int, str} or item is None)
            }
        elif key in {"analysis_ref", "previous_analysis_ref"} and isinstance(value, dict):
            safe[key] = {
                name: clean_event_text(item) if isinstance(item, str) else item
                for name, item in value.items()
                if (name == "analysis_id" and isinstance(item, str)) or (name == "revision" and type(item) is int)
            }
    return safe


def _event_view(row: Row) -> dict:
    item = dict(row)
    item["payload"] = event_payload(json.loads(item.pop("payload_json")))
    item["created_at"] = timestamp(item["created_at_ms"])
    return item


class EventStore:
    def __init__(self, db: Db, *, on_committed: Callable[[dict], None] | None = None) -> None:
        self._db = db
        self._on_committed = on_committed

    async def append_in(
        self,
        tx: SqlTransaction,
        event_type: str,
        *,
        context: CommandContext,
        owner_key: str,
        payload: dict | None = None,
        job_id: str | None = None,
        subscription_id: str | None = None,
        attempt_no: int | None = None,
        step_key: str | None = None,
        operation_key: str | None = None,
        code: str | None = None,
        level: str = "INFO",
        now_ms: int | None = None,
    ) -> dict:
        if event_type not in EVENT_TYPES or level not in EVENT_LEVELS:
            raise ValueError("invalid media event type or level")
        created_at = now_ms if now_ms is not None else wall_time_ms()
        row = await tx.fetchone(
            """
            INSERT INTO mw_job_events
              (job_id,subscription_id,owner_key,actor_key,origin,request_id,trace_id,backend_instance_id,
               attempt_no,step_key,operation_key,event_type,level,code,payload_json,created_at_ms)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            RETURNING *
            """,
            (
                job_id,
                subscription_id,
                owner_key,
                clean_event_text(context.actor_key),
                context.origin,
                clean_event_text(context.request_id),
                clean_event_text(context.trace_id),
                clean_event_text(context.backend_instance_id),
                attempt_no,
                clean_event_text(step_key) if step_key else None,
                clean_event_text(operation_key) if operation_key else None,
                event_type,
                level,
                clean_event_text(code) if code else None,
                json.dumps(event_payload(payload), ensure_ascii=False),
                created_at,
            ),
        )
        assert row is not None
        on_committed = self._on_committed
        if on_committed is not None:
            tx.on_commit(lambda: on_committed(_event_view(row)))
        return _event_view(row)

    async def watermark(self) -> int:
        row = await self._db.fetchone("SELECT events_pruned_through_id FROM mw_runtime_control WHERE singleton=1")
        assert row is not None
        return row[0]

    async def latest_id(self) -> int:
        """Largest committed event id, never below the retention watermark.

        Event ids come from AUTOINCREMENT and SQLite admits one writer at a time, so every event
        committed after this read has a larger id: reading this before a list and streaming from it
        afterwards loses no change, at worst repeating one the list already shows.
        """
        row = await self._db.fetchone(
            """SELECT max(coalesce((SELECT max(event_id) FROM mw_job_events),0),events_pruned_through_id)
               FROM mw_runtime_control WHERE singleton=1"""
        )
        assert row is not None
        return row[0]

    async def list(
        self,
        *,
        owner_key: str | None = None,
        after_event_id: int | None = None,
        limit: int = 100,
        job_id: str | None = None,
        subscription_id: str | None = None,
        level: str | None = None,
        code: str | None = None,
        event_type: str | None = None,
        step_key: str | None = None,
        attempt_no: int | None = None,
    ) -> list[dict]:
        if (
            type(limit) is not int
            or not 1 <= limit <= 500
            or (after_event_id is not None and (type(after_event_id) is not int or not 0 <= after_event_id < 2**63))
        ):
            raise MediaWorkflowError("VALIDATION_ERROR", "Invalid event cursor or limit")
        filters = {
            "owner_key": owner_key,
            "job_id": job_id,
            "subscription_id": subscription_id,
            "level": level,
            "code": code,
            "event_type": event_type,
            "step_key": step_key,
            "attempt_no": attempt_no,
        }
        active_filters = {column: value for column, value in filters.items() if value is not None}
        where = " AND ".join(["event_id > ?"] + [f"{column} = ?" for column in active_filters])
        async with self._db.transaction() as tx:
            if after_event_id is not None:
                control = await tx.fetchone("SELECT events_pruned_through_id FROM mw_runtime_control WHERE singleton=1")
                assert control is not None
                if after_event_id < control[0]:
                    raise MediaWorkflowError("EVENT_CURSOR_EXPIRED", "The event cursor is older than retained events")
            rows = await tx.fetchall(
                f"SELECT * FROM mw_job_events WHERE {where} ORDER BY event_id LIMIT ?",
                (after_event_id or 0, *active_filters.values(), limit),
            )
        return [_event_view(row) for row in rows]

    async def prune(self, before_ms: int) -> int:
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                """
                DELETE FROM mw_job_events
                WHERE created_at_ms < ?
                  AND NOT EXISTS (SELECT 1 FROM mw_outbox AS o WHERE o.source_event_id=mw_job_events.event_id)
                  AND NOT EXISTS (
                     SELECT 1 FROM mw_operation_receipts AS r
                     WHERE r.operation_key=mw_job_events.operation_key AND r.state IN ('prepared','dispatched','unknown')
                  )
                RETURNING event_id
                """,
                (before_ms,),
            )
            if rows:
                await tx.execute(
                    "UPDATE mw_runtime_control SET events_pruned_through_id=max(events_pruned_through_id,?) WHERE singleton=1",
                    (max(row[0] for row in rows),),
                )
            return len(rows)
