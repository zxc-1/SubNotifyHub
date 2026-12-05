"""Durable maintenance definitions and separately verified remote operations."""

import json
from dataclasses import asdict
from hashlib import sha256
from uuid import uuid4

from pydantic import ValidationError

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.maintenance_models import MaintenanceDefinition
from services.media_workflows.stores.events import clean_event_text

_SELECT = """SELECT t.*,s.enabled,CASE WHEN s.enabled=1 AND s.next_run_at_ms>=0
    AND (SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1)=0 THEN s.next_run_at_ms END AS next_run_at_ms
    FROM mw_maintenance_tasks t JOIN mw_schedules s USING(schedule_id)"""


def _view(row):
    return {
        **json.loads(row["definition_json"]),
        "task_id": row["task_id"],
        "revision": row["revision"],
        "archived": bool(row["archived"]),
        "next_run_at_ms": row["next_run_at_ms"],
    }


def _target_id(target):
    return target.get("binding_id") or target.get("server_id")


def _deadline(execution):
    return execution.job["started_at_ms"] + execution.job["timeout_seconds"] * 1000


def _operation_id(operation):
    return sha256(json.dumps([operation["operation"], _target_id(operation), operation.get("library_id")]).encode()).hexdigest()[:32]


def _targets_step(operations: list, attempt_no: int) -> dict:
    """maintenance_targets 准备完就收口：都准备好记完成；有目标没准备好记失败，重试只重新准备这些目标。

    记完成以后 checkpoint_in 不再改写这一步，所以只在没有准备失败时记完成；
    这时重试也不需要重新准备任何目标。
    """
    errors = [operation["prepare_error"] for operation in operations if operation.get("prepare_error")]
    step = {"operations": operations, "attempt_no": attempt_no, "state": "failed" if errors else "confirmed"}
    step.update(processed=len(operations) - len(errors), total=len(operations))
    if errors:
        step["error_code"] = errors[0]
    return step


_OPERATION_NAMES = {"poster": "刷新海报", "recycle": "清空回收站"}


def _operation_label(operation: dict) -> str:
    """任务中心给一个维护操作步骤显示的名字，例如「清空回收站：<账号>」。"""
    return f"{_OPERATION_NAMES.get(operation['operation'], '维护操作')}：{operation['name']}"


def _failure_summary(completed: list, failed: list) -> str:
    """任务中心「需要处理」卡片上的原因：失败几项、是哪几项。"""
    names = "、".join(str(item["name"]) for item in failed[:3]) + ("等" if len(failed) > 3 else "")
    if completed:
        return f"完成 {len(completed)} 项，失败 {len(failed)} 项：{names}"
    return f"失败 {len(failed)} 项：{names}"


