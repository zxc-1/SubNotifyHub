"""Receipt-backed temporary names keep refetch replacements recoverable."""

import hashlib
from dataclasses import replace
from pathlib import PurePosixPath

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from services.media_workflows.library.planner import cloud_identity, find_named
from services.media_workflows.stores.subscriptions import json_value


class RefetchRenames:
    def __init__(self, db, jobs, receipts, drive):
        self.db, self.jobs, self.receipts, self.drive = db, jobs, receipts, drive

    @staticmethod
    def temporary_name(name, operation_key):
        path = PurePosixPath(name)
        suffix = hashlib.sha256(operation_key.encode()).hexdigest()[:16]
        return f"{path.stem[:160]}.refetch-{suffix}{path.suffix}"

    async def rename(self, claim, key, before, name):
        receipt = await self.receipts.get(key)
        if receipt:
            if receipt["state"] == "confirmed":
                return CloudEntry(**receipt["receipt"]["entry"])
            if receipt["state"] == "rejected":
                raise MediaWorkflowError(receipt["receipt"]["error_code"], "重找文件重命名已被拒绝")
            intent = receipt["intent"]
        else:
            after = replace(before, name=name)
            intent = {"operation": "rename", "binding_id": before.binding_id, "before": self.identity(before), "after": self.identity(after), "source_tree": []}
        if not receipt or receipt["state"] == "prepared":
            await self.drive.verify_binding(before.binding_id)
            current = await self.drive.stat(before.binding_id, before.file_id)
            if not self.matches(current, intent["before"]):
                raise MediaWorkflowError("PLAN_STALE", "重找文件身份已变化")
            occupied = await find_named(self.drive, before.binding_id, before.parent_id, name)
            if occupied and occupied.file_id != before.file_id:
                raise MediaWorkflowError("PATH_CONFLICT", "重找目标文件名已被占用")
            async with self.db.transaction() as tx:
                await self.jobs.checkpoint_in(tx, claim, key, {"state": "running"})
                await self.receipts.prepare_in(tx, key, claim.job_id, key, "refetch.rename", intent, hashlib.sha256(json_value(intent).encode()).hexdigest())
            await self.receipts.mark_dispatched(claim, key)
            try:
                await self.drive.rename(before.binding_id, before.file_id, name, key)
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                    raise
                if exc.code in {"ACTION_NOT_SUPPORTED", "VALIDATION_ERROR"}:
                    await self.receipts.reject(claim, key, exc.code)
                    raise
            except OSError:
                pass
        return await self.reconcile(claim, key, intent)

    async def reconcile(self, claim, key, intent):
        binding = intent["binding_id"]
        try:
            await self.drive.verify_binding(binding)
            current = await self.drive.stat(binding, intent["after"]["file_id"])
            listed = await find_named(self.drive, binding, intent["after"]["parent_id"], intent["after"]["name"])
            matches = self.matches(current, intent["after"]) and listed is not None and listed.file_id == current.file_id
        except (MediaWorkflowError, OSError):
            matches = False
        if not matches:
            await self.receipts.mark_unknown(claim, key, "OPERATION_OUTCOME_UNKNOWN")
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "重找文件重命名结果等待核验", retryable=True)
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            await tx.execute(
                "UPDATE mw_cloud_files SET name=?,modified_at_ms=?,verified_at_ms=? WHERE binding_id=? AND file_id=?",
                (current.name, current.modified_at_ms, self.jobs.clock(), binding, current.file_id),
            )
        await self.receipts.confirm(claim, key, {"entry": self.identity(current)})
        return current

    @staticmethod
    def identity(entry):
        return {**cloud_identity(entry), "pickcode": entry.pickcode, "modified_at_ms": entry.modified_at_ms}

    @staticmethod
    def matches(entry, expected):
        return all(getattr(entry, field) == expected[field] for field in ("binding_id", "file_id", "parent_id", "name", "is_dir", "size")) and (
            not expected.get("sha1") or (entry.sha1 or "").lower() == expected["sha1"].lower()
        )
