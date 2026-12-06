"""Freeze account-scoped directory changes and execute them with durable receipts."""

import hashlib
import json
from dataclasses import asdict
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext, JobCommand
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.db import SqlTransaction
from services.media_workflows.directory_action_models import MAX_TREE_ENTRIES, ConfirmDirectoryPreview, DirectoryPreviewRequest
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.footprints import BUSY_WAIT_MS, Footprint, UnreadablePaths, blocking_operation_in, directory_action_keys, plan_keys
from services.media_workflows.library.planner import cloud_identity, name_key
from services.media_workflows.library.verification import directory_entries
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.library import LibraryStore
from services.media_workflows.stores.receipts import ReceiptStore

KIND = "directory.action"
_PREVIEW_TTL_MS = 15 * 60_000
_FENCE_ERRORS = {"LEASE_LOST", "TASK_TIMEOUT"}
_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
# Organization and manual directory operations share a binding-level dispatch reservation.
_BINDING_STEP = "organization_binding"


def _digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def _identity(entry: CloudEntry) -> dict:
    return {**cloud_identity(entry), "modified_at_ms": entry.modified_at_ms}


def _tree_contents(entries: list[dict]) -> dict:
    paths = {entries[0]["file_id"]: ()}
    contents = {}
    for entry in entries:
        path = paths.get(entry["file_id"])
        if path is None:
            path = (*paths[entry["parent_id"]], entry["name"])
            paths[entry["file_id"]] = path
        if path in contents:
            raise MediaWorkflowError("PATH_CONFLICT", "复制目录树包含无法区分的同名条目")
        contents[path] = (True,) if entry["is_dir"] else (False, entry["size"], (entry["sha1"] or "").casefold())
    return contents