class MaintenanceTasks:
    def __init__(self, db, jobs, requests, schedules, receipts, secrets, adapter):
        self.db, self.jobs, self.requests, self.schedules = db, jobs, requests, schedules
        self.receipts, self.secrets, self.adapter = receipts, secrets, adapter

    async def _row(self, task_id, tx=None):
        row = await (tx or self.db).fetchone(_SELECT + " WHERE t.task_id=?", (task_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "维护任务不存在")
        return row

    async def get(self, task_id):
        return _view(await self._row(task_id))

    async def list(self, kind=None):
        rows = await self.db.fetchall(_SELECT + " WHERE t.archived=0 AND (? IS NULL OR t.kind=?) ORDER BY t.task_id", (kind, kind))
        return {"items": [_view(row) for row in rows], "total": len(rows)}

    async def _targets(self, tx, definition):
        if definition.kind == "library_poster_refresh":
            rows = await tx.fetchall("SELECT server_id,name,revision FROM mw_emby_servers WHERE enabled=1 AND retired=0 ORDER BY server_id")
            selected = definition.emby_server_ids
            identity_key = "server_id"
        else:
            rows = await tx.fetchall(
                """SELECT b.binding_id,b.provider_id,b.principal_digest,b.credential_ref,b.credential_revision,coalesce(a.name,b.binding_id) AS name
                FROM mw_bindings b LEFT JOIN mw_cloud_accounts a USING(binding_id)
                WHERE b.provider_id=? AND b.state='verified' AND (a.binding_id IS NULL OR a.enabled=1) ORDER BY b.binding_id""",
                (definition.provider,),
            )
            selected = definition.binding_ids
            identity_key = "binding_id"
        if selected and set(selected) - {row[identity_key] for row in rows}:
            raise MediaWorkflowError("VALIDATION_ERROR", "维护任务包含未启用或不匹配的账号/服务器")
        targets = [dict(row) for row in rows if not selected or row[identity_key] in selected]
        if definition.kind == "cloud_recycle_bin_clear":
            for target in targets:
                secret = await tx.fetchone("SELECT secret_ref FROM mw_maintenance_recycle_secrets WHERE binding_id=?", (target["binding_id"],))
                target["password_ref"] = secret["secret_ref"] if secret else None
        return targets

    async def _save(self, tx, task_id, definition, archived=False):
        if not archived:
            await self._targets(tx, definition)
        schedule_id = await self.schedules.upsert_in(tx, "maintenance_task", task_id, definition.cron, definition.timezone, definition.enabled and not archived)
        await tx.execute(
            """INSERT INTO mw_maintenance_tasks(task_id,schedule_id,kind,definition_json,archived) VALUES(?,?,?,?,?)
            ON CONFLICT(task_id) DO UPDATE SET definition_json=excluded.definition_json,revision=mw_maintenance_tasks.revision+1,archived=excluded.archived""",
            (task_id, schedule_id, definition.kind, definition.model_dump_json(), archived),
        )
        return _view(await self._row(task_id, tx))

    async def create(self, context, key, definition):
        async def command(tx):
            return 201, await self._save(tx, "maintenance_" + uuid4().hex, definition)

        return await self.requests.execute(context.actor_key, "maintenance.create", key, definition.model_dump(), command)

    async def update(self, context, key, task_id, revision, patch, *, archive=False):
        async def command(tx):
            row = await self._row(task_id, tx)
            if row["revision"] != revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "维护任务已更新")
            if row["archived"]:
                raise MediaWorkflowError("INVALID_STATE", "维护任务已归档")
            if "kind" in patch and patch["kind"] != row["kind"]:
                raise MediaWorkflowError("VALIDATION_ERROR", "维护任务类型不能修改")
            try:
                definition = MaintenanceDefinition.model_validate({**json.loads(row["definition_json"]), **patch})
            except ValidationError:
                raise MediaWorkflowError("VALIDATION_ERROR", "维护任务设置无效") from None
            return 200, await self._save(tx, task_id, definition, archive)

        return await self.requests.execute(
            context.actor_key, "maintenance.update", key, {"task_id": task_id, "expected_revision": revision, "patch": patch, "archive": archive}, command
        )

    async def _enqueue(self, tx, task_id, definition, context, config_revision, dedupe):
        targets = await self._targets(tx, definition)
        if not targets:
            raise MediaWorkflowError("VALIDATION_ERROR", "没有可执行维护的账号或服务器")
        await self.jobs.assert_maintenance_targets_available(tx, task_id, definition.kind, targets)
        return await self._create_job(tx, task_id, definition, context, config_revision, dedupe, targets)

    async def _create_job(self, tx, task_id, definition, context, config_revision, dedupe, targets, *, admission_error=None):
        payload = {"definition": definition.model_dump(), "targets": targets, "mode": definition.kind}
        if admission_error is not None:
            payload["admission_error"] = admission_error
        if definition.timeout_seconds is not None:
            payload["task_timeout_seconds"] = definition.timeout_seconds
        return await self.jobs.create_in(tx, JobCommand("maintenance.run", task_id, dedupe, payload, config_revision, LIBRARY_OWNER, context))

    async def run(self, context, key, task_id, revision):
        async def command(tx):
            row = await self._row(task_id, tx)
            if row["revision"] != revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "维护任务已更新")
            if row["archived"]:
                raise MediaWorkflowError("INVALID_STATE", "维护任务已归档")
            config_revision = (await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1"))[0]
            definition = MaintenanceDefinition.model_validate_json(row["definition_json"])
            return 202, asdict(await self._enqueue(tx, task_id, definition, context, config_revision, uuid4().hex))

        return await self.requests.execute(context.actor_key, "maintenance.run", key, {"task_id": task_id, "expected_revision": revision}, command)

    async def schedule_in(self, tx, occurrence):
        row = await self._row(occurrence.subject_id, tx)
        if row["archived"] or not row["enabled"]:
            return None
        definition = MaintenanceDefinition.model_validate_json(row["definition_json"])
        key = f"scheduled:{occurrence.schedule_id}:{occurrence.due_at_ms}"
        try:
            receipt = await self._enqueue(tx, row["task_id"], definition, occurrence.context, occurrence.config_revision, key)
        except MediaWorkflowError as exc:
            if exc.code not in {"VALIDATION_ERROR", "JOB_ALREADY_ACTIVE"}:
                raise
            receipt = await self._create_job(tx, row["task_id"], definition, occurrence.context, occurrence.config_revision, key, [], admission_error=exc.code)
        return receipt.job_id

    async def history(self, task_id, limit=50, cursor=None):
        await self._row(task_id)
        return await self.jobs.list(owner_key=LIBRARY_OWNER, kind="maintenance.run", subject_ref=task_id, view="history", limit=limit, cursor=cursor)

    async def password(self, binding_id):
        row = await self.db.fetchone("SELECT secret_ref,revision FROM mw_maintenance_recycle_secrets WHERE binding_id=?", (binding_id,))
        return {"binding_id": binding_id, "configured": bool(row and row["secret_ref"]), "revision": row["revision"] if row else 0}

    async def save_password(self, context, key, binding_id, revision, password):
        async def command(tx):
            binding = await tx.fetchone("SELECT provider_id,state FROM mw_bindings WHERE binding_id=?", (binding_id,))
            if not binding or binding["provider_id"] != "pan115" or binding["state"] != "verified":
                raise MediaWorkflowError("VALIDATION_ERROR", "回收站密码需要已验证的115账号")
            row = await tx.fetchone("SELECT * FROM mw_maintenance_recycle_secrets WHERE binding_id=?", (binding_id,))
            if (row["revision"] if row else 0) != revision:
                raise MediaWorkflowError("REVISION_CONFLICT", "回收站密码设置已变化")
            secret_ref = (
                await self.secrets.put({"password": password}, purpose="recycle_password", owner_ref=binding_id, created_at_ms=self.jobs.clock(), tx=tx)
                if password is not None
                else None
            )
            await tx.execute(
                """INSERT INTO mw_maintenance_recycle_secrets(binding_id,secret_ref) VALUES(?,?)
                ON CONFLICT(binding_id) DO UPDATE SET secret_ref=excluded.secret_ref,revision=mw_maintenance_recycle_secrets.revision+1""",
                (binding_id, secret_ref),
            )
            return 200, {"binding_id": binding_id, "configured": password is not None, "revision": revision + 1}

        return await self.requests.execute(
            context.actor_key, "maintenance.recycle_password", key, {"binding_id": binding_id, "expected_revision": revision, "password": password}, command
        )

    async def clear_account(self, context, key, binding_id):
        async def command(tx):
            row = await tx.fetchone("SELECT provider_id FROM mw_bindings WHERE binding_id=?", (binding_id,))
            if not row or row["provider_id"] not in {"pan115", "cloud189"}:
                raise MediaWorkflowError("VALIDATION_ERROR", "该账号不支持回收站清理")
            definition = MaintenanceDefinition(kind="cloud_recycle_bin_clear", name="清空回收站", provider=row["provider_id"], binding_ids=[binding_id])
            revision = (await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1"))[0]
            return 202, asdict(await self._enqueue(tx, "recycle:" + binding_id, definition, context, revision, uuid4().hex))

        return await self.requests.execute(context.actor_key, "maintenance.clear_account", key, {"binding_id": binding_id}, command)

    async def execute(self, execution):
        args = execution.job["input"]
        if code := args.get("admission_error"):
            return JobOutcome("failed", code=code)
        definition = MaintenanceDefinition.model_validate(args["definition"])
        checkpoint = await self._targets_checkpoint(execution, definition, args)
        completed, failed = [], []
        for operation in checkpoint["operations"]:
            if (outcome := await self._run_operation(execution, definition, operation, completed, failed)) is not None:
                return outcome
        return JobOutcome(
            "partial_success" if failed and completed else "failed" if failed else "succeeded",
            {"completed": completed, "failed": failed, "counts": {"completed": len(completed), "failed": len(failed)}},
            code=failed[0]["code"] if failed else None,
            message=_failure_summary(completed, failed) if failed else None,
        )

    async def _targets_checkpoint(self, execution, definition, args) -> dict:
        """Prepare every target once per attempt; a retry prepares again only the targets that failed to prepare."""
        checkpoint = next((step["checkpoint"] for step in execution.job["steps"] if step["key"] == "maintenance_targets"), None)
        if checkpoint is None:
            operations = await self.adapter.prepare(definition.kind, args["targets"], job_id=execution.claim.job_id)
            checkpoint = _targets_step(operations, execution.claim.attempt_no)
            await self.jobs.checkpoint(execution.claim, "maintenance_targets", checkpoint)
        elif checkpoint.get("attempt_no", 1) != execution.claim.attempt_no:
            failed_targets = {_target_id(operation) for operation in checkpoint["operations"] if operation.get("prepare_error")}
            retained = [operation for operation in checkpoint["operations"] if not operation.get("prepare_error")]
            existing = {_operation_id(operation) for operation in retained}
            targets = [target for target in args["targets"] if _target_id(target) in failed_targets]
            retried = await self.adapter.prepare(definition.kind, targets, job_id=execution.claim.job_id) if targets else []
            operations = retained + [operation for operation in retried if _operation_id(operation) not in existing]
            checkpoint = _targets_step(operations, execution.claim.attempt_no)
            await self.jobs.checkpoint(execution.claim, "maintenance_targets", checkpoint)
        return checkpoint

    async def _run_operation(self, execution, definition, operation, completed: list, failed: list):
        """Record one operation in completed or failed; an outcome means the job has to wait first."""
        if operation.get("prepare_error"):
            failed.append({"name": operation["name"], "code": operation["prepare_error"]})
            return None
        key = f"maintenance:{execution.claim.job_id}:{_operation_id(operation)}"
        receipt = await self.receipts.get(key)
        if receipt and receipt["state"] == "confirmed":
            completed.append(operation["name"])
            return None
        if receipt and receipt["state"] == "rejected":
            failed.append({"name": operation["name"], "code": receipt["receipt"]["error_code"]})
            return None
        if receipt and receipt["state"] in {"dispatched", "unknown"}:
            return await self._verified(execution, key, operation, completed)
        return await self._dispatch_operation(execution, definition, key, operation, completed, failed)

    async def _dispatch_operation(self, execution, definition, key, operation, completed: list, failed: list):
        password = None
        if operation.get("password_ref"):
            secret = await self.secrets.get(operation["password_ref"], purpose="recycle_password", owner_ref=operation["binding_id"], now_ms=self.jobs.clock())
            password = secret["password"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            digest = sha256(json.dumps(operation, sort_keys=True).encode()).hexdigest()
            await self.jobs.checkpoint_in(tx, execution.claim, key, {"phase": "prepared", "label": _operation_label(operation)})
            await self.receipts.prepare_in(tx, key, execution.claim.job_id, key, definition.kind, operation, digest)
        await self.receipts.mark_dispatched(execution.claim, key)
        try:
            token = await self.adapter.dispatch(operation, password=password)
        except MediaWorkflowError as exc:
            if exc.code in {"ACCOUNT_IDENTITY_CHANGED", "CREDENTIAL_UNAVAILABLE", "PLAN_STALE", "VALIDATION_ERROR", "ACTION_NOT_SUPPORTED"}:
                await self.receipts.reject(execution.claim, key, exc.code)
                failed.append({"name": operation["name"], "code": exc.code})
                return None
            await self.receipts.mark_unknown(execution.claim, key, "OPERATION_OUTCOME_UNKNOWN")
            return await self._verified(execution, key, operation, completed)
        await self.jobs.checkpoint(execution.claim, key, {"token": token, "review_at_ms": _deadline(execution), "label": _operation_label(operation)})
        return await self._verified(execution, key, operation, completed, token=token)

    async def _verified(self, execution, key, operation, completed: list, token=None):
        outcome = await self._verify(execution, key, operation, token=token)
        if outcome is None:
            completed.append(operation["name"])
        return outcome

    async def _verify(self, execution, key, operation, token=None):
        saved = await self.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?", (execution.claim.job_id, key))
        checkpoint = json.loads(saved[0]) if saved else {}
        token = checkpoint.get("token") if token is None else token
        try:
            state = await self.adapter.verify(operation, token)
        except MediaWorkflowError:
            state = "unknown"
        if state == "confirmed":
            await self.receipts.confirm(execution.claim, key, {"verified": True})
            return None
        if state == "pending" and self.jobs.clock() < checkpoint.get("review_at_ms", 0):
            current = await self.db.fetchone("SELECT cancel_requested_at_ms,error_code FROM mw_jobs WHERE job_id=?", (execution.claim.job_id,))
            stopping = current["cancel_requested_at_ms"] is not None or current["error_code"] == "TASK_TIMEOUT"
            return JobOutcome("reconciling" if stopping else "waiting_external", available_at_ms=self.jobs.clock() + 1000)
        code = "TASK_TIMEOUT" if self.jobs.clock() >= _deadline(execution) else "OPERATION_OUTCOME_UNKNOWN"
        await self.receipts.mark_unknown(execution.claim, key, code)
        return JobOutcome("waiting_review", code=code)

    async def control(self, execution):
        rows = await self.db.fetchall(
            "SELECT operation_key,intent_json FROM mw_operation_receipts WHERE job_id=? AND state IN ('dispatched','unknown')", (execution.claim.job_id,)
        )
        for row in rows:
            outcome = await self._verify(execution, row["operation_key"], json.loads(row["intent_json"]))
            if outcome is not None:
                return outcome
        row = await self.db.fetchone("SELECT cancel_requested_at_ms,error_code FROM mw_jobs WHERE job_id=?", (execution.claim.job_id,))
        if row["cancel_requested_at_ms"] is not None:
            return JobOutcome("cancelled")
        if row["error_code"] == "TASK_TIMEOUT" or self.jobs.clock() >= _deadline(execution):
            return JobOutcome("failed", code="TASK_TIMEOUT")
        return JobOutcome("queued")

    async def review(self, context, key, job_id, revision, operation_key, resolution):
        async def command(tx):
            job = await tx.fetchone("SELECT * FROM mw_jobs WHERE job_id=? AND kind='maintenance.run' AND owner_key=?", (job_id, LIBRARY_OWNER))
            if job is None:
                raise MediaWorkflowError("NOT_FOUND", "维护运行不存在")
            if job["revision"] != revision or job["state"] != "waiting_review":
                raise MediaWorkflowError("REVISION_CONFLICT", "维护运行已变化")
            receipt = await tx.fetchone(
                "SELECT * FROM mw_operation_receipts WHERE operation_key=? AND job_id=? AND state IN ('dispatched','unknown')", (operation_key, job_id)
            )
            if receipt is None:
                raise MediaWorkflowError("INVALID_STATE", "该操作无需核验")
            state = "confirmed" if resolution == "completed" else "rejected"
            value = {"verified": True, "verified_by": context.actor_key} if state == "confirmed" else {"error_code": "MANUALLY_NOT_APPLIED"}
            await tx.execute(
                "UPDATE mw_operation_receipts SET state=?,receipt_json=?,updated_at_ms=? WHERE operation_key=?",
                (state, json.dumps(value), self.jobs.clock(), operation_key),
            )
            await self.jobs.events.append_in(
                tx,
                "operation.updated",
                context=context,
                owner_key=LIBRARY_OWNER,
                job_id=job_id,
                operation_key=operation_key,
                payload={"state": state, "resolution": clean_event_text(resolution)},
            )
            return 200, {"job_id": job_id, "operation_key": operation_key, "state": state}

        return await self.requests.execute(
            context.actor_key,
            "maintenance.review",
            key,
            {"job_id": job_id, "expected_revision": revision, "operation_key": operation_key, "resolution": resolution},
            command,
        )
