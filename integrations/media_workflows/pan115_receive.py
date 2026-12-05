"""One claim-bound, durable native 115 share receive operation."""

import asyncio
import hashlib
import json
from typing import Protocol

from domain.media_workflows.acquisition import TransferReceipt, TransferRequest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.cloud_pacing import transfer_wait_seconds
from services.media_workflows.config import MediaConfig
from services.media_workflows.library.planner import cloud_identity, name_key
from services.media_workflows.library.verification import classify_receive_observation, directory_entries
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore

_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"


class ReceivingDrive(MediaDrivePort, Protocol):
    async def receive_share_file(self, binding_id: str, share_code: str, receive_code: str | None, source_file_id: str, parent_id: str) -> None: ...


def _receive_intent(request: TransferRequest) -> dict:
    """Validate the requested share file and build the durable receive intent."""
    leaf = request.candidate
    source_id, name = leaf.source_ref.get("file_id"), leaf.source_ref.get("name")
    if leaf.provider_id not in {"pan115", "quark", "uc", "cloud189"} or not source_id or not name or not leaf.secret_ref or request.target_parent_id == "0":
        raise MediaWorkflowError("VALIDATION_ERROR", "分享接收需要确切文件身份、凭据和受管非根暂存目录")
    intent = {
        "binding_id": request.target_binding_id,
        "target_parent_id": request.target_parent_id,
        "owner_key": request.owner_key,
        "source_file_id": source_id,
        "entry_key": leaf.candidate_id,
        "name": name,
        "expected_size": leaf.expected_size,
        "expected_sha1": leaf.expected_sha1,
        "secret_ref": leaf.secret_ref,
    }
    if leaf.provider_id != "pan115":
        intent.update(provider=leaf.provider_id, source_parent_id=leaf.source_ref["parent_id"])
    return intent


