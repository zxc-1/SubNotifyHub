"""Execute approved organization actions with fenced receipts and read-only recovery."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.footprints import (
    BUSY_WAIT_MS,
    Footprint,
    UnreadablePaths,
    blocking_operation_in,
    entry_keys,
    organize_action_keys,
    plan_keys,
)
from services.media_workflows.library.planner import (
    cloud_identity,
    directory_identity,
    find_named,
    residue_identity,
    safe_target_ancestry,
    source_matches,
    verify_source,
)
from services.media_workflows.library.replacement import ReplacementOperations
from services.media_workflows.library.verification import directory_entries, relative_directory_names
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore, assert_plan_fresh
from services.media_workflows.stores.receipts import ReceiptStore

if TYPE_CHECKING:
    from services.media_workflows.stores.analysis import AnalysisStore

_BINDING_STEP = "organization_binding"
_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
_FENCE_ERRORS = {"LEASE_LOST", "TASK_TIMEOUT"}


@dataclass
class _SourceCleanup:
    """Frozen inputs and running tallies of one source-folder cleanup."""

    claim: JobClaim
    binding: str
    target: str
    root: str
    reviewed: bool
    expected: dict
    pending: list = field(default_factory=list)
    retained: bool = False
    removed: bool = False


def _cleanup_identity(current: CloudEntry, folder: dict) -> dict:
    return directory_identity(current) if folder["is_dir"] else {**residue_identity(current), "relative_path": folder["relative_path"]}


class Organizer(ReplacementOperations):
    def __init__(
        self, analyses: AnalysisStore, plans: PlanStore, drive: MediaDrivePort, jobs: JobStore, receipts: ReceiptStore, *, writer=None, grants=None
    ) -> None:
        self.analyses = analyses
        self.plans = plans
        super().__init__(plans.db, drive, jobs, receipts, writer, grants)

    async def _plan_keys(self, plan: dict) -> Footprint | None:
        """The paths the plan's actions, source cleanup and version replacements can change; None when one is unreadable."""
        inputs = plan["inputs"]
        removed = [*(inputs.get("source_cleanup") or ()), *(inputs.get("source_cleanup_files") or ())]
        removed += [old for replacement in inputs.get("replacements") or () for old in replacement["old_files"]]
        try:
            parts = [organize_action_keys(action["kind"], action["before"], action["after"]) async for action in self._actions(plan)]
            return plan_keys([*parts, *(entry_keys(item, removed=True) for item in removed)])
        except UnreadablePaths:
            return None

    async def _reserve_binding(self, claim: JobClaim, plan: dict) -> str | None:
        """Hold the account for this plan; otherwise the code of what holds it back."""
        binding = plan["binding_id"]
        keys = await self._plan_keys(plan)
        now = self.jobs.clock()
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            busy = await tx.fetchone(
                """SELECT 1 FROM mw_job_steps s JOIN mw_jobs j ON j.job_id=s.job_id
                     WHERE s.step_key=? AND json_extract(s.checkpoint_json,'$.binding_id')=?
                       AND j.state IN ('running','reconciling','cancel_requested') AND j.lease_until_ms>? AND j.job_id<>? LIMIT 1""",
                (_BINDING_STEP, binding, now, claim.job_id),
            )
            if busy is not None:
                return "BINDING_BUSY"
            if await blocking_operation_in(tx, binding, claim.job_id, keys) is not None:
                return "CLOUD_PATH_BUSY"
            await self.jobs.checkpoint_in(tx, claim, _BINDING_STEP, {"binding_id": binding})
        return None

    async def execute(self, claim: JobClaim, plan_id: str) -> dict:
        job = await self.jobs.execution_details(claim)
        plan = await self.plans.get(plan_id, job["context"]["owner_key"])
        if plan["execution_job_id"] != claim.job_id or plan["kind"] != "organize":
            raise MediaWorkflowError("PLAN_NOT_READY", "当前任务无权执行整理计划")
        assert_plan_fresh(
            revision=plan["revision"],
            expected_revision=job["input"]["expected_revision"],
            digest=plan["digest"],
            expected_digest=job["input"]["digest"],
            expires_at_ms=plan["expires_at_ms"],
            now_ms=self.jobs.clock(),
        )
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            await self.plans.assert_sources_in(tx, plan)
        outcome = await self._run(claim, plan)
        return {"state": outcome.state, **(outcome.result or {}), "error_code": outcome.code}

    async def execute_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        return await self._run(execution.claim, plan)

    async def _run(self, claim: JobClaim, plan: dict) -> JobOutcome:
        if (busy := await self._reserve_binding(claim, plan)) is not None:
            return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + BUSY_WAIT_MS[busy], code=busy)
        await self.drive.verify_binding(plan["binding_id"])
        prior = await self.db.fetchone("SELECT 1 FROM mw_operation_receipts WHERE job_id=? LIMIT 1", (claim.job_id,))
        if prior is None:
            for source in plan["inputs"]["sources"]:
                await verify_source(self.drive, source)

        unresolved, first_error = await self._apply_pending(claim, plan)
        if unresolved is not None:
            return unresolved
        stages = await self._remove_stages(claim, plan)
        result = await self._results(plan)
        if stages is not None:
            unknown = stages.pop("unknown")
            result["staging_cleanup"] = stages
            if unknown:
                return JobOutcome("reconciling", result, code=_UNKNOWN)
        if first_error:
            state = "partial_success" if result["counts"]["confirmed_files"] else "failed"
            return JobOutcome(state, result, code=first_error)
        try:
            await self._replace_versions(claim, plan)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            state = "reconciling" if await self.jobs.has_unresolved(claim) else "partial_success"
            return JobOutcome(state, result, code=exc.code)
        folders = plan["inputs"].get("source_cleanup")
        if (
            folders is not None
            and plan["inputs"]["operation_mode"] == "move"
            and result["counts"]["confirmed_files"]
            and not result["counts"]["failed_actions"]
        ):
            cleanup = await self._cleanup_source(claim, plan, folders) if folders else "protected"
            result["source_cleanup"] = {"state": cleanup}
            if cleanup == "unknown":
                return JobOutcome("reconciling", result, code=_UNKNOWN)
        return JobOutcome("succeeded", result)

    async def _apply_pending(self, claim: JobClaim, plan: dict) -> tuple[JobOutcome | None, str | None]:
        """Apply unfinished actions; return a reconciling outcome when one stays unknown, plus the first failure code."""
        first_error = None
        async for action in self._actions(plan):
            if action["state"] in {"confirmed", "skipped"}:
                continue
            try:
                if not await self._apply(claim, plan, action):
                    return JobOutcome("reconciling", await self._results(plan), code=_UNKNOWN), first_error
            except MediaWorkflowError as exc:
                if exc.code in _FENCE_ERRORS:
                    raise
                await self._project(claim, plan, action, "failed", error_code=exc.code)
                first_error = first_error or exc.code
        return None, first_error

    async def _replace_versions(self, claim, plan):
        from services.media_workflows.subscriptions.refetch import RefetchRenames

        renames = RefetchRenames(self.db, self.jobs, self.receipts, self.drive)
        for replacement in plan["inputs"].get("replacements", []):
            if replacement.get("defer_cleanup"):
                continue
            action_id = replacement["new_action_id"]
            key = f"{claim.job_id}:replacement:{action_id}"
            delivered = await self._action_receipt(plan, action_id)
            path = PurePosixPath(replacement["target"]["relative_path"])
            renamed = await self.receipts.get(key + ":name")
            if renamed:
                current = await renames.rename(claim, key + ":name", CloudEntry(**delivered, pickcode=None, modified_at_ms=None), path.name)
            else:
                current = await verify_source(self.drive, delivered)
                expected_parts = await self._parent_relative(current.binding_id, current.parent_id, replacement["target"]["target_root_id"])
                if expected_parts != path.parts[:-1]:
                    raise MediaWorkflowError("PLAN_STALE", "新版本已移出预览的目标目录")
                old_ids = {entry["file_id"] for entry in replacement["old_files"]}
                occupied = await find_named(self.drive, current.binding_id, current.parent_id, path.name)
                if occupied and occupied.file_id not in old_ids | {current.file_id}:
                    raise MediaWorkflowError("PATH_CONFLICT", "正式文件名已被计划外文件占用")
                if not callable(getattr(self.drive, "delete", None)):
                    raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前网盘无法移除被替换的旧版本")
                await self._verify_replacement_sources(key, replacement)
                for index, artifact in enumerate(replacement["artifacts"]):
                    await self.writer.remove(claim, artifact["profile"], artifact["file_id"], artifact["before"], f"{key}:strm:{index}", self.grants)
                for old in replacement["old_files"]:
                    await verify_source(self.drive, delivered)
                    await self._remove_replaced(claim, f"{key}:old:{old['file_id']}", old, replacement.get("subscription_id"))
                if current.name != path.name:
                    current = await renames.rename(claim, key + ":name", current, path.name)
            actual = await self.drive.stat(current.binding_id, current.file_id)
            if not renames.matches(actual, renames.identity(current)):
                raise MediaWorkflowError("PLAN_STALE", "整理后的正式文件已发生变化")
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, claim)
                await self.analyses.record_organization_in(
                    tx,
                    plan["analysis_id"],
                    replacement["match_id"],
                    "confirmed",
                    {**cloud_identity(actual), "relative_path": path.as_posix()},
                )

    async def _frozen_parents_match(self, item, expected, source_root):
        while item["file_id"] != source_root:
            parent = expected.get(item["parent_id"])
            if parent is None or not parent["is_dir"]:
                return False
            try:
                current = await self.drive.stat(parent["binding_id"], parent["file_id"])
            except MediaWorkflowError as exc:
                if exc.code == "NOT_FOUND":
                    return False
                raise
            if directory_identity(current) != parent:
                return False
            item = parent
        return True

    async def _cleanup_source(self, claim, plan, folders):
        binding, target = plan["binding_id"], plan["inputs"]["target_root_id"]
        reviewed = plan["inputs"].get("source_cleanup_mode") == "reviewed_nonvideo"
        files = plan["inputs"].get("source_cleanup_files", []) if reviewed else []
        if reviewed and not await safe_target_ancestry(self.drive, binding, folders[0]["file_id"], target):
            return "protected"
        moved = await self.db.fetchone("SELECT 1 FROM mw_plan_actions WHERE plan_id=? AND kind='move' AND state='confirmed' LIMIT 1", (plan["plan_id"],))
        if not moved or not await safe_target_ancestry(self.drive, binding, target, folders[0]["file_id"]):
            return "protected"
        run = _SourceCleanup(claim, binding, target, folders[0]["file_id"], reviewed, {item["file_id"]: item for item in (*folders, *files)})
        for folder in [*files, *reversed(folders)]:
            if verdict := await self._scan_cleanup_item(run, folder):
                return verdict
        for folder, key in run.pending:
            if verdict := await self._remove_cleanup_item(run, folder, key):
                return verdict
        return "partial" if run.retained and run.removed else "nonempty" if run.retained else "removed"

    async def _scan_cleanup_item(self, run: _SourceCleanup, folder: dict) -> str | None:
        """Check one frozen cleanup item before any deletion; a returned verdict ends the cleanup."""
        identifier = folder["file_id"]
        key = run.claim.job_id + ":source-cleanup:" + identifier
        receipt = await self.receipts.get(key)
        if receipt and receipt["state"] == "confirmed":
            run.removed = True
            return None
        if receipt and receipt["state"] in {"dispatched", "unknown"}:
            if await self._confirm_removed_directory(run.claim, key, folder):
                run.removed = True
                return None
            return "unknown"
        try:
            current = await self.drive.stat(run.binding, identifier)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                return "changed"
            raise
        if _cleanup_identity(current, folder) != folder:
            return "changed"
        keep_folder = False
        if folder["is_dir"]:
            verdict, keep_folder = await self._scan_cleanup_children(run, identifier)
            if verdict:
                return verdict
        if keep_folder:
            run.retained = True
        else:
            run.pending.append((folder, key))
        return None

    async def _scan_cleanup_children(self, run: _SourceCleanup, identifier: str) -> tuple[str | None, bool]:
        keep_folder = False
        async for child in directory_entries(self.drive, run.binding, identifier):
            frozen = run.expected.get(child.file_id)
            if frozen is None:
                if run.reviewed:
                    return "nonempty", keep_folder
                keep_folder = True
                continue
            actual = directory_identity(child) if child.is_dir else {**residue_identity(child), "relative_path": frozen.get("relative_path")}
            if frozen != actual:
                return "changed", keep_folder
        return None, keep_folder

    async def _remove_cleanup_item(self, run: _SourceCleanup, folder: dict, key: str) -> str | None:
        """Re-verify and delete one cleanup item; a returned verdict ends the cleanup."""
        identifier = folder["file_id"]
        current = await self.drive.stat(run.binding, identifier)
        if _cleanup_identity(current, folder) != folder:
            return "changed"
        if not await safe_target_ancestry(self.drive, run.binding, run.target, run.root):
            return "protected"
        if run.reviewed and not await safe_target_ancestry(self.drive, run.binding, run.root, run.target):
            return "protected"
        if not await self._frozen_parents_match(folder, run.expected, run.root):
            return "changed"
        if folder["is_dir"] and await self._has_entries(run.binding, identifier):
            if run.reviewed:
                return "nonempty"
            run.retained = True
            return None
        delete = getattr(self.drive, "delete", None)
        if delete is None:
            return "unsupported"
        async with self.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, run.claim, "source_cleanup", {"state": "running"})
            kind = "organization.remove_source_dir" if folder["is_dir"] else "organization.remove_source_file"
            await self.receipts.prepare_in(tx, key, run.claim.job_id, "source_cleanup", kind, folder, identifier)
        await self.receipts.mark_dispatched(run.claim, key)
        try:
            await delete(run.binding, identifier, key)
        except (MediaWorkflowError, OSError):
            # The delete may have taken effect anyway; the read-back below decides the outcome.
            pass
        if not await self._confirm_removed_directory(run.claim, key, folder):
            return "unknown"
        run.removed = True
        return None

    async def _remove_stages(self, claim: JobClaim, plan: dict) -> dict | None:
        """Delete the staging folders this plan made for its copies once nothing is left in them; None when it made none."""
        rows = await self.db.fetchall(
            """SELECT r.receipt_json FROM mw_plan_actions a JOIN mw_operation_receipts r ON r.operation_key=a.operation_key
               WHERE a.plan_id=? AND a.kind='mkdir' AND json_type(a.after_json,'$.staging')='true' AND r.state='confirmed'
               ORDER BY a.ordinal""",
            (plan["plan_id"],),
        )
        if not rows:
            return None
        counts = {"removed": 0, "kept": 0, "unknown": 0}
        for row in rows:
            counts[await self._remove_stage(claim, json.loads(row["receipt_json"])["entry"])] += 1
        return counts

    async def _remove_stage(self, claim: JobClaim, stage: dict) -> str:
        """Whether one staging folder was removed, is "unknown" while a sent delete is not read back yet, or is "kept":
        it still holds something, was changed since the plan made it, cannot be read now, or the drive cannot delete.

        Nothing is sent before the folder is read back as unchanged and empty, so a failed read never fails the plan.
        """
        binding, identifier = stage["binding_id"], stage["file_id"]
        key = f"{claim.job_id}:stage-cleanup:{identifier}"
        receipt = await self.receipts.get(key)
        if receipt is not None and receipt["state"] == "confirmed":
            return "removed"
        if receipt is not None and receipt["state"] in {"dispatched", "unknown"}:
            return "removed" if await self._confirm_removed_directory(claim, key, stage) else "unknown"
        delete = getattr(self.drive, "delete", None)
        if delete is None:
            return "kept"
        try:
            current = await self.drive.stat(binding, identifier)
            occupied = await self._has_entries(binding, identifier)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            return "removed" if exc.code == "NOT_FOUND" else "kept"
        except OSError:
            return "kept"
        if occupied or any(value != stage[field] for field, value in directory_identity(current).items()):
            return "kept"
        async with self.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, claim, "stage_cleanup", {"state": "running"})
            await self.receipts.prepare_in(tx, key, claim.job_id, "stage_cleanup", "organization.remove_stage", stage, identifier)
        await self.receipts.mark_dispatched(claim, key)
        try:
            await delete(binding, identifier, key)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
        except OSError:
            # The delete may have taken effect anyway; the read-back below decides the outcome.
            pass
        return "removed" if await self._confirm_removed_directory(claim, key, stage) else "unknown"

    async def _has_entries(self, binding: str, identifier: str) -> bool:
        async for _ in directory_entries(self.drive, binding, identifier):
            return True
        return False

    async def _actions(self, plan: dict):
        cursor = None
        while True:
            page = await self.plans.actions(plan["plan_id"], owner_key=plan["owner_key"], cursor=cursor, limit=100)
            for action in page["items"]:
                yield action
            cursor = page["next_cursor"]
            if cursor is None:
                return

    async def _action_receipt(self, plan: dict, action_id: str) -> dict:
        row = await self.db.fetchone(
            """SELECT r.receipt_json FROM mw_plan_actions a JOIN mw_operation_receipts r ON r.operation_key=a.operation_key
               WHERE a.plan_id=? AND a.action_id=? AND r.state='confirmed'""",
            (plan["plan_id"], action_id),
        )
        if row is None:
            raise MediaWorkflowError("PLAN_DEPENDENCY_FAILED", "前置整理动作尚未核验完成")
        return json.loads(row["receipt_json"])["entry"]

    async def _intent(self, plan: dict, action: dict) -> dict:
        if action["depends_on"]:
            row = await self.db.fetchone(
                """SELECT COUNT(*) FROM mw_plan_actions
                   WHERE plan_id=? AND action_id IN (SELECT value FROM json_each(?)) AND state IN ('confirmed','skipped')""",
                (plan["plan_id"], json.dumps(action["depends_on"])),
            )
            if row[0] != len(action["depends_on"]):
                raise MediaWorkflowError("PLAN_DEPENDENCY_FAILED", "前置整理动作尚未核验完成")
        after = action["after"]
        parent_id = after["parent_id"]
        if dependency := after.get("parent_action_id"):
            parent_id = (await self._action_receipt(plan, dependency))["file_id"]
        expected = action["before"]
        if dependency := after.get("source_action_id"):
            expected = await self._action_receipt(plan, dependency)
        return {
            "binding_id": plan["binding_id"],
            "kind": action["kind"],
            "parent_id": parent_id,
            "name": after["name"],
            "before": expected,
            "staging": after.get("staging", False),
        }

    async def _parent_relative(self, binding: str, parent: str, root: str) -> tuple[str, ...]:
        names = await relative_directory_names(self.drive, binding, parent, root)
        if names is None:
            raise MediaWorkflowError("PLAN_STALE", "已预览的目标目录不再位于同一绑定的指定根内")
        return names

    async def _preflight(self, plan: dict, action: dict, intent: dict) -> CloudEntry | None:
        kind, binding, parent, name = (intent[key] for key in ("kind", "binding_id", "parent_id", "name"))
        before = intent["before"]
        if kind != "mkdir":
            await verify_source(self.drive, before)
        if kind in {"mkdir", "move", "copy"}:
            actual_path = await self._parent_relative(binding, parent, action["after"].get("target_root_id", plan["inputs"]["target_root_id"]))
            after = action["after"]
            relative_path = after.get("relative_path")
            if (kind == "move" or kind == "mkdir") and relative_path and "/".join((*actual_path, name)) != relative_path:
                raise MediaWorkflowError("PLAN_STALE", "整理目标位置已改变")
            if kind == "copy":
                stage = await self._action_receipt(plan, after["parent_action_id"])
                if (*actual_path,) != (stage["name"],):
                    raise MediaWorkflowError("PLAN_STALE", "专属整理暂存目录已变化")
        candidate = await find_named(self.drive, binding, parent, name)
        if candidate is None:
            if kind == "skip":
                raise MediaWorkflowError("PLAN_STALE", "源目录尚未核验到原文件")
            return None
        if kind == "skip" and source_matches(candidate, before):
            return candidate
        raise MediaWorkflowError("PATH_CONFLICT", "整理执行位置已经存在同名对象")

    async def _apply(self, claim: JobClaim, plan: dict, action: dict) -> bool:
        if action["kind"] == "skip" and action["after"].get("reason_code"):
            await self._project(claim, plan, action, "skipped")
            return True
        key = action["operation_key"]
        receipt = await self.receipts.get(key)
        if receipt is not None:
            if receipt["state"] == "confirmed":
                await self._project(claim, plan, action, "confirmed", entry=receipt["receipt"]["entry"])
                return True
            if receipt["state"] in {"unknown", "dispatched"}:
                return await self._recheck(claim, plan, action, receipt["intent"])
            if receipt["state"] != "prepared":
                raise MediaWorkflowError("PLAN_DEPENDENCY_FAILED", "该整理动作已拒绝")
        intent = receipt["intent"] if receipt is not None else await self._intent(plan, action)
        if existing := await self._preflight(plan, action, intent):
            await self._project(claim, plan, action, "skipped", entry=cloud_identity(existing), observed=existing)
            return True

        digest = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        async with self.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, claim, action["action_id"], {"state": "running"})
            await self.receipts.prepare_in(tx, key, claim.job_id, action["action_id"], action["kind"], intent, digest)
        await self.receipts.mark_dispatched(claim, key)
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], "dispatched")

        try:
            await self._dispatch(intent, key)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            # A provider error can arrive after the effect. Read back the same intent.
        except (OSError, TimeoutError):
            pass
        return await self._recheck(claim, plan, action, intent)

    async def _dispatch(self, intent: dict, key: str) -> None:
        binding, parent, name = (intent[field] for field in ("binding_id", "parent_id", "name"))
        kind, before = intent["kind"], intent["before"]
        if kind == "mkdir":
            await self.drive.mkdir(binding, parent, name, key)
        elif kind == "copy":
            await self.drive.copy(binding, before["file_id"], parent, key)
        elif kind == "rename":
            await self.drive.rename(binding, before["file_id"], name, key)
        elif kind == "move":
            await self.drive.move(binding, before["file_id"], parent, key)
        else:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "不支持该整理动作")

    async def _observed(self, intent: dict) -> CloudEntry | None:
        binding, parent, name = (intent[key] for key in ("binding_id", "parent_id", "name"))
        candidate = await find_named(self.drive, binding, parent, name)
        if candidate is None:
            return None
        candidate = await self.drive.stat(binding, candidate.file_id)
        if (candidate.binding_id, candidate.parent_id, candidate.name) != (binding, parent, name):
            return None
        if intent["kind"] == "mkdir":
            return candidate if candidate.is_dir else None
        copied = intent["kind"] == "copy"
        if copied:
            await verify_source(self.drive, intent["before"])
        return candidate if source_matches(candidate, intent["before"], copy=copied) else None

    async def _recheck(self, claim: JobClaim, plan: dict, action: dict, intent: dict) -> bool:
        try:
            entry = await self._observed(intent)
        except (MediaWorkflowError, OSError):
            entry = None
        if entry is None:
            await self.receipts.mark_unknown(claim, action["operation_key"], _UNKNOWN)
            await self._project(claim, plan, action, "unknown", error_code=_UNKNOWN)
            return False

        value = cloud_identity(entry)
        # Project verified facts before clearing the unresolved marker. A crash
        # between these updates leaves the same receipt eligible for read-only recovery.
        await self._project(claim, plan, action, "confirmed", entry=value, observed=entry)
        await self.receipts.confirm(claim, action["operation_key"], {"entry": value})
        return True

    async def _project(
        self,
        claim: JobClaim,
        plan: dict,
        action: dict,
        state: str,
        *,
        entry: dict | None = None,
        observed: CloudEntry | None = None,
        error_code: str | None = None,
    ) -> None:
        match_id = action["file_ref"].get("match_id")
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], state, error_code=error_code)
            if observed is not None and observed.is_dir:
                await tx.execute(
                    """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
                       VALUES (?,?,?,?,1,?,?,?,?,?,'present')
                       ON CONFLICT(binding_id,file_id) DO UPDATE SET parent_id=excluded.parent_id,name=excluded.name,
                         is_dir=1,size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,
                         modified_at_ms=excluded.modified_at_ms,verified_at_ms=excluded.verified_at_ms,state='present'""",
                    (
                        observed.binding_id,
                        observed.file_id,
                        observed.parent_id,
                        observed.name,
                        observed.size,
                        observed.sha1,
                        observed.pickcode,
                        observed.modified_at_ms,
                        self.jobs.clock(),
                    ),
                )
            if match_id is None:
                return
            outcome, target = state, None
            if entry is not None:
                final = action["after"].get("final")
                outcome = "confirmed" if final else "partial"
                if observed is not None:
                    await tx.execute(
                        """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
                           VALUES (?,?,?,?,0,?,?,?,?,?,'present')
                           ON CONFLICT(binding_id,file_id) DO UPDATE SET parent_id=excluded.parent_id,name=excluded.name,
                             is_dir=0,size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,
                             modified_at_ms=excluded.modified_at_ms,verified_at_ms=excluded.verified_at_ms,state='present'""",
                        (
                            observed.binding_id,
                            observed.file_id,
                            observed.parent_id,
                            observed.name,
                            observed.size,
                            observed.sha1,
                            observed.pickcode,
                            observed.modified_at_ms,
                            self.jobs.clock(),
                        ),
                    )
                if final:
                    target = {**entry, "relative_path": action["after"]["relative_path"]}
            await self.analyses.record_organization_in(tx, plan["analysis_id"], match_id, outcome, target)

    async def _results(self, plan: dict) -> dict:
        rows = await self.db.fetchall("SELECT kind,state,after_json FROM mw_plan_actions WHERE plan_id=?", (plan["plan_id"],))
        confirmed = sum(row["state"] in {"confirmed", "skipped"} and bool(json.loads(row["after_json"]).get("final")) for row in rows)
        failed = sum(row["state"] == "failed" for row in rows)
        unknown = sum(row["state"] == "unknown" for row in rows)
        return {"plan_id": plan["plan_id"], "counts": {"confirmed_files": confirmed, "failed_actions": failed, "unknown_actions": unknown}}

    async def reconcile_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        claim = execution.claim
        await self.drive.verify_binding(plan["binding_id"])
        unresolved = False
        async for action in self._actions(plan):
            receipt = await self.receipts.get(action["operation_key"])
            if receipt and receipt["state"] in {"unknown", "dispatched"}:
                if not await self._recheck(claim, plan, action, receipt["intent"]):
                    unresolved = True
        cleanup_receipts = await self.db.fetchall(
            """SELECT operation_key,intent_json FROM mw_operation_receipts WHERE job_id=?
               AND kind IN ('organization.remove_source_dir','organization.remove_source_file','organization.remove_stage')
               AND state IN ('unknown','dispatched')""",
            (claim.job_id,),
        )
        for receipt in cleanup_receipts:
            if not await self._confirm_removed_directory(claim, receipt["operation_key"], json.loads(receipt["intent_json"])):
                unresolved = True
        if await self._reconcile_replacements(claim):
            unresolved = True
        result = await self._results(plan)
        if unresolved:
            return JobOutcome("waiting_review", result, code=_UNKNOWN)
        if execution.job["state"] == "cancel_requested" or execution.job.get("cancel_requested_at"):
            return JobOutcome("cancelled", result)
        if (execution.job.get("error") or {}).get("code") == "TASK_TIMEOUT":
            state = "partial_success" if result["counts"]["confirmed_files"] else "failed"
            return JobOutcome(state, result, code="TASK_TIMEOUT")
        return JobOutcome("queued", result, available_at_ms=self.jobs.clock())

    async def _reconcile_replacements(self, claim: JobClaim) -> bool:
        """Read back replacement side effects; return True when any of them stays unresolved."""
        unresolved = False
        replacement_receipts = await self.db.fetchall(
            """SELECT operation_key,kind,intent_json FROM mw_operation_receipts WHERE job_id=?
               AND kind IN ('organization.replace_old','refetch.rename','remove_strm') AND state IN ('unknown','dispatched')""",
            (claim.job_id,),
        )
        for row in replacement_receipts:
            intent = json.loads(row["intent_json"])
            if row["kind"] == "organization.replace_old":
                if not await self._confirm_replacement_remove(claim, row["operation_key"], intent):
                    unresolved = True
            elif row["kind"] == "remove_strm" and self.writer:
                await self.writer.reconcile(claim)
            elif row["kind"] == "refetch.rename":
                from services.media_workflows.subscriptions.refetch import RefetchRenames

                try:
                    await RefetchRenames(self.db, self.jobs, self.receipts, self.drive).reconcile(claim, row["operation_key"], intent)
                except MediaWorkflowError as exc:
                    if exc.code != _UNKNOWN:
                        raise
                    unresolved = True
            else:
                unresolved = True
        return unresolved
