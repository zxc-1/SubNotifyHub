"""Execute only the selected share leaves and deliver verified own-drive identities."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from domain.media_workflows.acquisition import SourceCandidate, TransferRequest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim, MediaEvidence
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter, ReceivingDrive
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.planner import cloud_identity, find_named, name_key, source_matches, verify_source
from services.media_workflows.library.replacement import ReplacementOperations
from services.media_workflows.library.share_analysis import ShareWorkbench
from services.media_workflows.library.staging import StagingService
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.subscriptions.refetch import RefetchRenames

_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
_FENCE = {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}


@dataclass(frozen=True)
class _LeafDelivery:
    """Operation keys and destination path frozen for one share leaf before it is received."""

    key: str
    root: str
    path: str
    parts: list[str]
    final_name: str
    final_key: str
    stage_key: str
    replacement: dict | None


class ShareReceiveJobs:
    def __init__(
        self,
        workbench: ShareWorkbench,
        drive: ReceivingDrive,
        jobs: JobStore,
        receipts: ReceiptStore,
        staging: StagingService,
        *,
        writer=None,
        grants=None,
    ) -> None:
        self.workbench = workbench
        self.plans = workbench.plans
        self.drive = drive
        self.jobs = jobs
        self.receipts = receipts
        self.staging = staging
        self.replacements = ReplacementOperations(receipts.db, drive, jobs, receipts, writer, grants)

    async def _entries(self, plan: dict):
        cursor = None
        frozen = {entry["entry_key"]: entry for entry in plan["inputs"]["entries"]}
        while True:
            page = await self.plans.actions(plan["plan_id"], owner_key=plan["owner_key"], cursor=cursor, limit=100)
            for action in page["items"]:
                yield action, frozen[action["file_ref"]["entry_key"]]
            cursor = page["next_cursor"]
            if cursor is None:
                return

    async def _source_current(self, secret: dict, leaf: dict, parent_id: str) -> None:
        for position, part in enumerate(parts := leaf["relative_path"].split("/")):
            cursor = None
            offsets = set()
            matches = []
            while True:
                entries, cursor, complete = await self.workbench.sources.page(secret, parent_id, cursor)
                matches.extend(entry for entry in entries if name_key(entry["name"]) == name_key(part))
                if cursor is None and complete:
                    break
                if cursor is None or cursor in offsets:
                    raise MediaWorkflowError("PLAN_STALE", "115 分享目录无法完整重验")
                offsets.add(cursor)
            if len(matches) != 1 or matches[0]["name"] != part:
                raise MediaWorkflowError("PLAN_STALE", "115 分享源路径已变化或出现同名歧义")
            selected = matches[0]
            if position < len(parts) - 1:
                if not selected["is_dir"]:
                    raise MediaWorkflowError("PLAN_STALE", "115 分享目录已变化")
                parent_id = selected["id"]
            elif selected["is_dir"] or (selected["id"], parent_id, selected.get("size"), selected.get("sha1")) != (
                leaf["id"],
                leaf["parent_id"],
                leaf.get("size"),
                leaf.get("sha1"),
            ):
                raise MediaWorkflowError("PLAN_STALE", "115 分享源文件身份或内容已变化")

    async def _observe(self, intent: dict) -> CloudEntry | None:
        binding, parent, name = (intent[field] for field in ("binding_id", "parent_id", "name"))
        candidate = await find_named(self.drive, binding, parent, name)
        if candidate is None:
            return None
        actual = await self.drive.stat(binding, candidate.file_id)
        if (actual.binding_id, actual.file_id, actual.parent_id, actual.name) != (binding, candidate.file_id, parent, name):
            return None
        if intent["kind"] == "mkdir":
            return actual if actual.is_dir else None
        source = intent["source"]
        return actual if actual.file_id == source["file_id"] and source_matches(actual, source) else None

    async def _check_mutation(self, claim: JobClaim, key: str, intent: dict) -> CloudEntry:
        try:
            result = await self._observe(intent)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE:
                raise
            result = None
        except OSError:
            result = None
        if result is None:
            await self.receipts.mark_unknown(claim, key, _UNKNOWN)
            raise MediaWorkflowError(_UNKNOWN, "115 接收目标尚待核验")
        await self.receipts.confirm(claim, key, {"entry": cloud_identity(result)})
        return result

    async def _mutate(self, claim: JobClaim, key: str, intent: dict) -> CloudEntry:
        old = await self.receipts.get(key)
        if old and old["state"] == "confirmed":
            entry = old["receipt"]["entry"]
            actual = await self._observe(intent)
            if actual is None or actual.file_id != entry["file_id"]:
                raise MediaWorkflowError("PLAN_STALE", "已经验证的 115 接收目标已更改")
            return actual
        if old and old["state"] in {"dispatched", "unknown"}:
            return await self._check_mutation(claim, key, intent)
        binding, parent, name = (intent[field] for field in ("binding_id", "parent_id", "name"))
        if intent["kind"] in {"move", "rename"}:
            await verify_source(self.drive, intent["source"])
        if await find_named(self.drive, binding, parent, name):
            raise MediaWorkflowError("PATH_CONFLICT", "115 接收目标已有同名对象")
        step = "delivery_" + hashlib.sha256(key.encode()).hexdigest()[:24]
        digest = hashlib.sha256(json.dumps(intent, sort_keys=True).encode()).hexdigest()
        async with self.receipts.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, claim, step, {"state": "running"})
            await self.receipts.prepare_in(tx, key, claim.job_id, step, f"share.destination.{intent['kind']}", intent, digest)
        await self.receipts.mark_dispatched(claim, key)
        try:
            if intent["kind"] == "mkdir":
                await self.drive.mkdir(binding, parent, name, key)
            elif intent["kind"] == "rename":
                await self.drive.rename(binding, intent["source"]["file_id"], name, key)
            else:
                await self.drive.move(binding, intent["source"]["file_id"], parent, key)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE:
                raise
        except OSError:
            pass
        return await self._check_mutation(claim, key, intent)

    async def _destination(self, claim: JobClaim, root: str, binding: str, parts: list[str], key: str, *, create: bool) -> str | None:
        parent = root
        for index, part in enumerate(parts):
            operation = f"{key}:directory:{index}"
            owned = await self.receipts.get(operation)
            found = await find_named(self.drive, binding, parent, part)
            if owned and create:
                found = await self._mutate(claim, operation, {"binding_id": binding, "parent_id": parent, "name": part, "kind": "mkdir"})
            if found is None:
                if not create:
                    return None
                found = await self._mutate(claim, operation, {"binding_id": binding, "parent_id": parent, "name": part, "kind": "mkdir"})
            if not found.is_dir or found.name != part:
                raise MediaWorkflowError("PATH_CONFLICT", "115 接收目录与已有条目冲突")
            parent = found.file_id
        return parent

    async def _persist(self, claim: JobClaim, plan: dict, action: dict, state: str, *, entry: CloudEntry | None = None, code: str | None = None) -> None:
        async with self.receipts.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], state, error_code=code)
            if entry is not None:
                await tx.execute(
                    """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
                       VALUES (?,?,?,?,0,?,?,?,?,?,'present') ON CONFLICT(binding_id,file_id) DO UPDATE SET
                       parent_id=excluded.parent_id,name=excluded.name,size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,
                       modified_at_ms=excluded.modified_at_ms,verified_at_ms=excluded.verified_at_ms,state='present'""",
                    (
                        entry.binding_id,
                        entry.file_id,
                        entry.parent_id,
                        entry.name,
                        entry.size,
                        entry.sha1,
                        entry.pickcode,
                        entry.modified_at_ms,
                        self.jobs.clock(),
                    ),
                )

    async def execute_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        claim, binding = execution.claim, plan["binding_id"]
        inputs = plan["inputs"]
        root = inputs["target_root_id"]
        await self.drive.verify_binding(binding)
        root_entry = await self.drive.stat(binding, root)
        if (root_entry.binding_id, root_entry.file_id, root_entry.is_dir) != (binding, root, True):
            raise MediaWorkflowError("PLAN_STALE", "115 接收目标不再是当前绑定目录")
        adapter = Pan115ReceiveAdapter(self.drive, self.jobs, self.receipts, self.workbench.secrets, claim)
        failed, delivered, cleanup_pending, skipped = [], [], [], []
        async for action, leaf in self._entries(plan):
            if action["kind"] == "skip":
                await self._record_skip(claim, plan, action, leaf, skipped)
                continue
            item = await self._prepare_leaf(plan, action, leaf, delivered)
            if item is None:
                continue
            try:
                await self._deliver_leaf(claim, plan, action, leaf, item, adapter, delivered, cleanup_pending)
            except MediaWorkflowError as exc:
                if exc.code in _FENCE:
                    raise
                if exc.code == _UNKNOWN:
                    await self._persist(claim, plan, action, "unknown", code=exc.code)
                    return JobOutcome("reconciling", {"targets": delivered}, available_at_ms=self.jobs.clock() + 30_000, code=_UNKNOWN)
                await self._persist(claim, plan, action, "failed", code=exc.code)
                failed.append({"entry_key": leaf["entry_key"], "code": exc.code})
        result = {"plan_id": plan["plan_id"], "targets": delivered, "errors": failed, "cleanup_pending": cleanup_pending}
        if skipped:
            result["skipped"] = skipped
        state = ("partial_success" if delivered else "failed") if failed else "succeeded"
        return JobOutcome(state, result, code=failed[0]["code"] if failed else None)

    async def _record_skip(self, claim: JobClaim, plan: dict, action: dict, leaf: dict, skipped: list) -> None:
        reason = action["after"]["reason_code"]
        if action["state"] != "skipped":
            await self._persist(claim, plan, action, "skipped", code=reason)
        skipped.append({"entry_key": leaf["entry_key"], "code": reason})

    async def _prepare_leaf(self, plan: dict, action: dict, leaf: dict, delivered: list) -> _LeafDelivery | None:
        """Freeze one leaf's destination; None means it was already confirmed and is reported as delivered."""
        binding, inputs = plan["binding_id"], plan["inputs"]
        key = action["operation_key"]
        after = action["after"]
        replacement = after.get("replacement")
        if replacement:
            replacement = {**replacement, "artifacts": inputs.get("replacement_artifacts", {}).get(leaf["entry_key"], [])}
        final_key = key + ":final-name"
        root = after.get("target_root_id", inputs["target_root_id"])
        root_entry = await self.drive.stat(binding, root)
        if (root_entry.binding_id, root_entry.file_id, root_entry.is_dir) != (binding, root, True):
            raise MediaWorkflowError("PLAN_STALE", "分享接收的分类根目录身份已变化")
        path = after["relative_path"]
        if action["state"] == "confirmed":
            existing = await self.receipts.get(final_key if replacement else f"{key}:move")
            delivered.append({**existing["receipt"]["entry"], "relative_path": path})
            return None
        parts = path.split("/")
        final_name = parts[-1]
        stage_key = f"{key}:stage"
        if replacement:
            parts[-1] = RefetchRenames.temporary_name(final_name, key)
        return _LeafDelivery(key, root, path, parts, final_name, final_key, stage_key, replacement)

    async def _deliver_leaf(
        self, claim: JobClaim, plan: dict, action: dict, leaf: dict, item: _LeafDelivery, adapter, delivered: list, cleanup_pending: list
    ) -> None:
        binding = plan["binding_id"]
        final = await self.receipts.get(item.final_key) if item.replacement else None
        if final:
            target = await self._mutate(claim, item.final_key, final["intent"])
            await self._cleanup_stage(claim, item.stage_key, cleanup_pending)
            await self._persist(claim, plan, action, "confirmed", entry=target)
            delivered.append({**cloud_identity(target), "relative_path": item.path})
            return
        await self._check_leaf_before_receive(claim, plan, leaf, item)
        stage = await self.staging.ensure(claim, item.stage_key, binding, item.root)
        source = await self._received_source(claim, plan, leaf, item, adapter, stage)
        parent = await self._destination(claim, item.root, binding, item.parts[:-1], item.key, create=True)
        target = await self._mutate(
            claim,
            f"{item.key}:move",
            {
                "binding_id": binding,
                "parent_id": parent,
                "name": item.parts[-1],
                "kind": "move",
                "source": source,
            },
        )
        if item.replacement:
            await self._verify_replacement(claim, item.key, item.replacement, binding, parent, item.final_name)
            await self._replace_old(claim, item.key, item.replacement, cloud_identity(target))
            target = await self._mutate(
                claim, item.final_key, {"binding_id": binding, "parent_id": parent, "name": item.final_name, "kind": "rename", "source": cloud_identity(target)}
            )
        await self._persist(claim, plan, action, "confirmed", entry=target)
        delivered.append({**cloud_identity(target), "relative_path": item.path})
        await self._cleanup_stage(claim, item.stage_key, cleanup_pending)

    async def _check_leaf_before_receive(self, claim: JobClaim, plan: dict, leaf: dict, item: _LeafDelivery) -> None:
        """Re-verify the share source and the free destination before the first receive dispatch."""
        binding, inputs = plan["binding_id"], plan["inputs"]
        operation = await self.receipts.get(item.key)
        if operation is None or operation["state"] == "prepared":
            credential = await self.workbench.secrets.get(
                inputs["secret_ref"],
                purpose="share_access",
                owner_ref=plan["owner_key"],
                now_ms=self.jobs.clock(),
            )
            await self._source_current(credential, leaf, inputs.get("source_root_id", "0"))
            parent = await self._destination(claim, item.root, binding, item.parts[:-1], item.key, create=False)
            if parent is not None and await find_named(self.drive, binding, parent, item.parts[-1]):
                raise MediaWorkflowError("PATH_CONFLICT", "115 接收目标已有同名对象")
            if item.replacement:
                await self._verify_replacement(claim, item.key, item.replacement, binding, parent, item.final_name)

    async def _received_source(self, claim: JobClaim, plan: dict, leaf: dict, item: _LeafDelivery, adapter, stage: CloudEntry) -> dict:
        """Return the received file identity in the staging folder, resuming from any earlier rename or move."""
        binding, inputs, key, parts = plan["binding_id"], plan["inputs"], item.key, item.parts
        request = TransferRequest(
            key,
            SourceCandidate(
                leaf["entry_key"],
                inputs.get("provider", "pan115"),
                {"file_id": leaf["id"], "name": leaf["name"], "parent_id": leaf["parent_id"]},
                inputs["secret_ref"],
                MediaEvidence(leaf["name"], None, (), {}, 0.0, ()),
                leaf["size"],
                leaf.get("sha1"),
                (),
            ),
            binding,
            stage.file_id,
            plan["owner_key"],
        )
        rename_key = f"{key}:rename"
        rename_receipt = await self.receipts.get(rename_key) if parts[-1] != leaf["name"] else None
        move_receipt = await self.receipts.get(f"{key}:move")
        if move_receipt and move_receipt["state"] in {"dispatched", "unknown", "confirmed"}:
            return move_receipt["intent"]["source"]
        if rename_receipt and rename_receipt["state"] != "prepared":
            return cloud_identity(await self._mutate(claim, rename_key, rename_receipt["intent"]))
        received = await adapter.ensure_submitted(request)
        if received.state == "failed":
            raise MediaWorkflowError(received.error_code or "SHARE_RECEIVE_FAILED", "115 分享未接收")
        if received.state != "verified":
            raise MediaWorkflowError(_UNKNOWN, "115 分享接收尚待核验")
        source = cloud_identity(received.target)
        if parts[-1] != leaf["name"]:
            intent = {"binding_id": binding, "parent_id": stage.file_id, "name": parts[-1], "kind": "rename", "source": source}
            source = cloud_identity(await self._mutate(claim, rename_key, intent))
        return source

    async def _cleanup_stage(self, claim, key, pending):
        try:
            if await self.staging.remove_empty(claim, key):
                return
        except MediaWorkflowError as exc:
            if exc.code in _FENCE:
                raise
        stage = await self.receipts.get(key)
        if stage and stage["state"] == "confirmed":
            pending.append(stage["receipt"]["file_id"])

    async def _verify_replacement(self, claim, key, replacement, binding, parent, name):
        if parent is None or any(old["parent_id"] != parent for old in replacement["old_files"]):
            raise MediaWorkflowError("PLAN_STALE", "分享替换目录已变化")
        if not callable(getattr(self.drive, "delete", None)):
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前网盘无法移除被替换的旧版本")
        occupied = await find_named(self.drive, binding, parent, name)
        if occupied and occupied.file_id not in {old["file_id"] for old in replacement["old_files"]}:
            raise MediaWorkflowError("PATH_CONFLICT", "正式文件名已被计划外文件占用")
        async with self.receipts.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
        await self.replacements._verify_replacement_sources(key, replacement)

    async def _replace_old(self, claim, key, replacement, current):
        for index, artifact in enumerate(replacement["artifacts"]):
            await verify_source(self.drive, current)
            await self.replacements.writer.remove(
                claim, artifact["profile"], artifact["file_id"], artifact["before"], f"{key}:strm:{index}", self.replacements.grants
            )
        for old in replacement["old_files"]:
            await verify_source(self.drive, current)
            await self.replacements._remove_replaced(claim, f"{key}:old:{old['file_id']}", old, None)

    async def reconcile_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        claim = execution.claim
        adapter = Pan115ReceiveAdapter(self.drive, self.jobs, self.receipts, self.workbench.secrets, claim)
        rows = await self.receipts.db.fetchall(
            """SELECT operation_key,kind,intent_json FROM mw_operation_receipts
               WHERE job_id=? AND state IN ('dispatched','unknown') ORDER BY updated_at_ms""",
            (claim.job_id,),
        )
        unresolved = False
        for row in rows:
            intent = json.loads(row["intent_json"])
            try:
                unresolved |= await self._reconcile_receipt(claim, adapter, row, intent)
            except MediaWorkflowError as exc:
                if exc.code in _FENCE:
                    raise
                unresolved = True
        async with self.receipts.db.transaction() as tx:
            current = await self.jobs.assert_fence(tx, claim)
        if unresolved or await self.jobs.has_unresolved(claim):
            max_wait = 24 * 60 * 60 * 1000
            oldest = await self.receipts.db.fetchone("SELECT created_at_ms AS stamp FROM mw_jobs WHERE job_id=?", (claim.job_id,))
            now = self.jobs.clock()
            if oldest["stamp"] is not None and now - oldest["stamp"] >= max_wait:
                return JobOutcome("waiting_review", code=_UNKNOWN)
            return JobOutcome("reconciling", available_at_ms=now + 30_000, code=_UNKNOWN)
        if current["cancel_requested_at_ms"] is not None:
            return JobOutcome("cancelled")
        if (execution.job.get("error") or {}).get("code") == "TASK_TIMEOUT":
            return JobOutcome("failed", code="TASK_TIMEOUT")
        return JobOutcome("queued", available_at_ms=self.jobs.clock())

    async def _reconcile_receipt(self, claim: JobClaim, adapter, row, intent: dict) -> bool:
        """Read back one dispatched or unknown receipt; True means it is still unresolved."""
        kind = row["kind"]
        if kind == "staging.mkdir":
            await self.staging.ensure(claim, row["operation_key"], intent["binding_id"], intent["parent_id"])
            return False
        if kind == "share.receive":
            return (await adapter.reconcile(row["operation_key"])).state == "unknown"
        if kind in {"share.destination.mkdir", "share.destination.move", "share.destination.rename"}:
            await self._check_mutation(claim, row["operation_key"], intent)
            return False
        if kind == "organization.replace_old":
            return not await self.replacements._confirm_replacement_remove(claim, row["operation_key"], intent)
        if kind == "remove_strm" and self.replacements.writer:
            await self.replacements.writer.reconcile(claim)
            return False
        return True
