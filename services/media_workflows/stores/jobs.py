"""Durable job queue, execution leases, and operator compare-and-set actions."""

import importlib
import json
from base64 import urlsafe_b64encode
from collections.abc import Callable, Collection
from dataclasses import asdict
from pathlib import Path
from sqlite3 import Row
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobClaim, JobCommand, JobReceipt
from domain.media_workflows.states import CONTROL_JOB_STATES, TERMINAL_JOB_STATES, can_transition_job
from services.media_workflows.config import JobsConfig
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.jobs.display import job_display
from services.media_workflows.stores.events import EventStore, clean_event_text, timestamp, wall_time_ms
from services.media_workflows.stores.job_effects import apply_file_counts, job_effects_in, retain_attempt_counts_in
from services.media_workflows.stores.job_errors import ERROR_DEFAULTS, public_error
from services.media_workflows.stores.job_views import (
    _column_filters,
    _decode_cursor,
    _history_view,
    _public_result,
    _state_filter,
    checkpoint_progress,
    folded_task_name,
    job_detail_in,
    job_progress_in,
    with_previous_counts,
)
from services.media_workflows.stores.outbox import OutboxStore, job_postprocess_in
from services.media_workflows.subscriptions.checkpoints import subscription_step_key

_CONTEXT_FIELDS = ("actor_key", "origin", "request_id", "trace_id", "backend_instance_id", "parent_trace_id", "parent_span_id")
_LEASE_MATCH = "job_id=? AND attempt_no=? AND lease_epoch=? AND lease_owner=?"
_EXECUTABLE = (
    "j.state IN ('queued','waiting_retry') AND j.available_at_ms<=? AND j.lease_owner IS NULL"
    " AND (SELECT queue_paused=0 FROM mw_runtime_control WHERE singleton=1)"
)
_SCAN_CAPACITY = """(j.kind<>'library.scan' OR
    (SELECT COUNT(*) FROM mw_jobs WHERE kind='library.scan' AND lease_owner IS NOT NULL AND lease_until_ms>?) <
    (SELECT coalesce(json_extract(c.payload_json,'$.scan_concurrency'),2)
     FROM mw_config_versions c JOIN mw_runtime_control r ON r.active_config_revision=c.revision WHERE r.singleton=1))"""
_ACTIVE_RUN = ("queued", "running", "waiting_retry", "waiting_external", "waiting_review", "reconciling", "cancel_requested")
_STEPS = frozenset({"pending", "running", "waiting", "confirmed", "failed", "skipped", "unknown"})
_SORT = {
    "created": ("created_at_ms", "job_id"),
    "queue": ("neg_priority", "created_at_ms", "job_id"),
    "delayed": ("available_at_ms", "job_id"),
    "history": ("finished_at_ms", "job_id"),
}
# A job claimed by a live coroutine stays reserved in this process even if its DB lease lapses.
_LOCAL_EXECUTION: dict[str, JobClaim] = {}
# Durable notifications written in the same transaction as the state change: kind -> (module, coroutine).
_FAILED_HOOKS = {"subscription.run": ("services.media_workflows.subscriptions.notifications", "failed_run_in")}
_FINISHED_HOOKS = {
    "telegram.command": ("services.media_workflows.telegram_command_notifications", "command_finished_in"),
    "automation.run": ("services.media_workflows.automation_notifications", "automation_finished_in"),
    "bot.organization": ("services.media_workflows.bot_organization_notifications", "bot_finished_in"),
    "emby.delete": ("services.media_workflows.emby_deletion_notifications", "deletion_finished_in"),
}


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _view_conditions(view: str, now: int) -> tuple[list[str], list]:
    """WHERE terms that define a list view beyond the caller's filters."""
    if view == "queue":
        conditions, parameters = [_EXECUTABLE, _SCAN_CAPACITY], [now, now]
        if local := tuple(_LOCAL_EXECUTION):
            conditions.append("j.job_id NOT IN (" + ",".join("?" for _ in local) + ")")
            parameters.extend(local)
        return conditions, parameters
    if view == "delayed":
        return ["j.state IN ('queued','waiting_retry') AND j.available_at_ms>?"], [now]
    if view == "history":
        return ["j.state IN ('succeeded','partial_success','failed','cancelled')"], []
    return [], []


def _job_context(row: Row) -> CommandContext:
    return CommandContext(**{key: row[key] for key in _CONTEXT_FIELDS})


def _receipt(row: Row, *, created: bool = False) -> JobReceipt:
    return JobReceipt(row["job_id"], row["state"], row["attempt_no"], row["revision"], created)


def _lease_key(claim: JobClaim) -> tuple[str, int, int, str]:
    return claim.job_id, claim.attempt_no, claim.lease_epoch, claim.lease_owner


def _media_error(code: str, message: str | None = None) -> MediaWorkflowError:
    return MediaWorkflowError(code, message or ERROR_DEFAULTS.get(code, code))


def _maintenance_input(row: Row) -> dict:
    return json.loads(row["input_json"]) if row["kind"] == "maintenance.run" else {}


def _timeout_seconds(config_json: str, kind: str, payload: dict) -> int:
    return JobsConfig.model_validate(json.loads(config_json).get("jobs", {})).timeout_for(
        kind, mode=payload.get("mode"), override=payload.get("task_timeout_seconds")
    )


def _active_ms(attempt: Row, now_ms: int) -> int:
    since = attempt["active_since_ms"]
    return attempt["active_elapsed_ms"] + (max(now_ms - since, 0) if since is not None else 0)


def _valid_lease_input(worker_id: str, now_ms: int, lease_ms: int) -> None:
    if not worker_id or type(now_ms) is not int or now_ms < 0 or type(lease_ms) is not int or lease_ms <= 0:
        raise ValueError("Expected a worker ID, nonnegative current time, and positive lease duration")


