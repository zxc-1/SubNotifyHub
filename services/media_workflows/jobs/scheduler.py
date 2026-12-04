"""A single tick loop can submit any explicitly configured schedule subject."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from uuid import uuid4

from domain.media_workflows.models import CommandContext
from services.media_workflows.db import SqlTransaction
from services.media_workflows.stores.schedules import SUBJECT_TYPES, CronSchedule, ScheduleStore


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
    def __init__(self, schedules: ScheduleStore, handlers: Mapping[str, ScheduleHandler]) -> None:
        if handlers.keys() - SUBJECT_TYPES:
            raise ValueError("Unsupported schedule subject type")
        self.schedules = schedules
        self._handlers = dict(handlers)

    async def tick(self, now_ms: int) -> int:
        submitted = 0
        for candidate in await self.schedules.due(now_ms, self._handlers.keys()):
            due_at_ms, count, next_run_ms = await asyncio.to_thread(_cron_window, candidate["cron"], candidate["timezone"], candidate["next_run_at_ms"], now_ms)
            async with self.schedules.db.transaction() as tx:
                row = await self.schedules.due_in(tx, candidate["schedule_id"], now_ms)
                if row is None or row["revision"] != candidate["revision"] or row["next_run_at_ms"] != candidate["next_run_at_ms"]:
                    continue
                if due_at_ms is None:
                    raise RuntimeError("Persisted schedule has no matching due occurrence")
                context = CommandContext(
                    actor_key="system:scheduler",
                    origin="scheduler",
                    request_id=uuid4().hex,
                    trace_id=uuid4().hex,
                    backend_instance_id=f"native:{row['runtime_instance_id']}",
                )
                occurrence = ScheduleOccurrence(
                    row["schedule_id"],
                    row["subject_type"],
                    row["subject_id"],
                    due_at_ms,
                    count,
                    now_ms,
                    row["active_config_revision"],
                    context,
                )
                existing = await tx.fetchone(
                    "SELECT job_id FROM mw_schedule_occurrences WHERE schedule_id=? AND due_at_ms=?", (occurrence.schedule_id, due_at_ms)
                )
                if existing is None:
                    job_id = await self._handlers[occurrence.subject_type](tx, occurrence)
                    submitted += job_id is not None
                else:
                    job_id = None
                await self.schedules.advance_in(tx, occurrence.schedule_id, next_run_ms, due_at_ms=due_at_ms, count=count, job_id=job_id)
        return submitted