class DirectoryActions:
    def __init__(self, library: LibraryStore, jobs: JobStore, receipts: ReceiptStore, requests: IdempotencyStore, drive: MediaDrivePort):
        self.library = library
        self.jobs = jobs
        self.receipts = receipts
        self.requests = requests
        self.drive = drive
        self.db = library.db

    async def preview(self, context: CommandContext, key: str, body: DirectoryPreviewRequest) -> tuple[int, dict]:
        request = body.model_dump(exclude_none=True)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            binding = await self.library.binding(body.binding_id, tx=tx)
            if binding.state != "verified":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请先验证该网盘账号")
            config = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
            job = await self.jobs.create_in(tx, JobCommand(KIND, body.binding_id, uuid4().hex, {"preview": request}, config[0], LIBRARY_OWNER, context))
            return 202, asdict(job)

        return await self.requests.execute(context.actor_key, "directory.preview", key, request, command)

    async def _saved_preview(self, tx: SqlTransaction, context: CommandContext, job_id: str) -> tuple[dict, int, int]:
        row = await tx.fetchone(
            """SELECT state,revision,result_json,config_revision FROM mw_jobs
               WHERE job_id=? AND kind=? AND owner_key=? AND actor_key=? AND json_type(input_json,'$.preview')='object'""",
            (job_id, KIND, LIBRARY_OWNER, context.actor_key),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "找不到该目录操作预览")
        if row["state"] != "succeeded":
            raise MediaWorkflowError("PLAN_NOT_READY", "目录操作预览尚未成功完成")
        return json.loads(row["result_json"]), row["revision"], row["config_revision"]

    async def get_preview(self, context: CommandContext, job_id: str) -> dict:
        async with self.db.transaction() as tx:
            plan, revision, _ = await self._saved_preview(tx, context, job_id)
            return {"preview_job_id": job_id, "revision": revision, **plan}

    async def confirm(self, context: CommandContext, key: str, job_id: str, body: ConfirmDirectoryPreview) -> tuple[int, dict]:
        request = {"preview_job_id": job_id, **body.model_dump()}

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            plan, revision, config_revision = await self._saved_preview(tx, context, job_id)
            if revision != body.expected_revision or plan["digest"] != body.digest:
                raise MediaWorkflowError("REVISION_CONFLICT", "目录操作预览已修改，请重新检查")
            if self.jobs.clock() >= plan["expires_at_ms"]:
                raise MediaWorkflowError("PLAN_STALE", "目录操作预览已过期")
            command = JobCommand(
                KIND, plan["binding_id"], f"confirm:{job_id}", {"plan": plan, "preview_job_id": job_id}, config_revision, LIBRARY_OWNER, context
            )
            return 202, asdict(await self.jobs.create_in(tx, command))

        return await self.requests.execute(context.actor_key, "directory.confirm", key, request, command)

    async def handle(self, execution: JobExecution) -> JobOutcome:
        payload = execution.job["input"]
        if "preview" in payload:
            return JobOutcome("succeeded", await self._build(DirectoryPreviewRequest.model_validate(payload["preview"])))
        plan = payload["plan"]
        if (busy := await self._reserve(execution, plan)) is not None:
            return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + BUSY_WAIT_MS[busy], code=busy)
        await self._verify_binding(plan["binding_id"])
        return await self._execute(execution, plan)

    async def _verify_binding(self, binding_id: str) -> None:
        binding = await self.library.binding(binding_id)
        if binding.state == "identity_changed":
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘账号与冻结的绑定身份不符")
        if binding.state != "verified":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "请先验证该网盘账号")
        principal = await self.drive.verify_binding(binding_id)
        if principal != binding.principal_digest:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘账号与绑定身份不符")

    async def _stat(self, binding: str, file_id: str) -> CloudEntry:
        actual = await self.drive.stat(binding, file_id)
        if (actual.binding_id, actual.file_id) != (binding, file_id):
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "网盘返回的文件身份与请求不符")
        return actual

    async def _children(self, binding: str, parent: str) -> list[CloudEntry]:
        entries = []
        async for entry in directory_entries(self.drive, binding, parent):
            if len(entries) >= MAX_TREE_ENTRIES or entry.file_id == parent:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "网盘目录超过操作核验范围或存在异常层级")
            entries.append(entry)
        return entries

    async def _tree(self, root: CloudEntry) -> list[CloudEntry]:
        result = []
        pending = [root]
        seen = set()
        while pending:
            entry = pending.pop()
            if entry.file_id in seen or len(seen) >= MAX_TREE_ENTRIES:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "网盘目录树存在重复条目或超出操作核验范围")
            seen.add(entry.file_id)
            actual = await self._stat(entry.binding_id, entry.file_id)
            if _identity(actual) != _identity(entry):
                raise MediaWorkflowError("PLAN_STALE", "网盘目录树在核验时已变化")
            result.append(actual)
            if actual.is_dir:
                children = await self._children(actual.binding_id, actual.file_id)
                pending.extend(sorted(children, key=lambda child: child.file_id, reverse=True))
        return result

    async def _delete_actions(self, binding: str, selected: list[str], *, recursive: bool) -> list[dict]:
        entries = {}
        for file_id in selected:
            if file_id in entries:
                continue
            root = await self._stat(binding, file_id)
            if root.parent_id == root.file_id:
                raise MediaWorkflowError("VALIDATION_ERROR", "不能删除网盘根目录")
            if root.is_dir and not recursive and await self._children(binding, file_id):
                raise MediaWorkflowError("VALIDATION_ERROR", "非空目录需要明确选择递归删除")
            for entry in await self._tree(root) if recursive and root.is_dir else (root,):
                entries[entry.file_id] = entry
                if len(entries) > MAX_TREE_ENTRIES:
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "删除范围超过目录树核验上限")
        # Reverse a traversal of the combined selection so overlapping selections still run children first.
        children = {}
        roots = []
        for entry in entries.values():
            if entry.parent_id in entries:
                children.setdefault(entry.parent_id, []).append(entry)
            else:
                roots.append(entry)
        ordered = []
        while roots:
            entry = roots.pop()
            ordered.append(entry)
            roots.extend(children.get(entry.file_id, ()))
        if len(ordered) != len(entries):
            raise MediaWorkflowError("SCAN_INCOMPLETE", "网盘目录树存在循环")
        return [{"before": _identity(entry), "after": None} for entry in reversed(ordered)]

    async def _build(self, body: DirectoryPreviewRequest) -> dict:
        binding, operation = body.binding_id, body.operation
        await self._verify_binding(binding)
        target = None
        source_tree = []
        if operation == "delete":
            actions = await self._delete_actions(binding, body.file_ids, recursive=body.recursive)
        else:
            source = await self._stat(binding, body.file_ids[0]) if body.file_ids else None
            if source is not None and source.parent_id == source.file_id:
                raise MediaWorkflowError("VALIDATION_ERROR", "不能修改网盘根目录")
            if operation == "copy" and source.is_dir:
                source_tree = [_identity(entry) for entry in await self._tree(source)]
                _tree_contents(source_tree)
            parent_id = source.parent_id if operation == "rename" and source is not None else body.target_parent_id
            assert parent_id is not None
            target = await self._target(binding, parent_id, source.file_id if source and operation in {"move", "copy"} else None)
            name = body.name if body.name is not None else source.name
            after = {
                "binding_id": binding,
                "file_id": source.file_id if source and operation != "copy" else None,
                "parent_id": parent_id,
                "name": name,
                "is_dir": source.is_dir if source else True,
                "size": source.size if source else 0,
                "sha1": source.sha1 if source else None,
            }
            await self._check_name(after, source if operation == "rename" else None)
            if source is not None and (parent_id, name) == (source.parent_id, source.name):
                raise MediaWorkflowError("VALIDATION_ERROR", "目标位置与名称没有变化")
            actions = [{"before": _identity(source) if source else None, "after": after}]
        plan = {
            "operation": operation,
            "binding_id": binding,
            "actions": actions,
            "selection": body.file_ids,
            "recursive": body.recursive,
            "target": _identity(target) if target else None,
            "source_tree": source_tree,
            "expires_at_ms": self.jobs.clock() + _PREVIEW_TTL_MS,
        }
        return {**plan, "digest": _digest(plan)}

    async def _target(self, binding: str, parent_id: str, source_id: str | None) -> CloudEntry:
        destination = await self._stat(binding, parent_id)
        current = destination
        seen = set()
        while True:
            if current.file_id == source_id:
                raise MediaWorkflowError("VALIDATION_ERROR", "不能将条目移动或复制到自身或子目录")
            if not current.is_dir or current.file_id in seen or len(seen) >= 128:
                raise MediaWorkflowError("VALIDATION_ERROR", "网盘目标目录层级无法确认")
            if source_id is None or current.parent_id == current.file_id:
                return destination
            seen.add(current.file_id)
            current = await self._stat(binding, current.parent_id)

    async def _check_name(self, after: dict, rename_source: CloudEntry | None = None) -> None:
        siblings = await self._children(after["binding_id"], after["parent_id"])
        if any(name_key(entry.name) == name_key(after["name"]) and (rename_source is None or entry.file_id != rename_source.file_id) for entry in siblings):
            raise MediaWorkflowError("PATH_CONFLICT", "目标目录已存在同名条目")

    @staticmethod
    def _plan_keys(plan: dict) -> Footprint | None:
        try:
            return plan_keys(directory_action_keys(plan["operation"], item["before"], item["after"], plan["source_tree"]) for item in plan["actions"])
        except UnreadablePaths:
            return None

    async def _reserve(self, execution: JobExecution, plan: dict) -> str | None:
        """Hold the account for this plan; otherwise the code of what holds it back."""
        claim, binding = execution.claim, plan["binding_id"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            busy = await tx.fetchone(
                """SELECT 1 FROM mw_job_steps s JOIN mw_jobs j ON j.job_id=s.job_id
                   WHERE s.step_key=? AND json_extract(s.checkpoint_json,'$.binding_id')=?
                     AND j.state IN ('running','reconciling','cancel_requested') AND j.lease_until_ms>? AND j.job_id<>? LIMIT 1""",
                (_BINDING_STEP, binding, self.jobs.clock(), claim.job_id),
            )
            if busy is not None:
                return "BINDING_BUSY"
            if await blocking_operation_in(tx, binding, claim.job_id, self._plan_keys(plan)) is not None:
                return "CLOUD_PATH_BUSY"
            await self.jobs.checkpoint_in(tx, claim, _BINDING_STEP, {"binding_id": binding})
        return None

    async def _preflight(self, plan: dict, action: dict, confirmed: list[dict]) -> None:
        before, after = action["before"], action["after"]
        operation, binding = plan["operation"], plan["binding_id"]
        source = None
        if before is not None:
            source = await self._stat(binding, before["file_id"])
            expected = before
            if source.is_dir and any(item.get("deleted", {}).get("parent_id") == source.file_id for item in confirmed):
                expected = {**before, "modified_at_ms": source.modified_at_ms}
            if _identity(source) != expected:
                raise MediaWorkflowError("PLAN_STALE", "源条目的身份、内容或位置已变化")
        if operation == "delete":
            if source.is_dir and await self._children(binding, source.file_id):
                raise MediaWorkflowError("PLAN_STALE", "待删除目录出现预览清单外的条目")
            return
        if plan["source_tree"] and [_identity(entry) for entry in await self._tree(source)] != plan["source_tree"]:
            raise MediaWorkflowError("PLAN_STALE", "待复制目录树已变化，请重新预览")
        target = await self._target(binding, after["parent_id"], source.file_id if source and operation in {"move", "copy"} else None)
        if (target.name, target.parent_id) != (plan["target"]["name"], plan["target"]["parent_id"]):
            raise MediaWorkflowError("PLAN_STALE", "目标目录的名称或位置已变化")
        await self._check_name(after, source if operation == "rename" else None)

    async def _execute(self, execution: JobExecution, plan: dict) -> JobOutcome:
        result = {"preview_job_id": execution.job["input"]["preview_job_id"], "operation": plan["operation"], "confirmed": []}
        if plan["operation"] == "delete":
            await self._check_delete_plan(execution.claim, plan)
        for index, action in enumerate(plan["actions"]):
            if (stopped := await self._run_action(execution, plan, index, action, result)) is not None:
                return stopped
        return JobOutcome("succeeded", result)

    async def _check_delete_plan(self, claim, plan: dict) -> None:
        existing = await self.db.fetchone("SELECT 1 FROM mw_operation_receipts WHERE job_id=? AND state<>'prepared' LIMIT 1", (claim.job_id,))
        if existing is None:
            live = await self._delete_actions(plan["binding_id"], plan["selection"], recursive=plan["recursive"])
            if live != plan["actions"]:
                raise MediaWorkflowError("PLAN_STALE", "待删除目录树已变化，请重新预览")

    async def _run_action(self, execution: JobExecution, plan: dict, index: int, action: dict, result: dict) -> JobOutcome | None:
        """Apply one planned entry; an outcome stops the plan, None moves on to the next entry."""
        claim, confirmed = execution.claim, result["confirmed"]
        step = f"entry:{index}"
        key = f"{claim.job_id}:{step}"
        receipt = await self.receipts.get(key)
        if receipt and receipt["state"] == "confirmed":
            confirmed.append(receipt["receipt"])
            return None
        if receipt and receipt["state"] in {"dispatched", "unknown"}:
            return JobOutcome("reconciling", result, code=_UNKNOWN)
        if receipt and receipt["state"] == "rejected":
            return JobOutcome("partial_success" if confirmed else "failed", result, code=receipt["receipt"]["error_code"])
        try:
            await self._preflight(plan, action, confirmed)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            return JobOutcome("partial_success" if confirmed else "failed", result, code=exc.code)
        intent = {"binding_id": plan["binding_id"], "operation": plan["operation"], "source_tree": plan["source_tree"], **action}
        async with self.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, claim, step, {"state": "running"})
            await self.receipts.prepare_in(tx, key, claim.job_id, step, plan["operation"], intent, _digest(intent))
        await self.receipts.mark_dispatched(claim, key)
        if (rejected := await self._send(claim, intent, key, result)) is not None:
            return rejected
        observed = await self._reconcile(execution, key, intent)
        if observed is None:
            return JobOutcome("reconciling", result, code=_UNKNOWN)
        confirmed.append(observed)
        await self.jobs.checkpoint(claim, step, {"state": "confirmed", "processed": 1, "total": 1})
        return None

    async def _send(self, claim, intent: dict, key: str, result: dict) -> JobOutcome | None:
        try:
            await self._dispatch(intent, key)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            if exc.code in {"ACTION_NOT_SUPPORTED", "VALIDATION_ERROR"}:
                await self.receipts.reject(claim, key, exc.code)
                return JobOutcome("partial_success" if result["confirmed"] else "failed", result, code=exc.code)
        except (OSError, TimeoutError):
            pass  # The write may still have landed; the caller reads the drive back to learn the outcome.
        return None

    async def _dispatch(self, intent: dict, key: str) -> None:
        operation, binding, before, after = (intent[field] for field in ("operation", "binding_id", "before", "after"))
        if operation == "mkdir":
            await self.drive.mkdir(binding, after["parent_id"], after["name"], key)
        elif operation == "rename":
            await self.drive.rename(binding, before["file_id"], after["name"], key)
        elif operation == "move":
            await self.drive.move(binding, before["file_id"], after["parent_id"], key)
        elif operation == "copy":
            await self.drive.copy(binding, before["file_id"], after["parent_id"], key)
        else:
            delete = getattr(self.drive, "delete", None)
            if delete is None:
                raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "该网盘暂不支持此删除操作")
            await delete(binding, before["file_id"], key)

    async def _observed(self, intent: dict) -> tuple[dict, CloudEntry | None] | None:
        operation, binding, before, after = (intent[field] for field in ("operation", "binding_id", "before", "after"))
        if operation == "delete":
            try:
                await self._stat(binding, before["file_id"])
            except MediaWorkflowError as exc:
                if exc.code != "NOT_FOUND":
                    raise
                siblings = await self._children(binding, before["parent_id"])
                if not any(entry.file_id == before["file_id"] for entry in siblings):
                    return {"deleted": before}, None
            return None
        candidates = [entry for entry in await self._children(binding, after["parent_id"]) if name_key(entry.name) == name_key(after["name"])]
        if len(candidates) != 1:
            return None
        current = await self._stat(binding, candidates[0].file_id)
        if (current.name, current.parent_id, current.is_dir) != (after["name"], after["parent_id"], after["is_dir"]):
            return None
        if after["file_id"] is not None and current.file_id != after["file_id"]:
            return None
        if operation == "copy" and (current.file_id == before["file_id"] or _identity(await self._stat(binding, before["file_id"])) != before):
            return None
        if intent["source_tree"]:
            actual_tree = [_identity(entry) for entry in await self._tree(current)]
            if _tree_contents(actual_tree) != _tree_contents(intent["source_tree"]):
                return None
        if not current.is_dir and (current.size != after["size"] or after["sha1"] and current.sha1 != after["sha1"]):
            return None
        return {"entry": _identity(current)}, current

    async def _reconcile(self, execution: JobExecution, operation_key: str, intent: dict) -> dict | None:
        claim = execution.claim
        try:
            await self._verify_binding(intent["binding_id"])
            observed = await self._observed(intent)
        except (MediaWorkflowError, OSError):
            observed = None
        if observed is None:
            await self.receipts.mark_unknown(claim, operation_key, _UNKNOWN)
            return None
        value, entry = observed
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            if entry is None:
                await tx.execute(
                    "UPDATE mw_cloud_files SET state='missing',verified_at_ms=? WHERE binding_id=? AND file_id=?",
                    (self.jobs.clock(), intent["binding_id"], intent["before"]["file_id"]),
                )
            else:
                await tx.execute(
                    """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
                       VALUES (?,?,?,?,?,?,?,?,?,?,'present')
                       ON CONFLICT(binding_id,file_id) DO UPDATE SET parent_id=excluded.parent_id,name=excluded.name,is_dir=excluded.is_dir,
                       size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,modified_at_ms=excluded.modified_at_ms,
                       verified_at_ms=excluded.verified_at_ms,state='present'""",
                    (
                        entry.binding_id,
                        entry.file_id,
                        entry.parent_id,
                        entry.name,
                        entry.is_dir,
                        entry.size,
                        entry.sha1,
                        entry.pickcode,
                        entry.modified_at_ms,
                        self.jobs.clock(),
                    ),
                )
        await self.receipts.confirm(claim, operation_key, value)
        return value

    async def control(self, execution: JobExecution) -> JobOutcome:
        rows = await self.db.fetchall(
            "SELECT operation_key,state,intent_json,receipt_json FROM mw_operation_receipts WHERE job_id=? ORDER BY step_key",
            (execution.claim.job_id,),
        )
        confirmed = []
        for row in rows:
            if row["state"] == "confirmed":
                confirmed.append(json.loads(row["receipt_json"]))
            if row["state"] in {"dispatched", "unknown"}:
                observation = await self._reconcile(execution, row["operation_key"], json.loads(row["intent_json"]))
                if observation is None:
                    return JobOutcome("waiting_review", code=_UNKNOWN)
                confirmed.append(observation)
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim)
            cancelled = job["cancel_requested_at_ms"] is not None
        if cancelled:
            return JobOutcome("cancelled", {"confirmed": confirmed})
        payload = execution.job["input"]
        plan = payload["plan"]
        result = {"preview_job_id": payload["preview_job_id"], "operation": plan["operation"], "confirmed": confirmed}
        if len(confirmed) == len(plan["actions"]):
            return JobOutcome("succeeded", result)
        if (execution.job["error"] or {}).get("code") == "TASK_TIMEOUT":
            return JobOutcome("partial_success" if confirmed else "failed", result, code="TASK_TIMEOUT")
        return JobOutcome("queued", result)