class Pan115ReceiveAdapter:
    def __init__(self, drive: ReceivingDrive, jobs: JobStore, receipts: ReceiptStore, secrets: SecretsStore, claim: JobClaim, *, sleep=asyncio.sleep) -> None:
        self.drive = drive
        self.jobs = jobs
        self.receipts = receipts
        self.secrets = secrets
        self.claim = claim
        self.sleep = sleep

    async def _share_credential(self, request: TransferRequest) -> dict:
        leaf = request.candidate
        credential = await self.secrets.get(leaf.secret_ref, purpose="share_access", owner_ref=request.owner_key, now_ms=self.jobs.clock())
        if not credential.get("share_code"):
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "115 分享凭据缺失")
        if credential.get("provider", "pan115") != leaf.provider_id or credential.get("binding_id", request.target_binding_id) != request.target_binding_id:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "分享凭据不属于本次转存账号")
        return credential

    async def ensure_submitted(self, request: TransferRequest) -> TransferReceipt:
        leaf = request.candidate
        intent = _receive_intent(request)
        source_id = intent["source_file_id"]
        key = request.operation_key
        existing = await self.receipts.get(key)
        if existing is not None and (existing["job_id"] != self.claim.job_id or existing["kind"] != "share.receive" or existing["intent"] != intent):
            raise MediaWorkflowError("IDEMPOTENCY_CONFLICT", "115 接收操作与原意图不一致")
        if existing is not None and existing["state"] != "prepared":
            return await self.reconcile(key)
        await self._check_stage(intent)
        credential = await self._share_credential(request)
        digest = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        step = "receive_" + hashlib.sha256(key.encode()).hexdigest()[:24]
        async with self.receipts.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, self.claim, for_dispatch=True)
            if job["owner_key"] != request.owner_key:
                raise MediaWorkflowError("NOT_FOUND", "115 接收不属于当前任务授权库")
            await self.jobs.checkpoint_in(tx, self.claim, step, {"state": "running"})
            await self.receipts.prepare_in(tx, key, self.claim.job_id, step, "share.receive", intent, digest)
        await self.receipts.mark_dispatched(self.claim, key)
        try:
            if leaf.provider_id == "pan115":
                await self.drive.receive_share_file(
                    request.target_binding_id, credential["share_code"], credential.get("receive_code"), source_id, request.target_parent_id
                )
            else:
                await self.drive.automation_receive(request.target_binding_id, credential, source_id, intent["source_parent_id"], request.target_parent_id)
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            if exc.code in {"SHARE_ACCESS_REJECTED", "TARGET_SPACE_LOW", "NOT_FOUND"}:
                await self.receipts.reject(self.claim, key, exc.code)
                return TransferReceipt(key, "failed", None, None, exc.code)
        except OSError:
            pass
        else:
            async with self.receipts.db.transaction() as tx:
                job = await self.jobs.assert_fence(tx, self.claim)
                raw = await tx.fetchone("SELECT payload_json FROM mw_config_versions WHERE revision=?", (job["config_revision"],))
                config = MediaConfig.model_validate_json(raw[0])
                grace = transfer_wait_seconds(config.pan115, leaf.provider_id, 1)
                await self.jobs.checkpoint_in(tx, self.claim, step, {"state": "running", "verify_after_ms": self.jobs.clock() + round(grace * 1000)})
        return await self.reconcile(key)

    async def _check_stage(self, intent: dict) -> None:
        row = await self.receipts.db.fetchone(
            """SELECT receipt_json FROM mw_operation_receipts WHERE job_id=? AND binding_id=? AND kind='staging.mkdir'
               AND state='confirmed' AND json_extract(receipt_json,'$.file_id')=?""",
            (self.claim.job_id, intent["binding_id"], intent["target_parent_id"]),
        )
        if row is None:
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "丢失受管接收暂存目录归属证据")
        expected = json.loads(row["receipt_json"])
        actual = await self.drive.stat(intent["binding_id"], intent["target_parent_id"])
        if not actual.is_dir or (actual.binding_id, actual.file_id, actual.parent_id, actual.name) != (
            expected["binding_id"],
            expected["file_id"],
            expected["parent_id"],
            expected["name"],
        ):
            raise MediaWorkflowError("STAGING_OWNERSHIP_UNPROVEN", "115 接收暂存目录身份已变化")
        async for _ in directory_entries(self.drive, intent["binding_id"], actual.file_id):
            raise MediaWorkflowError("PATH_CONFLICT", "115 接收暂存目录已有未归属内容")

    async def reconcile(self, operation_key: str) -> TransferReceipt:
        entry = await self.receipts.get(operation_key)
        if entry is None or entry["job_id"] != self.claim.job_id or entry["kind"] != "share.receive":
            raise MediaWorkflowError("NOT_FOUND", "没有找到当前任务的 115 接收意图")
        state = entry["state"]
        if state == "confirmed":
            return TransferReceipt(operation_key, "verified", None, CloudEntry(**entry["receipt"]["entry"], pickcode=None, modified_at_ms=None), None)
        if state in {"prepared", "rejected"}:
            code = (entry["receipt"] or {}).get("error_code") or "SHARE_RECEIVE_NOT_DISPATCHED"
            return TransferReceipt(operation_key, "failed", None, None, code)
        intent = entry["intent"]
        binding, parent = intent["binding_id"], intent["target_parent_id"]
        for attempt in range(2):
            try:
                listed = [
                    candidate async for candidate in directory_entries(self.drive, binding, parent) if name_key(candidate.name) == name_key(intent["name"])
                ]
                matches = ()
                if len(listed) == 1:
                    observed = await self.drive.stat(binding, listed[0].file_id)
                    if (observed.binding_id, observed.file_id, observed.parent_id, observed.name) == (binding, listed[0].file_id, parent, intent["name"]):
                        matches = (observed,)
            except (MediaWorkflowError, OSError):
                matches = ()
            verdict = classify_receive_observation(
                dispatched=True, matches=matches, expected_size=intent["expected_size"], expected_sha1=intent["expected_sha1"]
            )
            if verdict == "verified":
                target = matches[0]
                await self.receipts.confirm(self.claim, operation_key, {"entry": cloud_identity(target)})
                return TransferReceipt(operation_key, "verified", None, target, None)
            step = await self.receipts.db.fetchone(
                "SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?", (self.claim.job_id, entry["step_key"])
            )
            deadline = json.loads(step[0]).get("verify_after_ms", 0) if step else 0
            if attempt or deadline <= self.jobs.clock():
                break
            await self.sleep((deadline - self.jobs.clock()) / 1000)
        await self.receipts.mark_unknown(self.claim, operation_key, _UNKNOWN)
        return TransferReceipt(operation_key, "unknown", None, None, _UNKNOWN)

    async def request_cancel(self, operation_key: str) -> TransferReceipt:
        return await self.reconcile(operation_key)
