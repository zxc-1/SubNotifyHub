"""Durable staging ownership with read-only recovery of uncertain directory creation."""

import hashlib
import json

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.library.planner import cloud_identity, name_key
from services.media_workflows.library.verification import directory_entries
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore


class StagingService:
    def __init__(self, drive: MediaDrivePort, jobs: JobStore, receipts: ReceiptStore) -> None:
        self.drive = drive
        self.jobs = jobs
        self.receipts = receipts

    async def ensure(self, claim: JobClaim, operation_key: str, binding_id: str, parent_id: str) -> CloudEntry:
        name = "_mw_staging_" + hashlib.sha256(operation_key.encode()).hexdigest()[:24]
        intent = {"binding_id": binding_id, "parent_id": parent_id, "name": name}
        receipt = await self.receipts.get(operation_key)
        if receipt is not None and (receipt["job_id"] != claim.job_id or receipt["intent"] != intent or receipt["kind"] != "staging.mkdir"):
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 暂存操作身份与当前任务不一致")
        if receipt is not None and receipt["state"] == "confirmed":
            return await self._stat(intent, receipt["receipt"]["file_id"])
        if receipt is None or receipt["state"] == "prepared":
            parent = await self.drive.stat(binding_id, parent_id)
            if (parent.binding_id, parent.file_id, parent.is_dir) != (binding_id, parent_id, True):
                raise MediaWorkflowError("VALIDATION_ERROR", "暂存父目录与目标绑定不一致")
            if await self._matches(intent):
                raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "同名 115 暂存目录缺少任务归属")
            step = "staging_" + hashlib.sha256(operation_key.encode()).hexdigest()[:24]
            digest = hashlib.sha256(json.dumps(intent, sort_keys=True).encode()).hexdigest()
            async with self.receipts.db.transaction() as tx:
                await self.jobs.checkpoint_in(tx, claim, step, {"state": "running"})
                await self.receipts.prepare_in(tx, operation_key, claim.job_id, step, "staging.mkdir", intent, digest)
            await self.receipts.mark_dispatched(claim, operation_key)
            try:
                await self.drive.mkdir(binding_id, parent_id, name, operation_key)
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
            except OSError:
                pass
        elif receipt["state"] not in {"dispatched", "unknown"}:
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 暂存创建已被拒绝")

        try:
            matches = await self._matches(intent)
            candidate = await self._stat(intent, matches[0].file_id) if len(matches) == 1 else None
        except (MediaWorkflowError, OSError):
            candidate = None
        if candidate is None:
            await self.receipts.mark_unknown(claim, operation_key, "OPERATION_OUTCOME_UNKNOWN")
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "115 暂存目录结果尚待核验", retryable=True)
        await self.receipts.confirm(claim, operation_key, cloud_identity(candidate))
        return candidate

    async def _matches(self, intent: dict) -> list[CloudEntry]:
        return [
            entry
            async for entry in directory_entries(self.drive, intent["binding_id"], intent["parent_id"])
            if name_key(entry.name) == name_key(intent["name"])
        ]

    async def confirmed_directory(self, operation_key: str, binding_id: str, parent_id: str) -> CloudEntry:
        receipt = await self.receipts.get(operation_key)
        if (
            not receipt
            or receipt["kind"] != "staging.mkdir"
            or receipt["state"] != "confirmed"
            or (receipt["intent"]["binding_id"], receipt["intent"]["parent_id"]) != (binding_id, parent_id)
        ):
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "缺少目标账号及目录的暂存创建回执")
        return await self._stat(receipt["intent"], receipt["receipt"]["file_id"])

    async def _stat(self, intent: dict, file_id: str) -> CloudEntry:
        entry = await self.drive.stat(intent["binding_id"], file_id)
        if (entry.binding_id, entry.file_id, entry.parent_id, entry.name, entry.is_dir) != (
            intent["binding_id"],
            file_id,
            intent["parent_id"],
            intent["name"],
            True,
        ):
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 暂存目录的归属或位置已变化")
        return entry

    async def remove_empty(self, claim: JobClaim, operation_key: str) -> bool:
        receipt = await self.receipts.get(operation_key)
        if not receipt or receipt["kind"] != "staging.mkdir" or receipt["state"] != "confirmed" or receipt["job_id"] != claim.job_id:
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "缺少已确认的 115 暂存目录归属")
        try:
            entry = await self._stat(receipt["intent"], receipt["receipt"]["file_id"])
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                return True
            raise
        if [item async for item in directory_entries(self.drive, entry.binding_id, entry.file_id)]:
            return False
        async with self.receipts.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
        await self.drive.remove_empty_dir(entry.binding_id, entry.file_id, operation_key)
        return True
