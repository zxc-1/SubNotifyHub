"""Persist cron definitions and translate local wall times into UTC occurrences."""

import re
from collections.abc import Collection, Iterator
from datetime import UTC, datetime, timedelta
from sqlite3 import Row
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import CroniterBadDateError, croniter

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.events import wall_time_ms

SUBJECT_TYPES = frozenset({"subscription", "strm_profile", "telegram_command", "automation", "playback_cleanup", "strm_task", "maintenance_task"})
NO_NEXT_RUN = -1
_SECOND = timedelta(seconds=1)
_RANDOM_FIELDS = re.compile(r"(?:^|[\s,])[hr](?:$|[\s,(/])", re.IGNORECASE)


class CronSchedule:
    def __init__(self, expression: str, timezone: str) -> None:
        if len(expression.split()) not in (5, 6, 7) or _RANDOM_FIELDS.search(expression) or not croniter.is_valid(expression):
            raise MediaWorkflowError("VALIDATION_ERROR", "Cron 必须是确定性的 5、6 或 7 字段表达式")
        try:
            self.zone = ZoneInfo(timezone)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise MediaWorkflowError("VALIDATION_ERROR", "Cron 必须指定有效的 IANA 时区") from exc
        self.expression = expression

    def _matches(self, local: datetime) -> Iterator[datetime]:
        # Legacy extended expressions put seconds in field 6 and year in field 7.
        iterator = croniter(self.expression, local, max_years_between_matches=130, second_at_beginning=False)
        while True:
            try:
                yield iterator.get_next(datetime)
            except CroniterBadDateError:
                return

    def _instants(self, local: datetime) -> list[int]:
        """Round-trip each fold so nonexistent local times have no occurrence."""
        instants = []
        for fold in (0, 1):
            utc = local.replace(tzinfo=self.zone, fold=fold).astimezone(UTC)
            restored = utc.astimezone(self.zone)
            if restored.replace(tzinfo=None) == local and restored.fold == fold:
                instants.append(int(utc.timestamp() * 1000))
        return instants

    @staticmethod
    def _fold_duration(local: datetime) -> timedelta:
        return local.replace(fold=0).utcoffset() - local.replace(fold=1).utcoffset()

    def next_after(self, after_ms: int) -> int | None:
        local = datetime.fromtimestamp(after_ms / 1000, self.zone)
        wall = local.replace(tzinfo=None)
        duration = self._fold_duration(local)
        next_run = None
        for match in self._matches(wall):
            instants = [instant for instant in self._instants(match) if instant > after_ms]
            if instants:
                next_run = instants[0]
                break
        if local.fold == 0 and duration > timedelta(0):
            # A second-fold occurrence may have an earlier wall time than the anchor.
            for match in self._matches(wall - duration - _SECOND):
                if match > wall:
                    break
                instants = self._instants(match)
                if len(instants) == 2 and instants[1] > after_ms:
                    return instants[1] if next_run is None else min(next_run, instants[1])
        return next_run

    def coalesced(self, first_ms: int, through_ms: int) -> tuple[int | None, int]:
        if first_ms > through_ms:
            return None, 0
        first = datetime.fromtimestamp(first_ms / 1000, self.zone)
        through = datetime.fromtimestamp(through_ms / 1000, self.zone)
        start = first.replace(tzinfo=None)
        end = through.replace(tzinfo=None)
        if first.fold == 0:
            start -= max(self._fold_duration(first), timedelta(0))
        if through.fold == 1:
            end += self._fold_duration(through)

        latest, count = None, 0
        for match in self._matches(start - _SECOND):
            if match > end:
                break
            for instant in self._instants(match):
                if first_ms <= instant <= through_ms:
                    latest = instant if latest is None else max(latest, instant)
                    count += 1
        return latest, count


