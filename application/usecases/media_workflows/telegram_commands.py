"""Manage outbound bot commands and execute their frozen definitions through the media queue."""

import json
from dataclasses import asdict
from uuid import uuid4

from pydantic import ValidationError

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.jobs import JobCommand
from services.media_workflows.cursors import decode_cursor, encode_cursor
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.stores.events import timestamp
from services.media_workflows.telegram_command_models import TelegramCommandDefinition

_SELECT = """SELECT t.task_id,t.revision,t.archived,t.definition_json,
                    CASE WHEN s.enabled=1 AND (SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1)=0
                         THEN s.next_run_at_ms END AS next_run_at_ms
             FROM mw_telegram_command_tasks t JOIN mw_schedules s USING(schedule_id)"""


def _view(row) -> dict:
    values = json.loads(row["definition_json"])
    next_run = row["next_run_at_ms"]
    return {
        **values,
        "task_id": row["task_id"],
        "revision": row["revision"],
        "archived": bool(row["archived"]),
        "next_run_at": timestamp(next_run) if values["enabled"] and next_run is not None and next_run >= 0 else None,
    }


class TelegramCommandTasks:
    def __init__(self, db, requests, schedules, jobs, receipts, telegram):
        self.db = db
        self.requests = requests
        self.schedules = schedules
        self.jobs = jobs
        self.receipts = receipts
        self.telegram = telegram

    async def get(self, task_id, *, tx=None):
        row = await (tx or self.db).fetchone(_SELECT + " WHERE t.task_id=?", (task_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "TG 指令任务不存在")
        return _view(row)

    async def list(self, limit, cursor=None):
        scope = ["telegram-command-tasks"]
        after = decode_cursor(cursor, scope, 1)
        async with self.db.transaction() as tx:
            total = (await tx.fetchone("SELECT count(*) FROM mw_telegram_command_tasks WHERE archived=0"))[0]
            page = " WHERE t.archived=0" + (" AND t.task_id>?" if after else "") + " ORDER BY t.task_id LIMIT ?"
            rows = await tx.fetchall(_SELECT + page, (*(after or ()), limit + 1))
        next_cursor = encode_cursor(scope, [rows[limit - 1]["task_id"]]) if len(rows) > limit else None
        return {"items": [_view(row) for row in rows[:limit]], "total": total, "next_cursor": next_cursor}

    async def _write(self, tx, task_id, definition, *, archived=False):
        # The schedule and its definition become visible together, including on disable or archive.
        schedule_id = await self.schedules.upsert_in(tx, "telegram_command", task_id, definition.cron, definition.timezone, definition.enabled)
        await tx.execute(
            """INSERT INTO mw_telegram_command_tasks(task_id,schedule_id,definition_json,archived) VALUES(?,?,?,?)
               ON CONFLICT(task_id) DO UPDATE SET definition_json=excluded.definition_json,
               archived=excluded.archived,revision=mw_telegram_command_tasks.revision+1""",
            (task_id, schedule_id, definition.model_dump_json(), archived),
        )
        return await self.get(task_id, tx=tx)

    async def create(self, context, key, definition):
        async def command(tx):
            return 201, await self._write(tx, uuid4().hex, definition)

        return await self.requests.execute(context.actor_key, "telegram-command.create", key, definition.model_dump(), command)

    async def _active(self, tx, task_id, expected_revision):
        task = await self.get(task_id, tx=tx)
        if task["revision"] != expected_revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "TG 指令任务已修改", details={"current_revision": task["revision"]})
        if task["archived"]:
            raise MediaWorkflowError("INVALID_STATE", "TG 指令任务已归档")
        return task

    async def update(self, context, key, task_id, revision, patch, *, archive=False):
        async def command(tx):
            task = await self._active(tx, task_id, revision)
            current = {k: task[k] for k in TelegramCommandDefinition.model_fields}
            try:
                definition = TelegramCommandDefinition.model_validate({**current, **patch})
            except ValidationError:
                raise MediaWorkflowError("VALIDATION_ERROR", "请检查指令、机器人、定时及重试设置") from None
            return 200, await self._write(tx, task_id, definition, archived=archive)

        body = {"task_id": task_id, "expected_revision": revision, "patch": patch, "archive": archive}
        return await self.requests.execute(context.actor_key, "telegram-command.update", key, body, command)

    async def _enqueue(self, tx, task, context, config_revision, dedupe):
        payload = {k: task[k] for k in ("task_id", "revision", "name", "bot_username", "command", "timeout", "retry_count", "retry_delay", "notify_enabled")}
        payload["account_generation"] = await self.telegram.generation_in(tx)
        return await self.jobs.create_in(tx, JobCommand("telegram.command", task["task_id"], dedupe, payload, config_revision, LIBRARY_OWNER, context))

    async def run(self, context, key, task_id, revision):
        async def command(tx):
            task = await self._active(tx, task_id, revision)
            config_revision = (await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1"))[0]
            return 202, asdict(await self._enqueue(tx, task, context, config_revision, uuid4().hex))

        return await self.requests.execute(context.actor_key, "telegram-command.run", key, {"task_id": task_id, "expected_revision": revision}, command)

    async def schedule_in(self, tx, occurrence):
        task = await self.get(occurrence.subject_id, tx=tx)
        if not task["enabled"] or task["archived"]:
            return None
        key = f"scheduled:{occurrence.schedule_id}:{occurrence.due_at_ms}"
        return (await self._enqueue(tx, task, occurrence.context, occurrence.config_revision, key)).job_id

    async def history(self, task_id, limit, cursor=None):
        scope = ["telegram-command-history", task_id]
        before = decode_cursor(cursor, scope, 2)
        async with self.db.transaction() as tx:
            await self.get(task_id, tx=tx)
            where = " FROM mw_jobs WHERE kind='telegram.command' AND owner_key=? AND subject_ref=?"
            params = (LIBRARY_OWNER, task_id)
            total = (await tx.fetchone("SELECT COUNT(*)" + where, params))[0]
            rows = await tx.fetchall(
                """SELECT job_id,state,error_code,input_json,result_json,created_at_ms,finished_at_ms,
                          (SELECT MIN(started_at_ms) FROM mw_job_attempts a WHERE a.job_id=mw_jobs.job_id) AS started_at_ms,
                          (SELECT receipt_json FROM mw_operation_receipts r WHERE r.job_id=mw_jobs.job_id
                            AND r.step_key='send:' || mw_jobs.attempt_no) AS operation_receipt_json"""
                + where
                + (" AND (created_at_ms,job_id)<(?,?)" if before else "")
                + " ORDER BY created_at_ms DESC,job_id DESC LIMIT ?",
                (*params, *(before or ()), limit + 1),
            )
        last = rows[limit - 1] if len(rows) > limit else None
        rows = rows[:limit]
        items = []
        for row in rows:
            result = json.loads(row["result_json"] or "{}")
            receipt = json.loads(row["operation_receipt_json"] or "{}")
            first, finished = row["started_at_ms"], row["finished_at_ms"]
            items.append(
                {
                    "job_id": row["job_id"],
                    "state": row["state"],
                    "command": json.loads(row["input_json"])["command"],
                    "response_received": result.get("response_received"),
                    "error_code": row["error_code"],
                    "resolution": receipt.get("manual_resolution"),
                    "sent_message_id": receipt.get("sent_message_id"),
                    "started_at": timestamp(first),
                    "finished_at": timestamp(finished),
                    "duration_ms": finished - first if first is not None and finished is not None else None,
                }
            )
        next_cursor = encode_cursor(scope, [last["created_at_ms"], last["job_id"]]) if last else None
        return {"items": items, "total": total, "next_cursor": next_cursor}

    async def resolve(self, context, key, task_id, job_id, body):
        async def command(tx):
            await self.get(task_id, tx=tx)
            job = await tx.fetchone(
                "SELECT * FROM mw_jobs WHERE job_id=? AND kind='telegram.command' AND subject_ref=? AND owner_key=?",
                (job_id, task_id, LIBRARY_OWNER),
            )
            if job is None:
                raise MediaWorkflowError("NOT_FOUND", "TG 指令执行记录不存在")
            if job["revision"] != body.expected_revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "任务状态已变化")
            if job["state"] != "waiting_review" or job["lease_owner"] is not None:
                raise MediaWorkflowError("INVALID_STATE", "任务当前无需人工核验")
            operation_key = f"telegram:{job_id}:{job['attempt_no']}"
            operation = await tx.fetchone("SELECT state,step_key FROM mw_operation_receipts WHERE operation_key=?", (operation_key,))
            if operation is None or operation["state"] not in {"dispatched", "unknown"}:
                raise MediaWorkflowError("INVALID_STATE", "任务没有待核验的发送回执")
            sent = body.resolution != "not_sent"
            receipt = {
                "outcome": "success" if body.resolution == "reply_received" else "timeout",
                "sent_message_id": body.sent_message_id,
                "response_received": body.response_received,
                "manual_resolution": body.resolution,
                "resolved_by": context.actor_key,
                "reason": body.reason,
            }
            if not sent:
                receipt["error_code"] = "TELEGRAM_COMMAND_NOT_SENT"
            now = self.jobs.clock()
            state = "confirmed" if sent else "rejected"
            await tx.execute(
                "UPDATE mw_operation_receipts SET state=?,receipt_json=?,updated_at_ms=? WHERE operation_key=?",
                (state, json.dumps(receipt, ensure_ascii=False), now, operation_key),
            )
            await self.jobs.events.append_in(
                tx,
                "operation.updated",
                context=context,
                owner_key=LIBRARY_OWNER,
                job_id=job_id,
                attempt_no=job["attempt_no"],
                step_key=operation["step_key"],
                operation_key=operation_key,
                payload={"state": state, "outcome": body.resolution, "message": body.reason},
                now_ms=now,
            )
            succeeded = body.resolution == "reply_received"
            code = None if succeeded else "TELEGRAM_COMMAND_REPLY_TIMEOUT" if sent else "TELEGRAM_COMMAND_NOT_SENT"
            result = await self.jobs.finish_review_in(
                tx,
                job_id,
                body.expected_revision,
                "succeeded" if succeeded else "failed",
                receipt,
                context=context,
                owner_key=LIBRARY_OWNER,
                code=code,
            )
            return 202, asdict(result)

        return await self.requests.execute(
            context.actor_key, "telegram-command.resolve", key, {"task_id": task_id, "job_id": job_id, **body.model_dump()}, command
        )

    async def execute(self, execution: JobExecution) -> JobOutcome:
        claim = execution.claim
        payload = execution.job["input"]
        step = f"send:{claim.attempt_no}"
        key = f"telegram:{claim.job_id}:{claim.attempt_no}"
        intent = {"task_id": payload["task_id"], "revision": payload["revision"], "account_generation": payload["account_generation"]}
        async with self.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, claim, step, {"state": "running"})
            state = await self.receipts.prepare_in(tx, key, claim.job_id, step, "telegram.command", intent, key)
        if state in {"dispatched", "unknown"}:
            return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        if state == "confirmed":
            result = (await self.receipts.get(key))["receipt"]
        elif state == "rejected":
            rejection = (await self.receipts.get(key))["receipt"]
            return self._failure(execution, rejection["error_code"], rejection.get("retryable", False), rejection.get("retry_at_ms"))
        else:
            try:
                result = await self.telegram.execute_bot_command(
                    payload["account_generation"],
                    payload["bot_username"],
                    payload["command"],
                    payload["timeout"],
                    lambda: self.receipts.mark_dispatched(claim, key),
                )
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
                dispatched = (await self.receipts.get(key))["state"] == "dispatched"
                if dispatched:
                    await self.receipts.mark_unknown(claim, key, exc.code)
                    return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
                retry_at = max(self.jobs.clock() + payload["retry_delay"] * 1000, (exc.details or {}).get("retry_at_ms") or 0)
                await self.receipts.reject(claim, key, exc.code, details={"retryable": exc.retryable, "retry_at_ms": retry_at})
                return self._failure(execution, exc.code, exc.retryable, retry_at)
            if result["outcome"] == "timeout":
                # Recovery consumes the original deadline after a persisted reply timeout.
                result = {**result, "retry_at_ms": self.jobs.clock() + payload["retry_delay"] * 1000}
            await self.receipts.confirm(claim, key, result)
        if result["outcome"] == "timeout":
            return self._failure(execution, "TELEGRAM_COMMAND_REPLY_TIMEOUT", True, result.get("retry_at_ms"), result=result)
        return JobOutcome("succeeded", result=result)

    def _failure(self, execution, code, retryable, retry_at=None, *, result=None):
        task = execution.job["input"]
        if retryable and execution.claim.attempt_no <= task["retry_count"]:
            due = retry_at if retry_at is not None else self.jobs.clock() + task["retry_delay"] * 1000
            return JobOutcome("waiting_retry", result=result, available_at_ms=due, code=code, new_attempt=True)
        return JobOutcome("failed", result=result, code=code)
