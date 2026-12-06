"""A single tick loop can submit any explicitly configured schedule subject."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext
from services.media_workflows.db import SqlTransaction
from services.media_workflows.stores.events import EventStore
from services.media_workflows.stores.schedules import SUBJECT_TYPES, CronSchedule, ScheduleStore

_LOG = logging.getLogger(__name__)
_LIBRARY_OWNER = "library:default"


def coalesce_due(due_at_ms: tuple[int, ...]) -> tuple[int | None, int]:
    unique = set(due_at_ms)
    return (max(unique), len(unique)) if unique else (None, 0)


def _cron_window(cron: str, timezone: str, first_ms: int, now_ms: int) -> tuple[int | None, int, int | None]:
    clock = CronSchedule(cron, timezone)
    due_at_ms, count = clock.coalesced(first_ms, now_ms)
    return due_at_ms, count, clock.next_after(now_ms)


@dataclass(frozen=True, slots=True)
class ScheduleOccurrence:
    schedule_id: str
    subject_type: str
    subject_id: str
    due_at_ms: int
    coalesced_count: int
    now_ms: int
    config_revision: int
    context: CommandContext


type ScheduleHandler = Callable[[SqlTransaction, ScheduleOccurrence], Awaitable[str | None]]


class Scheduler:
    def __init__(self, schedules: ScheduleStore, handlers: Mapping[str, ScheduleHandler], *, events: EventStore | None = None) -> None:
        if handlers.keys() - SUBJECT_TYPES:
            raise ValueError("Unsupported schedule subject type")
        self.schedules = schedules
        self._handlers = dict(handlers)
        self.events = events

    async def tick(self, now_ms: int) -> int:
        """Submit every due schedule; one that cannot start is recorded and waits for its next occurrence."""
        submitted = 0
        for candidate in await self.schedules.due(now_ms, self._handlers.keys()):
            window = await asyncio.to_thread(_cron_window, candidate["cron"], candidate["timezone"], candidate["next_run_at_ms"], now_ms)
            try:
                submitted += await self._submit(candidate, window, now_ms)
            except MediaWorkflowError as exc:
                if exc.code == "MEDIA_DB_BUSY":
                    raise
                await self._skip(candidate, window, now_ms, exc.code, "WARNING")
            except Exception:
                # A defect in one subject's handler must not stop every other schedule; the traceback goes to the log.
                _LOG.exception("定时任务的处理出错，这一轮跳过，等下一次计划时间：schedule_id=%s", candidate["schedule_id"])
                await self._skip(candidate, window, now_ms, "SCHEDULE_HANDLER_FAILED", "ERROR")
        return submitted

    async def _occurrence_in(self, tx: SqlTransaction, candidate, window, now_ms: int) -> ScheduleOccurrence | None:
        """The occurrence this tick owns, or None when another tick or an edit already moved the schedule."""
        due_at_ms, count, _ = window
        row = await self.schedules.due_in(tx, candidate["schedule_id"], now_ms)
        if row is None or row["revision"] != candidate["revision"] or row["next_run_at_ms"] != candidate["next_run_at_ms"]:
            return None
        if due_at_ms is None:
            raise RuntimeError("Persisted schedule has no matching due occurrence")
        context = CommandContext(
            actor_key="system:scheduler",
            origin="scheduler",
            request_id=uuid4().hex,
            trace_id=uuid4().hex,
            backend_instance_id=f"native:{row['runtime_instance_id']}",
        )
        return ScheduleOccurrence(row["schedule_id"], row["subject_type"], row["subject_id"], due_at_ms, count, now_ms, row["active_config_revision"], context)

    async def _submit(self, candidate, window, now_ms: int) -> int:
        _, _, next_run_ms = window
        async with self.schedules.db.transaction() as tx:
            occurrence = await self._occurrence_in(tx, candidate, window, now_ms)
            if occurrence is None:
                return 0
            existing = await tx.fetchone(
                "SELECT job_id FROM mw_schedule_occurrences WHERE schedule_id=? AND due_at_ms=?", (occurrence.schedule_id, occurrence.due_at_ms)
            )
            job_id = None if existing is not None else await self._handlers[occurrence.subject_type](tx, occurrence)
            await self.schedules.advance_in(
                tx, occurrence.schedule_id, next_run_ms, due_at_ms=occurrence.due_at_ms, count=occurrence.coalesced_count, job_id=job_id
            )
        return int(job_id is not None)

    async def _skip(self, candidate, window, now_ms: int, code: str, level: str) -> None:
        """Move a schedule that could not start to its next occurrence and say why where its subject's events are read."""
        _, _, next_run_ms = window
        async with self.schedules.db.transaction() as tx:
            occurrence = await self._occurrence_in(tx, candidate, window, now_ms)
            if occurrence is None:
                return
            await self.schedules.advance_in(
                tx, occurrence.schedule_id, next_run_ms, due_at_ms=occurrence.due_at_ms, count=occurrence.coalesced_count, job_id=None
            )
            if self.events is not None:
                subscription = occurrence.subject_type == "subscription" and await tx.fetchone(
                    "SELECT 1 FROM mw_subscriptions WHERE subscription_id=?", (occurrence.subject_id,)
                )
                await self.events.append_in(
                    tx,
                    "log.recorded",
                    context=occurrence.context,
                    owner_key=_LIBRARY_OWNER,
                    subscription_id=occurrence.subject_id if subscription else None,
                    code=code,
                    level=level,
                    payload={
                        "message": "定时任务这一轮没能开始，等下一次计划时间再试",
                        "subject_type": occurrence.subject_type,
                        "subject_id": occurrence.subject_id,
                    },
                    now_ms=now_ms,
                )