class ScheduleStore:
    def __init__(self, db: Db) -> None:
        self.db = db

    async def upsert_in(
        self,
        tx: SqlTransaction,
        subject_type: str,
        subject_id: str,
        cron: str,
        timezone: str,
        enabled: bool,
        *,
        now_ms: int | None = None,
    ) -> str:
        if subject_type not in SUBJECT_TYPES or not subject_id:
            raise MediaWorkflowError("VALIDATION_ERROR", "无效的调度对象")
        parsed = CronSchedule(cron, timezone)
        existing = await tx.fetchone("SELECT * FROM mw_schedules WHERE subject_type=? AND subject_id=?", (subject_type, subject_id))
        if existing and (existing["cron"], existing["timezone"], existing["enabled"]) == (cron, timezone, enabled):
            return existing["schedule_id"]
        next_run = parsed.next_after(wall_time_ms() if now_ms is None else now_ms)
        row = await tx.fetchone(
            """INSERT INTO mw_schedules(schedule_id,subject_type,subject_id,cron,timezone,enabled,next_run_at_ms)
               VALUES(?,?,?,?,?,?,?)
               ON CONFLICT(subject_type,subject_id) DO UPDATE SET cron=excluded.cron,timezone=excluded.timezone,
               enabled=excluded.enabled,next_run_at_ms=excluded.next_run_at_ms,revision=mw_schedules.revision+1
               RETURNING schedule_id""",
            (uuid4().hex, subject_type, subject_id, cron, timezone, enabled, NO_NEXT_RUN if next_run is None else next_run),
        )
        return row["schedule_id"]

    async def due(self, now_ms: int, subject_types: Collection[str]) -> list[Row]:
        marks = ",".join("?" for _ in subject_types)
        return await self.db.fetchall(
            f"""SELECT schedule_id,cron,timezone,revision,next_run_at_ms FROM mw_schedules WHERE enabled=1 AND next_run_at_ms BETWEEN 0 AND ?
                AND (SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1)=0
                AND subject_type IN ({marks}) ORDER BY next_run_at_ms,schedule_id""",
            (now_ms, *subject_types),
        )

    async def due_in(self, tx: SqlTransaction, schedule_id: str, now_ms: int) -> Row | None:
        return await tx.fetchone(
            """SELECT s.*,r.active_config_revision,r.runtime_instance_id FROM mw_schedules s CROSS JOIN mw_runtime_control r
               WHERE s.schedule_id=? AND s.enabled=1 AND s.next_run_at_ms BETWEEN 0 AND ? AND r.scheduler_paused=0""",
            (schedule_id, now_ms),
        )

    async def advance_in(self, tx: SqlTransaction, schedule_id: str, next_run_ms: int | None, *, due_at_ms: int, count: int, job_id: str | None) -> None:
        if job_id is not None:
            await tx.execute(
                "INSERT INTO mw_schedule_occurrences(schedule_id,due_at_ms,job_id,coalesced_count) VALUES(?,?,?,?)",
                (schedule_id, due_at_ms, job_id, count),
            )
        await tx.execute(
            "UPDATE mw_schedules SET next_run_at_ms=? WHERE schedule_id=?",
            (NO_NEXT_RUN if next_run_ms is None else next_run_ms, schedule_id),
        )

    async def statistics(self, owner_key: str = "library:default") -> dict:
        row = await self.db.fetchone(
            """SELECT
                   (SELECT COUNT(*) FROM mw_subscriptions WHERE owner_key=? AND lifecycle<>'archived') AS subscriptions,
                   (SELECT COUNT(*) FROM mw_subscriptions WHERE owner_key=? AND lifecycle='active') AS active_subscriptions,
                   (SELECT COUNT(*) FROM mw_strm_profiles WHERE archived_at_ms IS NULL) AS profiles,
                   (SELECT COUNT(*) FROM mw_strm_profiles WHERE archived_at_ms IS NULL AND enabled=1) AS active_profiles,
                   (SELECT COUNT(*) FROM mw_telegram_command_tasks WHERE archived=0) AS commands,
                   (SELECT COUNT(*) FROM mw_telegram_command_tasks t JOIN mw_schedules s USING(schedule_id)
                     WHERE t.archived=0 AND s.enabled=1) AS active_commands""",
            (owner_key, owner_key),
        )
        profile_scope = owner_key == "library:default"
        return {
            "subscription": {"total": row["subscriptions"], "enabled": row["active_subscriptions"]},
            "strm_profile": {"total": row["profiles"] if profile_scope else 0, "enabled": row["active_profiles"] if profile_scope else 0},
            "telegram_command": {"total": row["commands"] if profile_scope else 0, "enabled": row["active_commands"] if profile_scope else 0},
        }

    async def automation_counts(self) -> dict:
        rows = await self.db.fetchall(
            """SELECT t.kind,count(*) AS total,sum(s.enabled) AS enabled
               FROM mw_automation_tasks t JOIN mw_schedules s USING(schedule_id)
               WHERE t.archived=0 GROUP BY t.kind"""
        )
        return {"auto_save": {"total": 0, "enabled": 0}, "organize": {"total": 0, "enabled": 0}} | {
            row["kind"]: {"total": row["total"], "enabled": row["enabled"]} for row in rows
        }