class JobStore:
    def __init__(self, db: Db, *, clock: Callable[[], int] = wall_time_ms, events: EventStore | None = None, outbox: OutboxStore | None = None) -> None:
        self._db = db
        self.clock = clock
        self.events = events if events is not None else EventStore(db)
        self.outbox = outbox if outbox is not None else OutboxStore(db, events=self.events, clock=clock)

    @classmethod
    async def open(cls, path: Path, *, clock: Callable[[], int] = wall_time_ms) -> "JobStore":
        return cls(await Db.open(path), clock=clock)

    async def close(self) -> None:
        await self._db.close()

    async def create(self, command: JobCommand) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.create_in(tx, command)

    async def create_in(self, tx: SqlTransaction, command: JobCommand) -> JobReceipt:
        existing = await tx.fetchone("SELECT * FROM mw_jobs WHERE kind=? AND dedupe_key=?", (command.kind, command.dedupe_key))
        if existing is None and command.kind in {"subscription.run", "telegram.command", "automation.run", "strm.task", "maintenance.run"}:
            existing = await self._active_run(tx, command.kind, command.subject_ref)
        if existing is not None:
            if existing["owner_key"] != command.owner_key:
                raise _media_error("JOB_ALREADY_ACTIVE", "A matching job already exists")
            return _receipt(existing)
        if command.parent_job_id and await self._ancestor_stopped(tx, command.parent_job_id):
            raise _media_error("LEASE_LOST", "A cancelled ancestor cannot create new work")
        config = await tx.fetchone("SELECT payload_json FROM mw_config_versions WHERE revision=?", (command.config_revision,))
        if config is None:
            raise _media_error("REVISION_CONFLICT", "Job configuration revision does not exist")
        context = command.context
        now = self.clock()
        row = await tx.fetchone(
            """
            INSERT INTO mw_jobs (
              job_id,parent_job_id,kind,subject_ref,owner_key,actor_key,origin,request_id,trace_id,parent_trace_id,parent_span_id,
              backend_instance_id,dedupe_key,state,priority,config_revision,input_json,config_snapshot_json,
              available_at_ms,created_at_ms,updated_at_ms
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,'queued',?,?,?,?,?,?,?) RETURNING *
            """,
            (
                uuid4().hex,
                command.parent_job_id,
                command.kind,
                command.subject_ref,
                command.owner_key,
                context.actor_key,
                context.origin,
                context.request_id,
                context.trace_id,
                context.parent_trace_id,
                context.parent_span_id,
                context.backend_instance_id,
                command.dedupe_key,
                command.priority,
                command.config_revision,
                _dump(command.payload),
                config[0],
                now,
                now,
                now,
            ),
        )
        assert row is not None
        await self._new_attempt(tx, row, context)
        await self._event(tx, row, "job.created", now, context=context)
        return _receipt(row, created=True)

    @staticmethod
    async def _active_run(tx: SqlTransaction, kind: str, subject_ref: str, *, exclude: str = "") -> Row | None:
        marks = ",".join("?" for _ in _ACTIVE_RUN)
        return await tx.fetchone(
            f"SELECT * FROM mw_jobs WHERE kind=? AND subject_ref=? AND state IN ({marks}) AND job_id<>?",
            (kind, subject_ref, *_ACTIVE_RUN, exclude),
        )

    async def _other_active_run(self, tx: SqlTransaction, row: Row) -> Row | None:
        if row["kind"] in {"subscription.run", "telegram.command", "automation.run", "strm.task", "maintenance.run"}:
            return await self._active_run(tx, row["kind"], row["subject_ref"], exclude=row["job_id"])
        return None

    @staticmethod
    async def assert_maintenance_targets_available(tx: SqlTransaction, subject_ref: str, mode: str, targets: list[dict]) -> None:
        identity_key = "binding_id" if mode == "cloud_recycle_bin_clear" else "server_id"
        marks = ",".join("?" for _ in _ACTIVE_RUN)
        active = await tx.fetchall(
            f"""SELECT job_id,input_json FROM mw_jobs WHERE kind='maintenance.run' AND subject_ref<>?
                AND state IN ({marks}) AND json_extract(input_json,'$.mode')=?""",
            (subject_ref, *_ACTIVE_RUN, mode),
        )
        identities = {target[identity_key] for target in targets}
        for job in active:
            previous = json.loads(job["input_json"])
            if identities.intersection(target.get(identity_key) for target in previous.get("targets", [])):
                raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "该账号或服务器已有维护任务", details={"job_id": job["job_id"]})

    @staticmethod
    async def _new_attempt(tx: SqlTransaction, job: Row, context: CommandContext) -> None:
        await tx.execute(
            """
            INSERT INTO mw_job_attempts (job_id,attempt_no,span_id,timeout_seconds,trigger_context_json)
            VALUES (?,?,?,?,?)
            """,
            (
                job["job_id"],
                job["attempt_no"],
                uuid4().hex,
                _timeout_seconds(job["config_snapshot_json"], job["kind"], json.loads(job["input_json"])),
                _dump(asdict(context)),
            ),
        )

    @staticmethod
    async def _get_row(tx: SqlTransaction, job_id: str, owner_key: str | None = None) -> Row:
        row = await tx.fetchone("SELECT * FROM mw_jobs WHERE job_id=? AND (? IS NULL OR owner_key=?)", (job_id, owner_key, owner_key))
        if row is None:
            raise _media_error("NOT_FOUND", "Job not found")
        return row

    @staticmethod
    async def _attempt(tx: SqlTransaction, job: Row) -> Row:
        row = await tx.fetchone("SELECT * FROM mw_job_attempts WHERE job_id=? AND attempt_no=?", (job["job_id"], job["attempt_no"]))
        assert row is not None
        return row

    @staticmethod
    async def _trigger(tx: SqlTransaction, row: Row) -> CommandContext:
        attempt = await JobStore._attempt(tx, row)
        return CommandContext(**json.loads(attempt["trigger_context_json"]))

    async def _event(
        self,
        tx: SqlTransaction,
        row: Row,
        event_type: str,
        now: int,
        *,
        context: CommandContext | None = None,
        fields: dict | None = None,
        code: str | None = None,
        level: str = "INFO",
        step_key: str | None = None,
    ) -> None:
        attribution = context if context is not None else await self._trigger(tx, row)
        payload = {"revision": row["revision"], "state": row["state"], "kind": row["kind"], **(fields or {})}
        if attribution.trace_id != row["trace_id"]:
            payload["original_trace_id"] = row["trace_id"]
        subscription_id = None
        if row["kind"].startswith("subscription."):
            subscription = await tx.fetchone("SELECT subscription_id FROM mw_subscriptions WHERE subscription_id=?", (row["subject_ref"],))
            if subscription is not None:
                subscription_id = subscription[0]
        await self.events.append_in(
            tx,
            event_type,
            context=attribution,
            owner_key=row["owner_key"],
            payload=payload,
            job_id=row["job_id"],
            subscription_id=subscription_id,
            attempt_no=row["attempt_no"],
            step_key=step_key,
            code=code,
            level=level,
            now_ms=now,
        )

    async def claim(self, worker_id: str, now_ms: int, lease_ms: int, *, track_local: bool = False) -> JobClaim | None:
        return await self._claim(worker_id, now_ms, lease_ms, control=False, track_local=track_local)

    async def claim_control(
        self,
        worker_id: str,
        now_ms: int,
        lease_ms: int,
        *,
        track_local: bool = False,
        external_kinds: frozenset[str] | None = None,
    ) -> JobClaim | None:
        return await self._claim(worker_id, now_ms, lease_ms, control=True, track_local=track_local, external_kinds=external_kinds)

    async def _claim(
        self,
        worker: str,
        now: int,
        lease_ms: int,
        *,
        control: bool,
        track_local: bool,
        external_kinds: frozenset[str] | None = None,
    ) -> JobClaim | None:
        _valid_lease_input(worker, now, lease_ms)
        claimed = None
        try:
            async with self._db.transaction() as tx:
                local = tuple(_LOCAL_EXECUTION)
                eligible = _EXECUTABLE
                order = "j.priority DESC,j.created_at_ms,j.job_id"
                params: list[int | str] = [now]
                if control:
                    eligible = """j.available_at_ms<=? AND j.lease_owner IS NULL AND
                        (j.state IN ('waiting_external','reconciling','cancel_requested') OR
                         j.state='waiting_review' AND j.kind='strm.task' AND EXISTS(
                           SELECT 1 FROM mw_job_attempts a WHERE a.job_id=j.job_id AND a.attempt_no=j.attempt_no
                           AND a.started_at_ms IS NOT NULL AND a.started_at_ms+a.timeout_seconds*1000<=?))"""
                    params.append(now)
                    if external_kinds is not None:
                        marks = ",".join("?" for _ in external_kinds)
                        eligible += f" AND (j.state<>'waiting_external' OR j.kind IN ({marks}))"
                        params.extend(external_kinds)
                else:
                    # Enforce the live scan limit in the same write transaction as the claim.
                    eligible += " AND " + _SCAN_CAPACITY
                    params.append(now)
                if local:
                    marks = ",".join("?" for _ in local)
                    eligible += f" AND j.job_id NOT IN ({marks})"
                    params.extend(local)
                row = await tx.fetchone(f"SELECT j.* FROM mw_jobs j WHERE {eligible} ORDER BY {order} LIMIT 1", tuple(params))
                if row is None:
                    return None
                if row["state"] == "waiting_retry":
                    row = await self._change_state(tx, row, "queued", now)
                elif control and row["state"] == "waiting_review":
                    row = await self._change_state(tx, row, "reconciling", now, code="TASK_TIMEOUT")
                next_state = row["state"] if control else "running"
                changed = await tx.fetchone(
                    """
                    UPDATE mw_jobs SET state=?,lease_owner=?,lease_epoch=lease_epoch+1,lease_until_ms=?,
                      revision=revision+1,updated_at_ms=? WHERE job_id=? AND revision=? RETURNING *
                    """,
                    (next_state, worker, now + lease_ms, now, row["job_id"], row["revision"]),
                )
                assert changed is not None
                if not control:
                    await tx.execute(
                        """
                        UPDATE mw_job_attempts SET started_at_ms=coalesce(started_at_ms,?),active_since_ms=?
                        WHERE job_id=? AND attempt_no=?
                        """,
                        (now, now, row["job_id"], row["attempt_no"]),
                    )
                await self._event(tx, changed, "job.updated", now)
                claimed = JobClaim(row["job_id"], row["attempt_no"], changed["lease_epoch"], worker, now + lease_ms)
                if track_local:
                    _LOCAL_EXECUTION[claimed.job_id] = claimed
            return claimed
        except BaseException:
            if track_local and claimed is not None:
                self.untrack(claimed)
            raise

    @staticmethod
    def untrack(claim: JobClaim) -> None:
        if _LOCAL_EXECUTION.get(claim.job_id) == claim:
            del _LOCAL_EXECUTION[claim.job_id]

    async def assert_fence(
        self,
        tx: SqlTransaction,
        claim: JobClaim,
        *,
        now_ms: int | None = None,
        for_dispatch: bool = False,
    ) -> Row:
        now = self.clock() if now_ms is None else now_ms
        row = await tx.fetchone(f"SELECT * FROM mw_jobs WHERE {_LEASE_MATCH} AND lease_until_ms>?", (*_lease_key(claim), now))
        if row is None or row["state"] not in CONTROL_JOB_STATES | {"running"}:
            raise _media_error("LEASE_LOST", "The job execution lease is no longer active")
        if for_dispatch:
            if row["state"] != "running" or row["cancel_requested_at_ms"] is not None:
                raise _media_error("LEASE_LOST", "The job is no longer allowed to dispatch work")
            attempt = await self._attempt(tx, row)
            if _active_ms(attempt, now) >= attempt["timeout_seconds"] * 1000:
                raise _media_error("TASK_TIMEOUT")
        return row

    async def heartbeat(
        self,
        claim: JobClaim,
        now_ms: int,
        lease_ms: int,
        *,
        expected_state: str = "running",
    ) -> None:
        _valid_lease_input(claim.lease_owner, now_ms, lease_ms)
        async with self._db.transaction() as tx:
            row = await self.assert_fence(tx, claim, now_ms=now_ms, for_dispatch=expected_state == "running")
            if row["state"] != expected_state:
                raise _media_error("LEASE_LOST", "The job state changed during execution")
            updated = await tx.execute(
                f"UPDATE mw_jobs SET lease_until_ms=max(lease_until_ms,?) WHERE {_LEASE_MATCH} AND lease_until_ms>?",
                (now_ms + lease_ms, *_lease_key(claim), now_ms),
            )
            if updated == 0:
                raise _media_error("LEASE_LOST", "The job execution lease is no longer active")
            if row["state"] == "running":
                await self._meter(tx, row, now_ms, running=True)

    @staticmethod
    async def _meter(tx: SqlTransaction, row: Row, now: int, *, running: bool = False, charge: bool = True) -> None:
        await tx.execute(
            """
            UPDATE mw_job_attempts SET
              active_elapsed_ms=active_elapsed_ms + CASE WHEN ? THEN max(?-coalesce(active_since_ms,?),0) ELSE 0 END,
              active_since_ms=CASE WHEN ? THEN max(?,coalesce(active_since_ms,?)) ELSE NULL END
            WHERE job_id=? AND attempt_no=?
            """,
            (charge, now, now, running, now, now, row["job_id"], row["attempt_no"]),
        )

    async def checkpoint(self, claim: JobClaim, step_key: str, payload: dict) -> None:
        async with self._db.transaction() as tx:
            await self.checkpoint_in(tx, claim, step_key, payload)

    async def checkpoint_in(self, tx: SqlTransaction, claim: JobClaim, step_key: str, payload: dict) -> None:
        now = self.clock()
        await self.assert_fence(tx, claim, now_ms=now, for_dispatch=True)
        existing = await tx.fetchone("SELECT * FROM mw_job_steps WHERE job_id=? AND step_key=?", (claim.job_id, step_key))
        state = payload.get("state", existing["state"] if existing is not None else "running")
        processed = payload.get("processed", existing["processed"] if existing is not None else 0)
        total = payload.get("total", existing["total"] if existing is not None else None)
        code = payload.get("error_code")
        if (
            not step_key
            or not isinstance(state, str)
            or state not in _STEPS
            or type(processed) is not int
            or processed < 0
            or (total is not None and (type(total) is not int or total < 0))
            or (code is not None and not isinstance(code, str))
        ):
            raise _media_error("VALIDATION_ERROR", "Invalid job step checkpoint")
        if existing is not None and existing["state"] == "confirmed":
            return
        payload = with_previous_counts(payload, existing, processed, total)
        await tx.execute(
            """
            INSERT INTO mw_job_steps (job_id,step_key,ordinal,state,checkpoint_json,processed,total,error_code,updated_at_ms)
            VALUES (?,?,(SELECT coalesce(max(ordinal)+1,0) FROM mw_job_steps WHERE job_id=?),?,?,?,?,?,?)
            ON CONFLICT(job_id,step_key) DO UPDATE SET state=excluded.state,checkpoint_json=excluded.checkpoint_json,
                processed=excluded.processed,total=excluded.total,error_code=excluded.error_code,updated_at_ms=excluded.updated_at_ms
            """,
            (claim.job_id, step_key, claim.job_id, state, _dump(payload), processed, total, clean_event_text(code) if code else None, now),
        )
        changed = await tx.fetchone(
            f"UPDATE mw_jobs SET revision=revision+1,updated_at_ms=? WHERE {_LEASE_MATCH} AND lease_until_ms>? RETURNING *",
            (now, *_lease_key(claim), now),
        )
        if changed is None:
            raise _media_error("LEASE_LOST", "The job execution lease is no longer active")
        await self._event(
            tx,
            changed,
            "job.updated",
            now,
            step_key=step_key,
            code=code,
            fields={"progress": checkpoint_progress(step_key, payload, processed, total)},
        )

    @staticmethod
    async def _has_unresolved(tx: SqlTransaction, job_id: str) -> bool:
        return (
            await tx.fetchone(
                """WITH RECURSIVE descendants AS (
                   SELECT child.job_id,child.state FROM mw_jobs child JOIN mw_jobs parent ON parent.job_id=child.parent_job_id
                   WHERE parent.job_id=? AND parent.kind IN ('automation.run','strm.task')
                   UNION ALL
                   SELECT child.job_id,child.state FROM mw_jobs child JOIN descendants d ON child.parent_job_id=d.job_id
               )
               SELECT 1 FROM mw_operation_receipts WHERE job_id=? AND state IN ('dispatched','unknown')
               UNION ALL SELECT 1 FROM descendants WHERE state NOT IN ('succeeded','partial_success','failed','cancelled') LIMIT 1""",
                (job_id, job_id),
            )
            is not None
        )

    async def has_unresolved(self, claim: JobClaim) -> bool:
        async with self._db.transaction() as tx:
            await self.assert_fence(tx, claim)
            return await self._has_unresolved(tx, claim.job_id)

    @staticmethod
    async def _has_pending_cleanup(tx: SqlTransaction, job_id: str) -> bool:
        # Share publication reserves a path before its atomic filesystem write.
        return (
            await tx.fetchone(
                """SELECT 1 FROM mw_job_steps s JOIN mw_jobs j USING(job_id)
               JOIN mw_share_play_sources p ON p.source_id=json_extract(s.checkpoint_json,'$.source.source_id')
               WHERE s.job_id=? AND j.kind='share.strm' AND s.step_key LIKE 'share_strm:%'
               AND coalesce(json_extract(s.checkpoint_json,'$.state'),'')<>'confirmed'
               AND p.revoked_at_ms IS NULL LIMIT 1""",
                (job_id,),
            )
            is not None
        )

    async def finish(self, claim: JobClaim, state: str, result: dict) -> None:
        if state not in TERMINAL_JOB_STATES:
            raise _media_error("INVALID_STATE", "finish requires a terminal state")
        await self.transition(claim, state, result, expected_state="running")

    async def transition(
        self,
        claim: JobClaim,
        next_state: str,
        result: dict | None = None,
        available_at_ms: int | None = None,
        *,
        expected_state: str | None = None,
        code: str | None = None,
        new_attempt: bool = False,
        message: str | None = None,
    ) -> None:
        async with self._db.transaction() as tx:
            now = self.clock()
            row = await self.assert_fence(tx, claim, now_ms=now, for_dispatch=expected_state == "running")
            if expected_state is not None and row["state"] != expected_state:
                raise _media_error("LEASE_LOST", "The job state changed during execution")
            current = row["state"]
            if current == "running" and expected_state is None:
                await self.assert_fence(tx, claim, now_ms=now, for_dispatch=True)
            cancellation = row["cancel_requested_at_ms"] is not None
            deferred = current == next_state and current in CONTROL_JOB_STATES and available_at_ms is not None and available_at_ms > now
            if not deferred and not can_transition_job(current, next_state, cancellation_requested=cancellation):
                raise _media_error("INVALID_STATE", "The requested job state transition is unavailable")
            if next_state in TERMINAL_JOB_STATES | {"queued", "waiting_retry"} and await self._has_unresolved(tx, row["job_id"]):
                raise _media_error("OPERATION_OUTCOME_UNKNOWN")
            if next_state == "queued":
                attempt = await self._attempt(tx, row)
                if _active_ms(attempt, now) >= attempt["timeout_seconds"] * 1000:
                    raise _media_error("TASK_TIMEOUT")
            if new_attempt and (current, next_state) != ("running", "waiting_retry"):
                raise _media_error("INVALID_STATE", "A fresh attempt requires a retryable execution failure")
            updated = await self._change_state(
                tx, row, next_state, now, result=result, available_at_ms=available_at_ms, code=code, message=message, claim=claim
            )
            if new_attempt:
                attempt = await self._attempt(tx, row)
                await tx.execute(
                    "UPDATE mw_job_attempts SET finished_at_ms=?,outcome='failed',error_code=? WHERE job_id=? AND attempt_no=?",
                    (now, code, claim.job_id, claim.attempt_no),
                )
                fresh = await tx.fetchone(
                    "UPDATE mw_jobs SET attempt_no=attempt_no+1, revision=revision+1 WHERE job_id=? AND revision=? RETURNING *",
                    (claim.job_id, updated["revision"]),
                )
                trigger = CommandContext(**json.loads(attempt["trigger_context_json"]))
                await self._new_attempt(tx, fresh, trigger)
                await self._event(tx, fresh, "job.updated", now, context=trigger, fields={"message": "已安排下一次读取尝试"})

    async def _change_state(
        self,
        tx: SqlTransaction,
        row: Row,
        state: str,
        now: int,
        *,
        result: dict | None = None,
        available_at_ms: int | None = None,
        code: str | None = None,
        message: str | None = None,
        context: CommandContext | None = None,
        fields: dict | None = None,
        claim: JobClaim | None = None,
        preserve_lease: bool = False,
        charge: bool = True,
    ) -> Row:
        terminal = state in TERMINAL_JOB_STATES
        if code is not None:
            code = clean_event_text(code)
        error_code = code
        error_message = clean_event_text(message) if message and code is not None else None
        if state not in {"queued", "succeeded"} and (code is None or row["error_code"] == "TASK_TIMEOUT"):
            # 沿用原来的错误码时，说明也一起沿用
            error_code, error_message = row["error_code"], row["error_message"]
        sql = """
            UPDATE mw_jobs SET state=?, revision=revision+1, updated_at_ms=?,available_at_ms=?,
              lease_owner=CASE WHEN ? THEN lease_owner END,lease_until_ms=CASE WHEN ? THEN lease_until_ms END,
              cancel_requested_at_ms=CASE WHEN ? THEN coalesce(cancel_requested_at_ms,?) ELSE cancel_requested_at_ms END,
              result_json=coalesce(?,result_json),error_code=?,error_message=?,finished_at_ms=?
            WHERE job_id=? AND revision=?
        """
        params = (
            state,
            now,
            available_at_ms if available_at_ms is not None else now,
            preserve_lease,
            preserve_lease,
            state == "cancel_requested",
            now,
            _dump(result) if result is not None else None,
            error_code,
            error_message or ERROR_DEFAULTS.get(error_code, error_code),
            now if terminal else None,
            row["job_id"],
            row["revision"],
        )
        if claim is not None:
            sql += " AND " + _LEASE_MATCH
            params += _lease_key(claim)
        updated = await tx.fetchone(sql + " RETURNING *", params)
        if updated is None:
            raise _media_error("LEASE_LOST" if claim is not None else "REVISION_CONFLICT", "The job changed before it could be updated")
        if not preserve_lease:
            await self._meter(tx, row, now, charge=charge)
        if terminal:
            await tx.execute(
                "UPDATE mw_job_attempts SET finished_at_ms=?,outcome=?,error_code=? WHERE job_id=? AND attempt_no=?",
                (now, state, updated["error_code"], row["job_id"], row["attempt_no"]),
            )
        event_level = "ERROR" if state == "failed" else "WARNING" if code else "INFO"
        await self._event(tx, updated, "job.finished" if terminal else "job.updated", now, context=context, fields=fields, code=code, level=event_level)
        await self._notify_finished_in(tx, updated, state, context, now)
        return updated

    async def _notify_finished_in(self, tx: SqlTransaction, updated: Row, state: str, context: CommandContext | None, now: int) -> None:
        hook = _FAILED_HOOKS.get(updated["kind"]) if state == "failed" else None
        if hook is None and state in TERMINAL_JOB_STATES:
            hook = _FINISHED_HOOKS.get(updated["kind"])
        if hook is None:
            return
        # Notification modules import job helpers, so they stay lazily resolved.
        finished_in = getattr(importlib.import_module(hook[0]), hook[1])
        await finished_in(self.outbox, tx, self.events, updated, context or await self._trigger(tx, updated), now)

    async def timeout(self, claim: JobClaim, now_ms: int) -> None:
        async with self._db.transaction() as tx:
            row = await self.assert_fence(tx, claim, now_ms=now_ms)
            if row["state"] != "running" or row["cancel_requested_at_ms"] is not None:
                raise _media_error("LEASE_LOST", "The job state changed before its watchdog expired")
            attempt = await self._attempt(tx, row)
            if _active_ms(attempt, now_ms) < attempt["timeout_seconds"] * 1000:
                raise ValueError("Job timeout has not elapsed")
            state = "reconciling" if await self._has_unresolved(tx, claim.job_id) or await self._has_pending_cleanup(tx, claim.job_id) else "failed"
            await self._change_state(tx, row, state, now_ms, code="TASK_TIMEOUT", claim=claim)

    async def recover_expired(self, now_ms: int) -> int:
        async with self._db.transaction() as tx:
            return len(await self.recover_expired_in(tx, now_ms))

    async def recover_expired_in(self, tx: SqlTransaction, now_ms: int, *, stale_before_ms: int | None = None, owner_key: str | None = None) -> list[dict]:
        local = tuple(_LOCAL_EXECUTION)
        where, args = ["lease_until_ms<=?"], [min(now_ms, stale_before_ms) if stale_before_ms is not None else now_ms]
        if owner_key is not None:
            where.append("owner_key=?")
            args.append(owner_key)
        if local:
            where.append("job_id NOT IN (" + ",".join("?" for _ in local) + ")")
            args.extend(local)
        rows = await tx.fetchall("SELECT * FROM mw_jobs WHERE " + " AND ".join(where) + " ORDER BY lease_until_ms,job_id LIMIT 100", args)
        result = []
        for row in rows:
            await self._recover(tx, row, now_ms, charge=False)
            recovered = await self._get_row(tx, row["job_id"], owner_key)
            result.append(asdict(_receipt(recovered)))
        return result

    async def release_after_stop(self, claim: JobClaim) -> None:
        """Release or recover a still-owned lease after a local execution has exited."""
        async with self._db.transaction() as tx:
            row = await tx.fetchone(f"SELECT * FROM mw_jobs WHERE {_LEASE_MATCH}", _lease_key(claim))
            if row is not None:
                await self._recover(tx, row, self.clock(), charge=True)

    async def _recover(self, tx: SqlTransaction, row: Row, now: int, *, charge: bool) -> None:
        state, code = row["state"], None
        if state in {"running", "cancel_requested"}:
            unknown = await self._has_unresolved(tx, row["job_id"])
            pending_cleanup = await self._has_pending_cleanup(tx, row["job_id"])
            if state == "cancel_requested":
                state = "reconciling" if unknown or pending_cleanup or row["kind"] in {"automation.run", "strm.task"} else "cancelled"
            else:
                attempt = await self._attempt(tx, row)
                used = _active_ms(attempt, now) if charge else attempt["active_elapsed_ms"]
                if used >= attempt["timeout_seconds"] * 1000:
                    state, code = ("reconciling" if unknown or pending_cleanup else "failed"), "TASK_TIMEOUT"
                else:
                    state = "reconciling" if unknown else "queued"
            if unknown and code is None:
                code = "OPERATION_OUTCOME_UNKNOWN"
        await self._change_state(tx, row, state, now, code=code, charge=charge)

    @staticmethod
    def _check_revision(row: Row, expected: int) -> None:
        if type(expected) is not int or row["revision"] != expected:
            raise _media_error("REVISION_CONFLICT", "The job revision has changed")

    async def cancel(
        self,
        job_id: str,
        expected_revision: int,
        *,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.cancel_in(tx, job_id, expected_revision, context=context, owner_key=owner_key)

    async def cancel_in(
        self,
        tx: SqlTransaction,
        job_id: str,
        expected_revision: int,
        *,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        row = await self._get_row(tx, job_id, owner_key)
        current = row["state"]
        # Older callers could mark a review cancelled while its write receipt was still open.
        needs_reconciliation = await self._has_unresolved(tx, job_id) or await self._has_pending_cleanup(tx, job_id)
        reopen = current == "cancelled" and needs_reconciliation
        if not reopen and (current == "cancelled" or (row["cancel_requested_at_ms"] is not None and current != "waiting_review")):
            return _receipt(row)
        self._check_revision(row, expected_revision)
        needs_control = reopen or current in CONTROL_JOB_STATES | {"running"} or (current == "waiting_review" and needs_reconciliation)
        state = "cancel_requested" if needs_control else "cancelled"
        if reopen:
            if other := await self._other_active_run(tx, row):
                raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "A subscription run is already active", details={"existing_id": other["job_id"]})
            await tx.execute(
                "UPDATE mw_job_attempts SET finished_at_ms=NULL,outcome=NULL,error_code=NULL WHERE job_id=? AND attempt_no=?",
                (job_id, row["attempt_no"]),
            )
        elif not can_transition_job(current, state):
            raise _media_error("INVALID_STATE", "The job cannot be cancelled in its current state")
        updated = await self._change_state(tx, row, state, self.clock(), context=context, preserve_lease=state == "cancel_requested")
        if row["kind"] == "subscription.run":
            await self._cancel_subscription_dependencies(tx, row, context)
        elif row["kind"] == "library.scan":
            await self._cancel_strm_followup(tx, row, context)
        return _receipt(updated)

    async def _cancel_strm_followup(self, tx: SqlTransaction, scan: Row, context: CommandContext | None) -> None:
        child = await tx.fetchone(
            "SELECT * FROM mw_jobs WHERE parent_job_id=? AND kind='strm.generate' AND dedupe_key=? AND owner_key=?",
            (scan["job_id"], f"strm-followup:{scan['job_id']}", scan["owner_key"]),
        )
        if child and child["state"] not in TERMINAL_JOB_STATES:
            await self.cancel_in(tx, child["job_id"], child["revision"], context=context, owner_key=scan["owner_key"])

    async def _cancel_subscription_dependencies(self, tx: SqlTransaction, parent: Row, context: CommandContext | None) -> None:
        # Include grandchildren of completed plan builders and transfers borrowed from another run.
        descendants = await tx.fetchall(
            """WITH RECURSIVE children(job_id) AS (
                 SELECT job_id FROM mw_jobs WHERE parent_job_id=?
                 UNION SELECT j.job_id FROM mw_jobs j JOIN children c ON j.parent_job_id=c.job_id
               ), dependencies(job_id) AS (
                 SELECT job_id FROM children UNION
                 SELECT d.value FROM mw_job_steps s,json_tree(s.checkpoint_json) d
                 JOIN mw_jobs referenced ON referenced.job_id=d.value
                 WHERE s.job_id=? AND referenced.kind='transfer.execute'
               ) SELECT j.* FROM mw_jobs j JOIN dependencies d USING(job_id) WHERE j.owner_key=?""",
            (parent["job_id"], parent["job_id"], parent["owner_key"]),
        )
        for child in descendants:
            if child["state"] in TERMINAL_JOB_STATES or child["kind"] == "acquisition.offline":
                continue
            if child["kind"] == "transfer.execute" and await self._has_other_subscriber(tx, child, parent["job_id"]):
                continue
            await self.cancel_in(tx, child["job_id"], child["revision"], context=context, owner_key=parent["owner_key"])

    async def retry(
        self,
        job_id: str,
        expected_revision: int,
        *,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.retry_in(tx, job_id, expected_revision, context=context, owner_key=owner_key)

    async def retry_in(
        self,
        tx: SqlTransaction,
        job_id: str,
        expected_revision: int,
        *,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if row["state"] not in {"failed", "partial_success"}:
            raise _media_error("INVALID_STATE", "Only failed or partially successful jobs can be retried")
        if await self._retry_blocked_by_cancel(tx, row):
            raise _media_error("INVALID_STATE", "A cancelled ancestor cannot restart exclusive work")
        if await self._has_unresolved(tx, job_id):
            raise _media_error("OPERATION_OUTCOME_UNKNOWN")
        if await self._telegram_sent(tx, row):
            raise _media_error("INVALID_STATE", "该指令已经发送，请核验结果；再次执行须新建一次运行")
        if maintenance := _maintenance_input(row):
            if maintenance.get("admission_error"):
                raise _media_error("INVALID_STATE", "维护任务尚未获得执行目标，请新建一次运行")
            await self.assert_maintenance_targets_available(tx, row["subject_ref"], maintenance["mode"], maintenance["targets"])
        if active := await self._other_active_run(tx, row):
            raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "A subscription run is already active", details={"existing_id": active["job_id"]})
        from services.media_workflows.strm.versions import validate_retry

        await validate_retry(tx, row)
        now = self.clock()
        await retain_attempt_counts_in(tx, row)
        updated = await tx.fetchone(
            """
            UPDATE mw_jobs SET state='queued', attempt_no=attempt_no+1, revision=revision+1, updated_at_ms=?,available_at_ms=?,
              cancel_requested_at_ms=NULL,result_json=NULL,error_code=NULL,error_message=NULL,finished_at_ms=NULL
            WHERE job_id=? AND revision=? RETURNING *
            """,
            (now, now, job_id, expected_revision),
        )
        assert updated is not None
        trigger = context or _job_context(row)
        await self._new_attempt(tx, updated, trigger)
        await self._event(tx, updated, "job.updated", now, context=trigger, fields={"message": "已安排重新执行"})
        return _receipt(updated)

    @staticmethod
    async def _telegram_sent(tx: SqlTransaction, row: Row) -> bool:
        if row["kind"] != "telegram.command":
            return False
        return (
            await tx.fetchone(
                "SELECT 1 FROM mw_operation_receipts WHERE job_id=? AND kind='telegram.command' AND state='confirmed' LIMIT 1",
                (row["job_id"],),
            )
            is not None
        )

    @staticmethod
    async def _ancestor_stopped(tx: SqlTransaction, parent_id: str) -> bool:
        stopped = await tx.fetchone(
            """WITH RECURSIVE ancestors(job_id,parent_job_id,state,cancel_requested_at_ms) AS (
                 SELECT job_id,parent_job_id,state,cancel_requested_at_ms FROM mw_jobs WHERE job_id=?
                 UNION SELECT j.job_id,j.parent_job_id,j.state,j.cancel_requested_at_ms
                 FROM mw_jobs j JOIN ancestors a ON j.job_id=a.parent_job_id
               ) SELECT 1 FROM ancestors WHERE state='cancelled' OR cancel_requested_at_ms IS NOT NULL LIMIT 1""",
            (parent_id,),
        )
        return stopped is not None

    @staticmethod
    async def _has_other_subscriber(tx: SqlTransaction, child: Row, excluded_job: str) -> bool:
        shared = await tx.fetchone(
            """SELECT 1 FROM mw_jobs p WHERE p.kind='subscription.run' AND p.owner_key=?
               AND p.job_id<>? AND p.cancel_requested_at_ms IS NULL
               AND p.state IN ('queued','running','waiting_retry','waiting_external','waiting_review','reconciling')
               AND (p.job_id=? OR EXISTS(
                 SELECT 1 FROM mw_job_steps s,json_tree(s.checkpoint_json) d
                 WHERE s.job_id=p.job_id AND d.value=?)) LIMIT 1""",
            (child["owner_key"], excluded_job, child["parent_job_id"], child["job_id"]),
        )
        return shared is not None

    async def _retry_blocked_by_cancel(self, tx: SqlTransaction, row: Row) -> bool:
        parent = row["parent_job_id"]
        if not parent or row["kind"] == "acquisition.offline" or not await self._ancestor_stopped(tx, parent):
            return False
        return row["kind"] != "transfer.execute" or not await self._has_other_subscriber(tx, row, parent)

    async def resume(
        self,
        job_id: str,
        expected_revision: int,
        reason: str,
        *,
        analysis_ref: dict | None = None,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.resume_in(tx, job_id, expected_revision, reason, analysis_ref=analysis_ref, context=context, owner_key=owner_key)

    async def resume_in(
        self,
        tx: SqlTransaction,
        job_id: str,
        expected_revision: int,
        reason: str,
        *,
        analysis_ref: dict | None = None,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if row["state"] != "waiting_review" or row["cancel_requested_at_ms"] is not None:
            raise _media_error("INVALID_STATE", "This job is not awaiting a resumable review")
        if not isinstance(reason, str) or not reason.strip():
            raise _media_error("VALIDATION_ERROR", "A review reason is required")
        if await self._has_unresolved(tx, job_id):
            raise _media_error("OPERATION_OUTCOME_UNKNOWN")
        if row["error_code"] == "ANALYSIS_REVIEW_REQUIRED" and analysis_ref is None:
            raise _media_error("ANALYSIS_REVIEW_REQUIRED", "A confirmed analysis revision is required")
        fields = {"message": reason.strip()}
        payload = json.loads(row["input_json"])
        result = json.loads(row["result_json"] or "{}")
        refresh_inventory = row["kind"] == "subscription.run" and result.get("outcome") == "inventory_review_required"
        if analysis_ref is not None:
            if (
                not isinstance(analysis_ref, dict)
                or not isinstance(analysis_ref.get("analysis_id"), str)
                or type(analysis_ref.get("revision")) is not int
                or analysis_ref["revision"] <= 0
            ):
                raise _media_error("VALIDATION_ERROR", "Invalid analysis reference")
            analysis_id, revision = analysis_ref["analysis_id"], analysis_ref["revision"]
            analysis = await tx.fetchone(
                """
                SELECT 1 FROM mw_analyses a JOIN mw_jobs j ON a.job_id=j.job_id
                WHERE a.analysis_id=? AND a.confirmed_revision=? AND j.owner_key=?
                """,
                (analysis_id, revision, row["owner_key"]),
            )
            if analysis is None:
                raise _media_error("ANALYSIS_REVIEW_REQUIRED", "The referenced analysis revision has not been confirmed")
            inventory_review = (
                refresh_inventory
                or row["kind"] == "subscription.run"
                and await tx.fetchone(
                    "SELECT 1 FROM mw_job_steps WHERE job_id=? AND step_key=? AND state<>'confirmed'",
                    (job_id, subscription_step_key("inventory_library", row["attempt_no"], payload)),
                )
            )
            if inventory_review and result.get("analysis_id") not in (None, analysis_id):
                raise _media_error("ANALYSIS_REVIEW_REQUIRED", "Confirm the analysis awaiting inventory review")
            reference_key = "inventory_analysis_ref" if inventory_review else "analysis_ref"
            fields["previous_analysis_ref"] = payload.get(reference_key)
            fields["analysis_ref"] = {"analysis_id": analysis_id, "revision": revision}
            payload[reference_key] = fields["analysis_ref"]
        if refresh_inventory:
            payload["inventory_review"] = {"attempt_no": row["attempt_no"], "revision": expected_revision}
        if refresh_inventory or analysis_ref is not None:
            await tx.execute("UPDATE mw_jobs SET input_json=? WHERE job_id=? AND revision=?", (_dump(payload), job_id, expected_revision))
        updated = await self._change_state(tx, row, "queued", self.clock(), context=context, fields=fields)
        return _receipt(updated)

    async def finish_review_in(
        self,
        tx: SqlTransaction,
        job_id: str,
        expected_revision: int,
        state: str,
        result: dict,
        *,
        context: CommandContext,
        owner_key: str,
        code: str | None = None,
    ) -> JobReceipt:
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if row["state"] != "waiting_review" or row["lease_owner"] is not None or state not in {"succeeded", "failed"}:
            raise _media_error("INVALID_STATE", "Only an unleased review can be completed from verified evidence")
        if await self._has_unresolved(tx, job_id):
            raise _media_error("OPERATION_OUTCOME_UNKNOWN")
        if row["cancel_requested_at_ms"] is not None:
            state = "cancelled"
        updated = await self._change_state(tx, row, state, self.clock(), result=result, code=code, context=context)
        return _receipt(updated)

    async def reprioritize(
        self,
        job_id: str,
        expected_revision: int,
        priority: int,
        *,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        async with self._db.transaction() as tx:
            return await self.reprioritize_in(tx, job_id, expected_revision, priority, context=context, owner_key=owner_key)

    async def reprioritize_in(
        self,
        tx: SqlTransaction,
        job_id: str,
        expected_revision: int,
        priority: int,
        *,
        context: CommandContext | None = None,
        owner_key: str | None = None,
    ) -> JobReceipt:
        if type(priority) is not int or not 0 <= priority <= 100:
            raise _media_error("VALIDATION_ERROR", "Job priority must be between 0 and 100")
        row = await self._get_row(tx, job_id, owner_key)
        self._check_revision(row, expected_revision)
        if row["state"] not in {"queued", "waiting_retry"}:
            raise _media_error("INVALID_STATE", "Only queued or delayed jobs can change priority")
        if row["priority"] == priority:
            return _receipt(row)
        now = self.clock()
        updated = await tx.fetchone(
            "UPDATE mw_jobs SET priority=?,revision=revision+1,updated_at_ms=? WHERE job_id=? AND revision=? RETURNING *",
            (priority, now, job_id, expected_revision),
        )
        assert updated is not None
        await self._event(tx, updated, "job.updated", now, context=context, fields={"priority": priority})
        return _receipt(updated)

    async def get(self, job_id: str, *, owner_key: str | None = None, now_ms: int | None = None) -> dict:
        now = self.clock() if now_ms is None else now_ms
        async with self._db.transaction() as tx:
            row = await self._get_row(tx, job_id, owner_key)
            item = await self._view(tx, row, now, detail=True)
            item["postprocess"] = (await job_postprocess_in(tx, [job_id]))[job_id]
            return item

    async def execution_details(self, claim: JobClaim) -> dict:
        async with self._db.transaction() as tx:
            row = await self.assert_fence(tx, claim)
            job = await self._view(tx, row, self.clock(), detail=True)
            job["input"] = json.loads(row["input_json"])
            job["config_snapshot"] = json.loads(row["config_snapshot_json"])
            job["result"] = json.loads(row["result_json"]) if row["result_json"] is not None else None
            steps = await tx.fetchall("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? ORDER BY ordinal", (row["job_id"],))
            for view, stored in zip(job["steps"], steps, strict=True):
                view["checkpoint"] = json.loads(stored[0])
            return job

    async def list(
        self,
        *,
        view: str = "created",
        owner_key: str | None = None,
        kind: str | None = None,
        state: str | Collection[str] | None = None,
        subject_ref: str | None = None,
        origin: str | None = None,
        trace_id: str | None = None,
        q: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
        now_ms: int | None = None,
    ) -> dict:
        if view not in _SORT or type(limit) is not int or not 1 <= limit <= 200:
            raise _media_error("VALIDATION_ERROR", "Invalid job view or limit")
        if q is not None:
            q = await self._history_search(view, q)
        filter_values = {
            "owner_key": owner_key,
            "kind": kind,
            "state": _state_filter(state),
            "subject_ref": subject_ref,
            "origin": origin,
            "trace_id": trace_id,
        }
        filters = {column: value for column, value in filter_values.items() if value is not None}
        now = self.clock() if now_ms is None else now_ms
        order = _SORT[view]
        descending = view in {"created", "history"}
        # A cursor stays bound to the search term, so paging cannot switch to another search halfway.
        query_key = [view, filters] if q is None else [view, filters, q]
        position, boundary = 0, []
        if cursor is not None:
            now, position, boundary = _decode_cursor(cursor, query_key, len(order))
        conditions, parameters = _column_filters(filters, now)
        if trace_id is not None:
            conditions.append(
                "(j.trace_id=? OR j.parent_trace_id=? OR EXISTS (SELECT 1 FROM mw_job_attempts a "
                "WHERE a.job_id=j.job_id AND json_extract(a.trigger_context_json,'$.trace_id')=?))"
            )
            parameters.extend((trace_id, trace_id, trace_id))
        view_conditions, view_parameters = _view_conditions(view, now)
        conditions.extend(view_conditions)
        parameters.extend(view_parameters)
        if q is not None:
            conditions.append("(j.job_id=? OR instr(mw_task_name_folded(j.kind,j.input_json),?)>0)")
            parameters.extend((q, q.casefold()))
        if boundary:
            columns = ",".join("-j.priority" if column == "neg_priority" else f"j.{column}" for column in order)
            marks = ",".join("?" for _ in order)
            conditions.append(f"({columns}) {'<' if descending else '>'} ({marks})")
            parameters.extend(boundary)
        order_by = ",".join(f"{column} DESC" if descending else column for column in order)
        where = " AND ".join(conditions)
        async with self._db.transaction() as tx:
            rows = await tx.fetchall(
                f"SELECT j.*,-j.priority AS neg_priority FROM mw_jobs j WHERE {where} ORDER BY {order_by} LIMIT ?",
                (*parameters, limit + 1),
            )
            page = rows[:limit]
            ids = [row["job_id"] for row in page]
            effects = await job_effects_in(tx, page)
            postprocess = await job_postprocess_in(tx, ids)
            progress = await job_progress_in(tx, ids)
            items = []
            for index, row in enumerate(page, start=position + 1):
                item = await self._view(tx, row, now, detail=False, effects=effects[row["job_id"]])
                item["postprocess"] = postprocess[row["job_id"]]
                item["progress"] = progress[row["job_id"]]
                if view == "queue":
                    item["queue_position"] = index
                items.append(item)
        next_cursor = None
        if len(rows) > limit:
            last = rows[limit - 1]
            next_cursor = urlsafe_b64encode(_dump([query_key, now, position + limit, [last[column] for column in order]]).encode()).decode()
        return {"items": items, "next_cursor": next_cursor, "total": None}

    async def _history_search(self, view: str, q: str) -> str:
        """Search finished jobs by the task name the lists show (case-insensitively) or by exact job ID."""
        term = q.strip()
        if view != "history" or not term:
            raise _media_error("VALIDATION_ERROR", "Job search needs view=history and a non-empty search term")
        await self._db.register_function("mw_task_name_folded", 2, folded_task_name)
        return term

    async def queue_health(self, *, owner_key: str, limit: int = 10) -> dict:
        async with self._db.transaction() as tx:
            counts = await tx.fetchall("SELECT state,count(*) AS total FROM mw_jobs WHERE owner_key=? GROUP BY state", (owner_key,))
            rows = await tx.fetchall(
                """SELECT j.job_id,j.kind,j.subject_ref,j.state,j.created_at_ms,j.finished_at_ms,
                          j.error_code,j.input_json,a.started_at_ms,a.active_elapsed_ms
                   FROM mw_jobs j JOIN mw_job_attempts a ON a.job_id=j.job_id AND a.attempt_no=j.attempt_no
                   WHERE j.owner_key=? AND j.state IN ('succeeded','partial_success','failed','cancelled')
                   ORDER BY j.finished_at_ms DESC,j.job_id DESC LIMIT ?""",
                (owner_key, limit),
            )
        history = [_history_view(row) for row in rows]
        return {"job_counts": {row["state"]: row["total"] for row in counts}, "recent_history": history}

    async def _view(self, tx: SqlTransaction, row: Row, now: int, *, detail: bool, effects: dict[str, int] | None = None) -> dict:
        job_id, state = row["job_id"], row["state"]
        if effects is None:
            effects = (await job_effects_in(tx, [row]))[job_id]
        attempt = await self._attempt(tx, row)
        result = {
            key: row[key]
            for key in (
                "job_id",
                "parent_job_id",
                "kind",
                "state",
                "subject_ref",
                "owner_key",
                "priority",
                "attempt_no",
                "revision",
                "config_revision",
                "created_at_ms",
                "updated_at_ms",
                "available_at_ms",
                "finished_at_ms",
            )
        }
        result.update(job_display(row["kind"], row["input_json"]))
        for key in ("created", "updated", "available", "finished"):
            result[key + "_at"] = timestamp(row[key + "_at_ms"])
        result["started_at"] = timestamp(attempt["started_at_ms"])
        result["started_at_ms"] = attempt["started_at_ms"]
        result["context"] = {"owner_key": row["owner_key"], **asdict(_job_context(row))}
        result["active_duration_ms"] = _active_ms(attempt, min(now, row["lease_until_ms"]) if row["lease_until_ms"] is not None else now)
        result["wall_duration_ms"] = max(0, (row["finished_at_ms"] if row["finished_at_ms"] is not None else now) - row["created_at_ms"])
        result["timeout_seconds"] = attempt["timeout_seconds"]
        cancelled = row["cancel_requested_at_ms"] is not None
        result["cancel_requested_at"] = timestamp(row["cancel_requested_at_ms"])
        can_cancel = state not in TERMINAL_JOB_STATES and (not cancelled or state == "waiting_review")
        if state == "cancelled" and effects["unknown_operations"]:
            can_cancel = await self._other_active_run(tx, row) is None
        result["actions"] = {
            "cancel": can_cancel,
            "retry": state in {"failed", "partial_success"}
            and not _maintenance_input(row).get("admission_error")
            and not await self._retry_blocked_by_cancel(tx, row)
            and not await self._telegram_sent(tx, row),
            "resume": state == "waiting_review" and not cancelled and effects["unknown_operations"] == 0,
            "reprioritize": state in {"queued", "waiting_retry"},
        }
        result["error"] = public_error(state, row["error_code"], row["error_message"])
        outcome = json.loads(row["result_json"]) if row["result_json"] is not None else None
        if isinstance(outcome, dict) and state in TERMINAL_JOB_STATES | {"waiting_review"}:
            apply_file_counts(effects, outcome)
        result["effects"] = effects
        result["result"] = _public_result(outcome)
        if detail:
            result.update(await job_detail_in(tx, job_id, state))
        return result
