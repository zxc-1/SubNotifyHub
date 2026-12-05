"""STRM profile commands and persisted local workflow handlers."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

from pydantic import ValidationError

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand, JobReceipt
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.jobs.recovery import control_outcome
from services.media_workflows.jobs.registry import JobExecution, JobOutcome, JobRegistry
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.schedules import ScheduleStore
from services.media_workflows.stores.strm import StrmProfile, StrmProfileCreate, StrmStore
from services.media_workflows.strm.cleanup import StrmCleanup
from services.media_workflows.strm.generator import StrmGenerator, checked_snapshot, write_progress
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.paths import safe_output_path
from services.media_workflows.strm.templates import DEFAULT_FILENAME_TEMPLATE

if TYPE_CHECKING:
    from services.media_workflows.jobs.scheduler import ScheduleOccurrence
    from services.media_workflows.stores.plans import PlanStore


def _freeze(profile: dict) -> dict:
    fields = {*StrmProfile.model_fields, "profile_id", "revision"}
    return {key: value for key, value in profile.items() if key in fields}


def _naming_profile(profile: dict, execution: JobExecution) -> dict:
    if profile["mode"] == "organized" and profile["filename_template"] == DEFAULT_FILENAME_TEMPLATE:
        config = OrganizationConfig.model_validate(execution.job["config_snapshot"].get("organization", {}))
        return {**profile, "active_naming_templates": config.active_filenames()}
    return profile


def _profile_values(profile: dict) -> dict:
    return {key: profile[key] for key in StrmProfile.model_fields}


async def _config_revision(tx: SqlTransaction) -> int:
    row = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
    return row[0]


async def _mappings(tx: SqlTransaction, profile: dict) -> list[dict]:
    return await StrmStore.mappings(tx, profile)


class StrmCommands:
    def __init__(
        self,
        db: Db,
        store: StrmStore,
        jobs: JobStore,
        requests: IdempotencyStore,
        plans: PlanStore,
        schedules: ScheduleStore,
        drive: MediaDrivePort,
        allowed_roots: tuple[Path, ...],
        *,
        grants: GrantService | None = None,
    ):
        self.db = db
        self.store = store
        self.jobs = jobs
        self.requests = requests
        self.plans = plans
        self.schedules = schedules
        self.drive = drive
        self.allowed_roots = allowed_roots
        self.grants = grants

    async def _validate_root(self, profile: StrmProfile) -> None:
        safe_output_path(Path(profile.output_root), ".strm-check", self.allowed_roots)
        await self.drive.verify_binding(profile.binding_id)
        root = await self.drive.stat(profile.binding_id, profile.cloud_root_id)
        if (root.binding_id, root.file_id, root.is_dir) != (profile.binding_id, profile.cloud_root_id, True):
            raise MediaWorkflowError("VALIDATION_ERROR", "STRM cloud root must be a directory in the selected binding")

    async def _save_schedule(self, tx: SqlTransaction, profile: dict) -> dict:
        schedule = profile["schedule"]
        await self.schedules.upsert_in(
            tx,
            "strm_profile",
            profile["profile_id"],
            schedule["cron"],
            schedule["timezone"],
            profile["enabled"] and schedule["enabled"],
        )
        return await self.store.get(profile["profile_id"], tx=tx)

    async def create(self, context: CommandContext, key: str, profile: StrmProfile) -> tuple[int, dict]:
        operation = "strm.profile.create"
        inherit_defaults = isinstance(profile, StrmProfileCreate)
        supplied = profile.model_dump(mode="json", exclude_unset=inherit_defaults)
        request = {"profile": supplied} if inherit_defaults else supplied
        legacy_request = profile.model_dump(mode="json")
        previous = await self.requests.replay(context.actor_key, operation, key, request, previous_inputs=lambda _: (legacy_request,))
        if previous is not None:
            return previous
        await self._validate_root(profile)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            values = supplied
            if inherit_defaults:
                config = await tx.fetchone(
                    "SELECT payload_json FROM mw_config_versions WHERE revision=(SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1)"
                )
                defaults = {key: value for key, value in json.loads(config["payload_json"]).get("strm", {}).items() if key in StrmProfile.model_fields}
                values = {**defaults, **supplied}
            try:
                resolved = StrmProfile.model_validate(values)
            except ValidationError as exc:
                fields = [{"loc": list(item["loc"]), "type": item["type"]} for item in exc.errors(include_input=False)]
                raise MediaWorkflowError("VALIDATION_ERROR", "invalid STRM profile defaults", details={"fields": fields}) from None
            if resolved.mapping_set_id and await tx.fetchone("SELECT 1 FROM mw_strm_tasks WHERE task_id=?", (resolved.mapping_set_id,)):
                raise MediaWorkflowError("INVALID_STATE", "请在 STRM 任务中添加此路径映射")
            created = await self.store.create(resolved, tx=tx)
            return 201, await self._save_schedule(tx, created)

        return await self.requests.execute(context.actor_key, operation, key, request, command)

    async def _assert_independent_profile(self, tx: SqlTransaction, profile_id: str) -> None:
        if await tx.fetchone("SELECT 1 FROM mw_strm_task_mappings WHERE profile_id=?", (profile_id,)):
            await self.store.check_idle(tx, profile_id)
            raise MediaWorkflowError("INVALID_STATE", "请在 STRM 任务中修改此路径映射")

    async def update(self, context: CommandContext, key: str, profile_id: str, expected_revision: int, patch: dict) -> tuple[int, dict]:
        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            old = await self.store.get(profile_id, tx=tx)
            self.store.check_revision(old, expected_revision)
            await self._assert_independent_profile(tx, profile_id)
            values = _profile_values(old)
            values.update(patch)
            for field in ("schedule", "postprocess"):
                if isinstance(patch.get(field), dict):
                    values[field] = {**old[field], **patch[field]}
            try:
                profile = StrmProfile.model_validate(values)
            except ValidationError as exc:
                fields = [{"loc": list(item["loc"]), "type": item["type"]} for item in exc.errors(include_input=False)]
                raise MediaWorkflowError("VALIDATION_ERROR", "invalid STRM profile", details={"fields": fields}) from None
            safe_output_path(Path(profile.output_root), ".strm-check", self.allowed_roots)
            schedule_patch = patch.get("schedule")
            schedule_confirmed = isinstance(schedule_patch, dict) and {"cron", "timezone"} <= schedule_patch.keys()
            result = await self.store.update(profile_id, profile, expected_revision, tx=tx, schedule_confirmed=schedule_confirmed)
            return 200, await self._save_schedule(tx, result)

        if {"binding_id", "cloud_root_id"} & patch.keys():
            old = await self.store.get(profile_id)
            merged = {**_profile_values(old), **{k: patch[k] for k in ("binding_id", "cloud_root_id") if k in patch}}
            try:
                profile = StrmProfile.model_validate(merged)
            except ValidationError:
                raise MediaWorkflowError("VALIDATION_ERROR", "invalid cloud root selection") from None
            if (profile.binding_id, profile.cloud_root_id) != (old["binding_id"], old["cloud_root_id"]):
                await self._validate_root(profile)
        request = {"profile_id": profile_id, "expected_revision": expected_revision, "patch": patch}
        return await self.requests.execute(context.actor_key, "strm.profile.update", key, request, command)

    async def archive(self, context: CommandContext, key: str, profile_id: str, expected_revision: int | None = None) -> tuple[int, dict]:
        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            profile = await self.store.get(profile_id, tx=tx)
            if expected_revision is not None:
                self.store.check_revision(profile, expected_revision)
            await self._assert_independent_profile(tx, profile_id)
            await self.store.archive(profile_id, tx=tx)
            return 200, await self._save_schedule(tx, await self.store.get(profile_id, tx=tx))

        body = {"profile_id": profile_id, "expected_revision": expected_revision}
        return await self.requests.execute(context.actor_key, "strm.profile.archive", key, body, command)

    async def trigger(
        self,
        context: CommandContext,
        key: str,
        profile_id: str,
        body: dict,
        *,
        preview: bool = False,
        cleanup: bool = False,
    ) -> tuple[int, dict]:
        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            profile = await self.store.get(profile_id, tx=tx)
            if body.get("expected_revision") is not None:
                self.store.check_revision(profile, body["expected_revision"])
            mode = body.get("mode", "full")
            snapshot_id, file_refs = body.get("snapshot_id"), body.get("file_refs") or []
            if mode != "repair" and not cleanup and not profile["enabled"]:
                raise MediaWorkflowError("INVALID_STATE", "STRM generation requires an enabled profile")
            scan_first = mode == "full" and snapshot_id is None and not (preview or cleanup)
            if mode == "full" and not scan_first:
                await checked_snapshot(tx, profile, snapshot_id)
            if (mode == "incremental" and (snapshot_id or not file_refs)) or (mode != "incremental" and file_refs) or (mode == "repair" and snapshot_id):
                raise MediaWorkflowError("VALIDATION_ERROR", "STRM scope fields do not match the run mode")
            if any(ref["binding_id"] != profile["binding_id"] for ref in file_refs):
                raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "STRM incremental references do not match the binding")
            args = {
                "profile_id": profile_id,
                "profile": _freeze(profile),
                "mappings": await _mappings(tx, profile),
                "mode": mode,
                "snapshot_id": snapshot_id,
                "file_refs": file_refs,
                "analysis_ref": body.get("analysis_ref") or profile["analysis_ref"],
                "task_timeout_seconds": profile["task_timeout_seconds"],
            }
            kind = "strm.cleanup_preview" if cleanup else "plan.build" if preview else "strm.repair" if mode == "repair" else "strm.generate"
            config_revision = await _config_revision(tx)
            run_key = uuid4().hex
            if scan_first:
                receipt = await self._scan_then_generate(tx, args, run_key, config_revision, context)
            else:
                receipt = await self.jobs.create_in(tx, JobCommand(kind, profile_id, run_key, args, config_revision, LIBRARY_OWNER, context))
            return 202, asdict(receipt)

        operation = "strm.cleanup.preview" if cleanup else "strm.preview" if preview else "strm.run"
        return await self.requests.execute(context.actor_key, operation, key, {"profile_id": profile_id, **body}, command)

    async def rotate(
        self,
        context: CommandContext,
        key: str,
        artifact_id: str,
        expected_revision: int,
        grants: GrantService | None = None,
    ) -> tuple[int, dict]:
        grants = grants or self.grants
        if grants is None:
            raise RuntimeError("STRM rotation requires a grant service")

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            artifact = await self.store.get_artifact(artifact_id, tx=tx)
            self.store.check_revision(artifact, expected_revision)
            if artifact["state"] not in {"committed", "missing"}:
                raise MediaWorkflowError("INVALID_STATE", "STRM artifact is not available for rotation")
            profile = await self.store.get(artifact["profile_id"], tx=tx)
            await self.store.check_idle(tx, profile["profile_id"])
            await grants.revoke(artifact_id, tx=tx)
            await tx.execute("UPDATE mw_artifacts SET state='missing',revision=revision+1 WHERE artifact_id=?", (artifact_id,))
            args = {
                "profile_id": profile["profile_id"],
                "profile": _freeze(profile),
                "mode": "repair",
                "artifact_id": artifact_id,
                "analysis_ref": profile["analysis_ref"],
                "task_timeout_seconds": profile["task_timeout_seconds"],
            }
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "playback.rotate",
                    profile["profile_id"],
                    f"{artifact_id}:{expected_revision}",
                    args,
                    await _config_revision(tx),
                    LIBRARY_OWNER,
                    context,
                ),
            )
            return 202, asdict(receipt)

        body = {"artifact_id": artifact_id, "expected_revision": expected_revision}
        return await self.requests.execute(context.actor_key, "playback.rotate", key, body, command)

    async def schedule_in(self, tx: SqlTransaction, occurrence: ScheduleOccurrence) -> str | None:
        profile = await self.store.get(occurrence.subject_id, tx=tx)
        if not profile["enabled"] or profile["archived_at"] is not None:
            return None
        args = {
            "profile_id": profile["profile_id"],
            "profile": _freeze(profile),
            "mode": "full",
            "file_refs": [],
            "mappings": await _mappings(tx, profile),
            "analysis_ref": profile["analysis_ref"],
            "task_timeout_seconds": profile["task_timeout_seconds"],
        }
        receipt = await self._scan_then_generate(
            tx, args, f"strm-schedule:{occurrence.schedule_id}:{occurrence.due_at_ms}", occurrence.config_revision, occurrence.context
        )
        return receipt.job_id

    async def _scan_then_generate(self, tx: SqlTransaction, args: dict, run_key: str, config_revision: int, context: CommandContext) -> JobReceipt:
        profile = args["profile"]
        scan_input = {
            "binding_id": profile["binding_id"],
            "root_id": profile["cloud_root_id"],
            "recursive": True,
            "strm_followup": args,
        }
        return await self.jobs.create_in(tx, JobCommand("library.scan", profile["profile_id"], run_key, scan_input, config_revision, LIBRARY_OWNER, context))

    async def follow_scan(self, execution: JobExecution, snapshot_id: str) -> str | None:
        if not (args := execution.job["input"].get("strm_followup")):
            return None
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            await checked_snapshot(tx, args["profile"], snapshot_id)
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "strm.generate",
                    args["profile_id"],
                    f"strm-followup:{execution.claim.job_id}",
                    {**args, "snapshot_id": snapshot_id},
                    job["config_revision"],
                    LIBRARY_OWNER,
                    replace(execution.context, parent_trace_id=execution.context.trace_id, parent_span_id=execution.span_id),
                    parent_job_id=execution.claim.job_id,
                ),
            )
            return receipt.job_id


class StrmHandlers:
    def __init__(self, generator: StrmGenerator, cleanup: StrmCleanup, plans: PlanStore, outbox: OutboxStore):
        self.generator = generator
        self.cleanup = cleanup
        self.plans = plans
        self.outbox = outbox
        self.db = generator.db

    def register(self, registry: JobRegistry, *, register_plan_build: bool = True) -> None:
        for kind in ("strm.generate", "strm.repair", "playback.rotate"):
            registry.register(kind, self.generate, control=self.control)
        if register_plan_build:
            registry.register("plan.build", self.preview)
        registry.register("strm.cleanup_preview", self.preview)

    async def generate(self, execution: JobExecution) -> JobOutcome:
        args = execution.job["input"]
        result = await self.generator.run(
            execution.claim,
            args["profile_id"],
            args["mode"],
            args.get("snapshot_id"),
            args.get("file_refs", []),
            args.get("analysis_ref"),
            profile=_naming_profile(args["profile"], execution),
            mappings=args.get("mappings"),
            artifact_id=args.get("artifact_id"),
        )
        if args["mode"] == "full" and not result.get("error_code"):
            result = await self._sync_cleanup(execution, result)
        result = await self._result(execution, args["profile"], result)
        code = result.get("error_code")
        if code:
            return JobOutcome("waiting_review", result=result, code=code)
        return JobOutcome("succeeded", result=result)

    async def _sync_cleanup(self, execution: JobExecution, result: dict) -> dict:
        args = execution.job["input"]
        step = "sync_cleanup"
        row = await self.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?", (execution.claim.job_id, step))
        frozen = json.loads(row[0]) if row else {"actions": [], "conflicts": []}
        if not row or frozen["conflicts"]:
            actions, conflicts = await self.cleanup.preview(args["profile"], args["snapshot_id"], job_id=execution.claim.job_id)
            known = {item["before"]["artifact_id"] for item in frozen["actions"]}
            for item in actions:
                if item.before["artifact_id"] not in known:
                    frozen["actions"].append(asdict(item))
            frozen["conflicts"] = conflicts
            await execution.store.checkpoint(execution.claim, step, frozen)
        conflicts = list(frozen["conflicts"])
        removed = 0
        for item in frozen["actions"]:
            try:
                applied = await self.cleanup.apply(execution.claim, args["profile"], item["file_ref"], item["before"], item["after"], item["operation_key"])
                removed += int(applied["changed"])
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                    raise
                conflicts.append({"file_id": item["file_ref"]["file_id"], "code": exc.code})
        result = {**result, "removed": removed, "conflicts": result["conflicts"] + len(conflicts)}
        if conflicts:
            result["error_code"] = conflicts[0]["code"]
        return result

    async def preview(self, execution: JobExecution) -> JobOutcome:
        args = execution.job["input"]
        profile, snapshot_id = _naming_profile(args["profile"], execution), args["snapshot_id"]
        used_templates = {}
        cleanup = execution.job["kind"] == "strm.cleanup_preview"
        analysis_ref = args.get("analysis_ref") if profile["mode"] == "organized" and not cleanup else None
        try:
            if cleanup:
                actions, conflicts = await self.cleanup.preview(profile, snapshot_id, job_id=execution.claim.job_id)
            else:
                actions, conflicts = await self.generator.preview(
                    profile,
                    snapshot_id,
                    args["mappings"],
                    job_id=execution.claim.job_id,
                    analysis_ref=analysis_ref,
                    used_templates=used_templates,
                )
            async with self.db.transaction() as tx:
                job = await execution.store.assert_fence(tx, execution.claim, for_dispatch=True)
                snapshot = await checked_snapshot(tx, profile, snapshot_id)
                if analysis_ref is not None:
                    await self.generator.require_confirmed_analysis(profile, analysis_ref, tx=tx)
                plan_id = await self.plans.create_in(
                    tx,
                    job_id=execution.claim.job_id,
                    kind="strm_cleanup" if cleanup else "strm",
                    binding_id=profile["binding_id"],
                    config_revision=job["config_revision"],
                    inputs={
                        **args,
                        "profile": profile,
                        "used_naming_templates": used_templates,
                        "analysis_ref": analysis_ref,
                        "profile_revision": profile["revision"],
                        "snapshot_revision": snapshot["revision"],
                    },
                    actions=actions,
                    analysis_id=analysis_ref["analysis_id"] if analysis_ref else None,
                    snapshot_id=snapshot_id,
                    conflicts=conflicts,
                )
        except MediaWorkflowError as exc:
            if profile["mode"] == "organized" and exc.code in {"ANALYSIS_REVIEW_REQUIRED", "ACCOUNT_IDENTITY_CHANGED", "STRM_MAPPING_AMBIGUOUS"}:
                return JobOutcome("waiting_review", result={"error_code": "ANALYSIS_REVIEW_REQUIRED"}, code="ANALYSIS_REVIEW_REQUIRED")
            raise
        return JobOutcome("succeeded", result={"plan_id": plan_id, "counts": {"actions": len(actions), "conflicts": len(conflicts)}})

    async def execute_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        args = plan["inputs"]
        profile = args["profile"]
        current = await self.generator.store.get(profile["profile_id"])
        if current["revision"] != profile["revision"]:
            raise MediaWorkflowError("PLAN_STALE", "STRM profile changed after preview")
        cursor = None
        verified, committed = await self._confirmed_files(plan)
        result = {"verified_files": len(verified), "committed_artifacts": len(committed), "changed": 0, "conflicts": 0}
        step = f"write.{execution.claim.attempt_no}"
        await execution.store.checkpoint(execution.claim, step, write_progress(result))
        while True:
            page = await self.plans.actions(plan["plan_id"], cursor=cursor, limit=100)
            for action in page["items"]:
                if action["state"] in {"confirmed", "skipped"}:
                    continue
                await self._settle_action(execution, plan, action, verified, committed, result, step)
                result.update(verified_files=len(verified), committed_artifacts=len(committed))
                await execution.store.checkpoint(execution.claim, step, write_progress(result))
            cursor = page["next_cursor"]
            if cursor is None:
                break
        await execution.store.checkpoint(execution.claim, step, write_progress(result, "waiting" if result["conflicts"] else "confirmed"))
        result = await self._result(execution, profile, result)
        if result["conflicts"]:
            return JobOutcome("waiting_review", result=result, code=result["error_code"])
        return JobOutcome("succeeded", result=result)

    async def _confirmed_files(self, plan: dict) -> tuple[set, set]:
        # A previous attempt can confirm a reused artifact without creating a new write receipt.
        confirmed = await self.db.fetchall(
            """SELECT json_extract(before_json,'$.file_ref.file_id') AS file_id,kind FROM mw_plan_actions
               WHERE plan_id=? AND state='confirmed' AND kind IN ('remove_strm','write_strm','relocate_strm','adopt_strm')""",
            (plan["plan_id"],),
        )
        return {row["file_id"] for row in confirmed}, {row["file_id"] for row in confirmed if row["kind"] != "remove_strm"}

    async def _settle_action(self, execution: JobExecution, plan: dict, action: dict, verified: set, committed: set, result: dict, step: str) -> None:
        """Apply one plan action and record it as confirmed, or as failed when it conflicts with the current files."""
        try:
            completed = await self._apply_action(execution, plan, action, verified, committed, result, step)
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            result["conflicts"] += 1
            result.setdefault("error_code", exc.code)
            async with self.db.transaction() as tx:
                await execution.store.assert_fence(tx, execution.claim)
                await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], "failed", error_code=exc.code)
        else:
            result["changed"] += completed["changed"]
            async with self.db.transaction() as tx:
                await execution.store.assert_fence(tx, execution.claim)
                await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], "confirmed")

    async def _apply_action(self, execution: JobExecution, plan: dict, action: dict, verified: set, committed: set, result: dict, step: str) -> dict:
        profile = plan["inputs"]["profile"]
        if action["kind"] == "remove_strm":
            file_ref = action["file_ref"]
            completed = await self.cleanup.apply(execution.claim, profile, file_ref, action["before"], action["after"], action["operation_key"])
            verified.add(file_ref["file_id"])
            return completed
        if action["kind"] in {"write_strm", "relocate_strm", "adopt_strm"}:
            return await self._write_action(execution, plan, action, verified, committed, result, step)
        raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "unknown STRM plan action")

    async def _write_action(self, execution: JobExecution, plan: dict, action: dict, verified: set, committed: set, result: dict, step: str) -> dict:
        args = plan["inputs"]
        profile = args["profile"]
        before, after, file_ref = action["before"], action["after"], action["file_ref"]
        if file_ref["binding_id"] != profile["binding_id"]:
            raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "STRM action does not match the binding")
        if profile["mode"] == "organized" and plan["kind"] == "strm":
            await self.generator.verify_organized_action(
                profile,
                args.get("analysis_ref"),
                file_ref["file_id"],
                relative_path=after["relative_path"],
            )
        elif plan["snapshot_id"]:
            await self.generator.verify_snapshot_path(profile, plan["snapshot_id"], file_ref["file_id"])
        if profile["mode"] == "raw" and await self.generator.is_staged_file(profile, file_ref["file_id"]):
            raise MediaWorkflowError("SOURCE_CHANGED", "STRM source is in a managed staging directory")
        expected = {key: before[key] for key in ("artifact_id", "relative_path", "revision", "content_sha256") if key in before}
        adopt_digest = before.get("legacy_digest") if action["kind"] == "adopt_strm" else None
        if action["kind"] == "adopt_strm" and not adopt_digest:
            raise MediaWorkflowError("PLAN_STALE", "legacy STRM adoption requires verified original content evidence")
        verified.add(file_ref["file_id"])
        result["verified_files"] = len(verified)
        pending = (file_ref["file_id"], after["relative_path"]) if file_ref["file_id"] not in committed else None
        await execution.store.checkpoint(execution.claim, step, write_progress(result, pending=pending))
        completed = await self.generator.writer.write(
            execution.claim,
            profile,
            file_ref["file_id"],
            after["relative_path"],
            operation_key=action["operation_key"],
            expected=expected or None,
            adopt_digest=adopt_digest,
        )
        committed.add(file_ref["file_id"])
        return completed

    async def _result(self, execution: JobExecution, profile: dict, result: dict) -> dict:
        async with self.db.transaction() as tx:
            job = await execution.store.assert_fence(tx, execution.claim)
            changed = await tx.fetchone(
                """SELECT count(*) FROM mw_operation_receipts WHERE job_id=? AND state='confirmed'
                   AND kind IN ('write_strm','relocate_strm','adopt_strm','remove_strm') AND json_extract(receipt_json,'$.changed')=1""",
                (job["job_id"],),
            )
            result = {**result, "changed": changed[0]}
            await tx.execute("UPDATE mw_jobs SET result_json=? WHERE job_id=?", (json.dumps(result), job["job_id"]))
            if result["changed"]:
                await self._strm_changed(tx, execution, profile, job["owner_key"], result)
            return result

    async def _strm_changed(self, tx: SqlTransaction, execution: JobExecution, profile: dict, owner: str, result: dict) -> None:
        job_id = execution.claim.job_id
        parent = await tx.fetchone(
            """WITH RECURSIVE ancestors AS (
                 SELECT job_id,parent_job_id,kind FROM mw_jobs WHERE job_id=?
                 UNION SELECT j.job_id,j.parent_job_id,j.kind FROM mw_jobs j JOIN ancestors a ON j.job_id=a.parent_job_id
               ) SELECT 1 FROM ancestors WHERE kind IN ('subscription.run','subscription.batch_run') LIMIT 1""",
            (job_id,),
        )
        existing = await tx.fetchone("SELECT 1 FROM mw_job_events WHERE job_id=? AND event_type='strm.changed'", (job_id,))
        if parent or existing:
            return
        now = execution.store.clock()
        event = await execution.store.events.append_in(
            tx,
            "strm.changed",
            context=execution.context,
            owner_key=owner,
            job_id=job_id,
            attempt_no=execution.claim.attempt_no,
            payload={"counts": {"changed": result["changed"]}},
            now_ms=now,
        )
        for flag, kind in (("emby_refresh", "emby.refresh"), ("notify", "notify")):
            if profile["postprocess"].get(flag):
                payload = {"profile_id": profile["profile_id"], "changed": result["changed"]}
                await self.outbox.enqueue_in(
                    tx,
                    source_event_id=event["event_id"],
                    owner_key=owner,
                    job_id=job_id,
                    kind=kind,
                    payload=payload,
                )

    async def control(self, execution: JobExecution) -> JobOutcome:
        profile = execution.job["input"]["profile"]
        return await self._reconcile(execution, profile)

    async def control_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        if plan["kind"] not in {"strm", "strm_cleanup", "strm_adopt"}:
            return await control_outcome(execution)
        return await self._reconcile(execution, plan["inputs"]["profile"])

    async def _reconcile(self, execution: JobExecution, profile: dict) -> JobOutcome:
        await self.generator.writer.reconcile(execution.claim)
        row = await self.db.fetchone("SELECT cancel_requested_at_ms,error_code FROM mw_jobs WHERE job_id=?", (execution.claim.job_id,))
        if row["cancel_requested_at_ms"] is not None or row["error_code"] == "TASK_TIMEOUT":
            result = await self._result(execution, profile, execution.job.get("result") or {})
            if row["cancel_requested_at_ms"] is not None:
                return JobOutcome("cancelled", result=result)
            return JobOutcome("failed", result=result, code="TASK_TIMEOUT")
        return JobOutcome("queued", available_at_ms=execution.store.clock())
