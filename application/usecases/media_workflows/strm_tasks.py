"""Persist task-level STRM controls and orchestrate the complete mapping set."""

import json
from dataclasses import asdict, replace
from uuid import uuid4

from pydantic import ValidationError

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.strm import _config_revision, _freeze
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.config import MediaConfig
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.stores.job_errors import recorded_error_code
from services.media_workflows.stores.strm import StrmProfile
from services.media_workflows.strm.task_models import StrmTaskDefinition


def _resolve_definition(current: dict, definition: dict) -> StrmTaskDefinition:
    """The saved definition with the submitted fields on top; schedule and postprocess merge field by field."""
    try:
        values = {**{k: v for k, v in current.items() if k in StrmTaskDefinition.model_fields}, **definition}
        for field in ("schedule", "postprocess"):
            if field in definition and field in current:
                values[field] = {**current[field], **definition[field]}
        return StrmTaskDefinition.model_validate(values)
    except ValidationError:
        raise MediaWorkflowError("VALIDATION_ERROR", "请检查 STRM 任务及路径映射配置") from None


class StrmTasks:
    def __init__(self, commands, handlers):
        self.commands = commands
        self.db, self.jobs, self.requests = commands.db, commands.jobs, commands.requests
        self.store, self.schedules, self.handlers = commands.store, commands.schedules, handlers

    async def get(self, task_id, *, tx=None):
        executor = tx or self.db
        row = await executor.fetchone("SELECT * FROM mw_strm_tasks WHERE task_id=?", (task_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "STRM 任务不存在")
        schedule = await executor.fetchone("SELECT * FROM mw_schedules WHERE subject_type='strm_task' AND subject_id=?", (task_id,))
        last = await executor.fetchone(
            "SELECT job_id,state FROM mw_jobs WHERE kind='strm.task' AND subject_ref=? ORDER BY created_at_ms DESC,job_id DESC LIMIT 1", (task_id,)
        )
        paused = (await executor.fetchone("SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1"))[0]
        return {
            **json.loads(row["definition_json"]),
            "task_id": task_id,
            "revision": row["revision"],
            "archived": bool(row["archived"]),
            "next_run_at_ms": schedule["next_run_at_ms"] if schedule and schedule["enabled"] and schedule["next_run_at_ms"] >= 0 and not paused else None,
            "last_job_id": last["job_id"] if last else None,
            "last_state": last["state"] if last else None,
        }

    async def list(self):
        rows = await self.db.fetchall("SELECT task_id FROM mw_strm_tasks WHERE archived=0 ORDER BY task_id")
        return {"items": [await self.get(row[0]) for row in rows], "total": len(rows), "next_cursor": None}

    async def _active(self, tx, task_id):
        return await self.jobs._active_run(tx, "strm.task", task_id)

    async def _save(self, tx, task_id, definition, *, archived=False):
        old = await tx.fetchone("SELECT 1 FROM mw_strm_tasks WHERE task_id=?", (task_id,))
        if old and await self._active(tx, task_id):
            raise MediaWorkflowError("JOB_ALREADY_ACTIVE", "请先停止运行中的 STRM 任务")
        await self.store._binding(tx, definition.binding_id)
        await tx.execute(
            """INSERT INTO mw_strm_tasks(task_id,definition_json,archived) VALUES(?,?,?)
            ON CONFLICT(task_id) DO UPDATE SET definition_json=excluded.definition_json,archived=excluded.archived,revision=mw_strm_tasks.revision+1""",
            (task_id, definition.model_dump_json(), archived),
        )
        rows = await tx.fetchall("SELECT * FROM mw_strm_task_mappings WHERE task_id=?", (task_id,))
        existing = {row["mapping_id"]: row["profile_id"] for row in rows}
        config = MediaConfig.model_validate(
            json.loads((await tx.fetchone("SELECT payload_json FROM mw_config_versions WHERE revision=?", (await _config_revision(tx),)))[0])
        )
        for mapping in definition.path_mappings:
            saved = await self.store.get(existing[mapping.mapping_id], tx=tx) if mapping.mapping_id in existing else None
            defaults = {key: saved[key] for key in StrmProfile.model_fields} if saved else config.strm.model_dump(include=set(StrmProfile.model_fields))
            profile = StrmProfile.model_validate(
                {
                    **defaults,
                    "name": definition.name,
                    "binding_id": definition.binding_id,
                    "base_url": definition.base_url or defaults.get("base_url") or config.strm.base_url,
                    "cloud_root_id": mapping.cloud_root_id,
                    "output_root": mapping.output_root,
                    "enabled": mapping.enabled and not archived,
                    "mapping_set_id": task_id,
                    "task_timeout_seconds": definition.task_timeout_seconds,
                }
            )
            if mapping.mapping_id in existing:
                profile_id = existing.pop(mapping.mapping_id)
                saved = await self.store.get(profile_id, tx=tx)
                await self.store.update(profile_id, profile, saved["revision"], tx=tx)
                if archived:
                    await self.store.archive(profile_id, tx=tx)
            else:
                saved = await self.store.create(profile, tx=tx)
                await tx.execute("INSERT INTO mw_strm_task_mappings VALUES(?,?,?)", (task_id, mapping.mapping_id, saved["profile_id"]))
        for mapping_id, profile_id in existing.items():
            await self.store.archive(profile_id, tx=tx)
            await tx.execute("DELETE FROM mw_strm_task_mappings WHERE task_id=? AND mapping_id=?", (task_id, mapping_id))
        schedule = definition.schedule
        await self.schedules.upsert_in(tx, "strm_task", task_id, schedule.cron, schedule.timezone, definition.enabled and schedule.enabled and not archived)
        return await self.get(task_id, tx=tx)

    async def save(self, context, key, definition, *, task_id=None, revision=None, archived=False):
        task_id = task_id or "strm_task_" + uuid4().hex
        body = {"definition": definition, "revision": revision, "archived": archived}
        if revision is not None:
            body["task_id"] = task_id
        operation = "strm-task.create" if revision is None else "strm-task.update"
        previous = await self.requests.replay(context.actor_key, operation, key, body)
        if previous:
            return previous
        current = await self.get(task_id) if revision is not None else {}
        resolved = _resolve_definition(current, definition)
        await self._validate_changed_roots(resolved, current, archived=archived)

        async def command(tx):
            if revision is not None:
                latest = await self.get(task_id, tx=tx)
                self.store.check_revision(latest, revision)
                if latest["archived"]:
                    raise MediaWorkflowError("INVALID_STATE", "STRM 任务已归档")
                if latest["binding_id"] != resolved.binding_id:
                    raise MediaWorkflowError("VALIDATION_ERROR", "请为另一个账号创建新的 STRM 任务")
            try:
                saved = await self._save(tx, task_id, resolved, archived=archived)
            except ValidationError:
                raise MediaWorkflowError("VALIDATION_ERROR", "请检查 STRM 默认配置与播放地址") from None
            return (201 if revision is None else 200), saved

        return await self.requests.execute(context.actor_key, operation, key, body, command)

    async def _validate_changed_roots(self, resolved, current: dict, *, archived: bool) -> None:
        previous_mappings = {row["mapping_id"]: row for row in current.get("path_mappings", [])}
        for mapping in resolved.path_mappings:
            before = previous_mappings.get(mapping.mapping_id)
            if archived or (before and before["cloud_root_id"] == mapping.cloud_root_id and before["output_root"] == mapping.output_root):
                continue
            # Root checks precede the short atomic definition transaction.
            profile = StrmProfile(
                name=resolved.name,
                binding_id=resolved.binding_id,
                cloud_root_id=mapping.cloud_root_id,
                output_root=mapping.output_root,
                base_url=resolved.base_url or "http://localhost",
            )
            await self.commands._validate_root(profile)

    async def _enqueue(self, tx, task, context, config_revision, key):
        if task["archived"]:
            raise MediaWorkflowError("INVALID_STATE", "STRM 任务已归档")
        active = await self._active(tx, task["task_id"])
        if active:
            return {"job_id": active["job_id"], "state": active["state"], "attempt_no": active["attempt_no"], "revision": active["revision"], "created": False}
        profiles = []
        rows = await tx.fetchall("SELECT mapping_id,profile_id FROM mw_strm_task_mappings WHERE task_id=? ORDER BY mapping_id", (task["task_id"],))
        for row in rows:
            profile = await self.store.get(row["profile_id"], tx=tx)
            if profile["enabled"]:
                profiles.append(
                    {
                        "mapping_id": row["mapping_id"],
                        "profile_id": row["profile_id"],
                        "profile": _freeze(profile),
                        "mappings": await self.store.mappings(tx, profile),
                        "mode": "full",
                        "analysis_ref": None,
                        "file_refs": [],
                        "task_timeout_seconds": task["task_timeout_seconds"],
                    }
                )
        args = {
            "name": task["name"],
            "task_revision": task["revision"],
            "profiles": profiles,
            "postprocess": task["postprocess"],
            "task_timeout_seconds": task["task_timeout_seconds"],
        }
        retired = await tx.fetchall(
            "SELECT profile_id FROM mw_strm_profiles WHERE binding_id=? AND json_extract(options_json,'$.mapping_set_id')=?",
            (task["binding_id"], task["task_id"]),
        )
        args["cleanup_profiles"] = [_freeze(await self.store.get(row["profile_id"], tx=tx)) for row in retired]
        return asdict(await self.jobs.create_in(tx, JobCommand("strm.task", task["task_id"], key, args, config_revision, LIBRARY_OWNER, context)))

    async def run(self, context, key, task_id, revision):
        async def command(tx):
            task = await self.get(task_id, tx=tx)
            self.store.check_revision(task, revision)
            return 202, await self._enqueue(tx, task, context, await _config_revision(tx), uuid4().hex)

        return await self.requests.execute(context.actor_key, "strm-task.run", key, {"task_id": task_id, "revision": revision}, command)

    async def schedule_in(self, tx, occurrence):
        task = await self.get(occurrence.subject_id, tx=tx)
        if not task["enabled"] or task["archived"]:
            return None
        receipt = await self._enqueue(tx, task, occurrence.context, occurrence.config_revision, f"strm-task:{occurrence.schedule_id}:{occurrence.due_at_ms}")
        return receipt["job_id"]

    async def execute(self, execution):
        if self._expired(execution):
            return await self.control(execution)
        results = []
        for args in execution.job["input"]["profiles"]:
            profile = args["profile"]
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
                command = JobCommand(
                    "library.scan",
                    args["profile_id"],
                    f"strm-task:{execution.claim.job_id}:{execution.claim.attempt_no}:{args['mapping_id']}",
                    {"binding_id": profile["binding_id"], "root_id": profile["cloud_root_id"], "recursive": True, "strm_followup": args},
                    execution.job["config_revision"],
                    LIBRARY_OWNER,
                    replace(execution.context, parent_span_id=execution.span_id),
                    parent_job_id=execution.claim.job_id,
                )
                scan_id = (await self.jobs.create_in(tx, command)).job_id
            job = await self.jobs.get(scan_id, owner_key=LIBRARY_OWNER)
            if job["state"] == "succeeded" and (job["result"] or {}).get("strm_job_id"):
                job = await self.jobs.get(job["result"]["strm_job_id"], owner_key=LIBRARY_OWNER)
            if job["state"] not in TERMINAL_JOB_STATES:
                if job["state"] == "waiting_review":
                    return JobOutcome("waiting_review", {"mappings": results, "dependency_job_ids": [job["job_id"]]}, code=(job["error"] or {}).get("code"))
                return JobOutcome("waiting_external", {"mappings": results, "dependency_job_ids": [job["job_id"]]}, available_at_ms=self.jobs.clock() + 100)
            results.append({"mapping_id": args["mapping_id"], "job_id": job["job_id"], "state": job["state"], "result": job["result"], "error": job["error"]})
        failed = [row for row in results if row["state"] != "succeeded"]
        result = {"mappings": results, "changed": sum((row["result"] or {}).get("changed", 0) for row in results)}
        if not failed:
            removed, conflicts = await self._cleanup_mappings(execution, results)
            result.update(removed=removed, changed=result["changed"] + removed, conflicts=conflicts)
            if conflicts:
                return JobOutcome("waiting_review", result, code=conflicts[0]["code"])
        if result["changed"]:
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, execution.claim)
                await self.handlers._strm_changed(
                    tx, execution, {"profile_id": execution.job["subject_ref"], "postprocess": execution.job["input"]["postprocess"]}, LIBRARY_OWNER, result
                )
        return JobOutcome(
            "partial_success" if failed and len(failed) < len(results) else "failed" if failed else "succeeded",
            result,
            code=(recorded_error_code(failed[0]) or "STRM_MAPPING_FAILED") if failed else None,
        )

    async def _cleanup_mappings(self, execution, results):
        frozen = await self.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='mapping_cleanup'", (execution.claim.job_id,))
        saved = json.loads(frozen[0]) if frozen else {"actions": [], "conflicts": []}
        if frozen is None or saved["conflicts"]:
            known = {item["before"]["artifact_id"] for item in saved["actions"]}
            saved["conflicts"] = []
            for args, result in zip(execution.job["input"]["profiles"], results, strict=True):
                child = await self.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (result["job_id"],))
                snapshot = json.loads(child[0]).get("snapshot_id")
                profiles = execution.job["input"].get("cleanup_profiles", [args["profile"]])
                for profile in profiles:
                    actions, conflicts = await self.handlers.cleanup.mapping_transfers(
                        profile,
                        snapshot,
                        args["mappings"],
                        job_id=execution.claim.job_id + ":" + profile["profile_id"],
                        snapshot_profile=args["profile"],
                    )
                    for item in actions:
                        if item.before["artifact_id"] not in known:
                            saved["actions"].append({"profile": profile, **asdict(item)})
                            known.add(item.before["artifact_id"])
                    saved["conflicts"].extend(conflicts)
            await self.jobs.checkpoint(execution.claim, "mapping_cleanup", saved)
        removed, conflicts = 0, list(saved["conflicts"])
        for item in saved["actions"]:
            try:
                done = await self.handlers.cleanup.apply(
                    execution.claim, item["profile"], item["file_ref"], item["before"], item["after"], item["operation_key"]
                )
                removed += int(done["changed"])
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                    raise
                conflicts.append({"artifact_id": item["before"]["artifact_id"], "code": exc.code})
        return removed, conflicts

    def _expired(self, execution):
        return self.jobs.clock() >= execution.job["started_at_ms"] + execution.job["timeout_seconds"] * 1000

    async def control(self, execution):
        await self.handlers.generator.writer.reconcile(execution.claim)
        async with self.db.transaction() as tx:
            parent = await self.jobs.assert_fence(tx, execution.claim)
            timed_out = parent["error_code"] == "TASK_TIMEOUT" or self._expired(execution)
            stopping = parent["cancel_requested_at_ms"] is not None or timed_out
            children = await tx.fetchall(
                """WITH RECURSIVE children AS (
                SELECT job_id FROM mw_jobs WHERE parent_job_id=? UNION
                SELECT j.job_id FROM mw_jobs j JOIN children c ON j.parent_job_id=c.job_id
            ) SELECT j.* FROM mw_jobs j JOIN children c USING(job_id)""",
                (execution.claim.job_id,),
            )
            live = [row for row in children if row["state"] not in TERMINAL_JOB_STATES]
            if stopping:
                for child in live:
                    if child["state"] not in {"cancel_requested", "reconciling"}:
                        await self.jobs.cancel_in(tx, child["job_id"], child["revision"], context=execution.context, owner_key=LIBRARY_OWNER)
            elif any(row["state"] == "waiting_review" for row in live):
                return JobOutcome("waiting_review", {"dependency_job_ids": [row["job_id"] for row in live]}, code="STRM_MAPPING_PENDING")
            if live or timed_out and parent["state"] == "waiting_external":
                return JobOutcome(
                    "reconciling" if stopping else "waiting_external",
                    {"dependency_job_ids": [row["job_id"] for row in live]},
                    available_at_ms=self.jobs.clock() + 100,
                    code="TASK_TIMEOUT" if timed_out else None,
                )
            if stopping:
                return JobOutcome(
                    "cancelled" if parent["cancel_requested_at_ms"] is not None else "failed", code="TASK_TIMEOUT" if timed_out else parent["error_code"]
                )
        return JobOutcome("queued")
