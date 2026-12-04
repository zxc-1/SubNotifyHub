"""Link a confirmed Emby item removal to a previously observed managed artifact."""

import json
from hashlib import sha256
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.emby_deletion_notifications import deletion_notice_in
from services.media_workflows.emby_remote import server_identity, server_item
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.library.planner import cloud_identity
from services.media_workflows.library.verification import directory_entries
from services.media_workflows.strm.generator import cloud_parents

_OWNER = "library:default"
# Removal webhooks wait this long so a library scan that drops several items can be recognised first.
DELETION_WAIT_MS = 3000
_SCAN_INTERVAL_MS = 2000
_WEBHOOK_CODE = "EMBY_DELETE_WEBHOOK"
SCAN_SKIPPED = "EMBY_SCAN_SKIPPED"
_OBSERVATION_FIELDS = ("artifact_id", "artifact_revision", "observation_revision")


def deletion_key(server_id, item_id, managed):
    identity = {"server_id": server_id, "item_id": item_id}
    if managed is not None:
        identity.update({field: managed[field] for field in _OBSERVATION_FIELDS})
    return sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


class EmbyDeletions:
    def __init__(self, servers, jobs, receipts, writer, drive):
        self.servers, self.jobs, self.receipts = servers, jobs, receipts
        self.db, self.writer, self.drive = servers.db, writer, drive

    async def enqueue(self, row, item_id):
        server_id = row["server_id"]
        async with self.db.transaction() as tx:
            current = await self.servers.row(server_id, tx=tx)
            if not current["enabled"] or current["revision"] != row["revision"]:
                return None
            managed = await tx.fetchone(
                "SELECT artifact_id,artifact_revision,observation_revision FROM mw_emby_items WHERE server_id=? AND item_id=?",
                (server_id, item_id),
            )
            key = deletion_key(server_id, item_id, managed)
            actor = "emby:" + server_id
            operation = "emby.delete:" + key
            if managed is not None:
                previous = await tx.fetchone("SELECT job_id FROM mw_jobs WHERE kind='emby.delete' AND dedupe_key=?", (key,))
            else:
                previous = await tx.fetchone(
                    """SELECT job_id FROM mw_job_events WHERE owner_key=? AND level='INFO' AND code=? AND actor_key=? AND operation_key=? LIMIT 1""",
                    (_OWNER, _WEBHOOK_CODE, actor, operation),
                )
            if previous is not None:
                return previous["job_id"]

            now = self.jobs.clock()
            item_key = "emby.item:" + sha256(item_id.encode()).hexdigest()
            recent = await tx.fetchone(
                """SELECT payload_json FROM mw_job_events WHERE owner_key=? AND level='INFO' AND code=? AND actor_key=?
                   AND step_key<>? AND created_at_ms>? AND created_at_ms<=? ORDER BY event_id DESC LIMIT 1""",
                (_OWNER, _WEBHOOK_CODE, actor, item_key, now - _SCAN_INTERVAL_MS, now),
            )
            scope = await tx.fetchone("SELECT active_config_revision,runtime_instance_id FROM mw_runtime_control WHERE singleton=1")
            context = CommandContext(actor, "system", uuid4().hex, uuid4().hex, scope["runtime_instance_id"])
            job_id = None
            if managed is not None:
                subject = dict(managed) | {"server_id": server_id, "server_revision": row["revision"], "item_id": item_id}
                job_id = await self._schedule_in(tx, subject, key, scope["active_config_revision"], context)

            if recent is not None:
                await self._skip_pending_in(tx, actor, now)
                outcome, message = "scan_skipped", "检测到 Emby 扫库删除，已跳过同步"
            elif job_id is None:
                outcome, message = "unmapped", "Emby 删除同步未找到受管映射"
            else:
                outcome, message = "queued", "Emby 删除事件已进入延迟处理"
            event = await self.jobs.events.append_in(
                tx,
                "log.recorded",
                context=context,
                owner_key=_OWNER,
                job_id=job_id,
                operation_key=operation,
                step_key=item_key,
                code=_WEBHOOK_CODE,
                payload={"message": message, "outcome": outcome},
                now_ms=now,
            )
            continued_scan = recent is not None and json.loads(recent["payload_json"])["outcome"] == "scan_skipped"
            if outcome != "queued" and not continued_scan:
                await deletion_notice_in(self.jobs.outbox, tx, event, outcome)
            return job_id

    async def _schedule_in(self, tx, subject, key, config_revision, context):
        proof = await tx.fetchone(
            "SELECT r.intent_json FROM mw_artifacts a JOIN mw_operation_receipts r USING(operation_key) WHERE artifact_id=?",
            (subject["artifact_id"],),
        )
        if proof:
            subject["source_proof"] = json.loads(proof[0]).get("source_identity")
        receipt = await self.jobs.create_in(tx, JobCommand("emby.delete", subject["artifact_id"], key, subject, config_revision, _OWNER, context))
        await tx.execute("UPDATE mw_jobs SET available_at_ms=created_at_ms+? WHERE job_id=?", (DELETION_WAIT_MS, receipt.job_id))
        return receipt.job_id

    async def _skip_pending_in(self, tx, actor, now):
        # Select only unclaimed jobs still in their initial debounce window.
        pending = await tx.fetchall(
            """SELECT * FROM mw_jobs WHERE state='queued' AND lease_owner IS NULL AND kind='emby.delete' AND owner_key=? AND actor_key=?
               AND attempt_no=1 AND available_at_ms>=? AND available_at_ms=created_at_ms+?
               AND NOT EXISTS(SELECT 1 FROM mw_job_attempts a WHERE a.job_id=mw_jobs.job_id AND a.attempt_no=1 AND a.started_at_ms IS NOT NULL)""",
            (_OWNER, actor, now, DELETION_WAIT_MS),
        )
        for row in pending:
            await self.jobs._change_state(tx, row, "cancelled", now, code=SCAN_SKIPPED)

    async def execute(self, execution):
        claim, data = execution.claim, execution.job["input"]
        row = await self.servers.row(data["server_id"])
        if not row["enabled"] or row["revision"] != data["server_revision"]:
            return JobOutcome("failed", code="REVISION_CONFLICT")
        policy = json.loads(row["policy_json"])
        endpoint = self.servers.endpoint()
        if await server_identity(endpoint.url, endpoint.api_key) != row["server_id"]:
            return JobOutcome("failed", code="ACCOUNT_IDENTITY_CHANGED")
        if await server_item(endpoint.url, endpoint.api_key, data["item_id"]) is not None:
            return JobOutcome("failed", code="EMBY_ITEM_PRESENT")
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            current = await self.servers.row(data["server_id"], tx=tx)
            observed = await tx.fetchone("SELECT * FROM mw_emby_items WHERE server_id=? AND item_id=?", (data["server_id"], data["item_id"]))
            if current["revision"] != data["server_revision"] or not self._same_observation(observed, data):
                return JobOutcome("failed", code="PLAN_STALE")
            await tx.execute(
                "UPDATE mw_emby_items SET removed_at_ms=coalesce(removed_at_ms,?) WHERE server_id=? AND item_id=?",
                (self.jobs.clock(), data["server_id"], data["item_id"]),
            )
            if await tx.fetchone("SELECT 1 FROM mw_emby_items WHERE artifact_id=? AND removed_at_ms IS NULL", (data["artifact_id"],)):
                return JobOutcome("succeeded", {"artifact_id": data["artifact_id"], "strm": "shared", "cloud": "shared"})
            artifact = await tx.fetchone(
                """SELECT a.*,p.output_root FROM mw_artifacts a JOIN mw_strm_profiles p USING(profile_id)
                                        WHERE a.artifact_id=?""",
                (data["artifact_id"],),
            )
        strm_key = claim.job_id + ":strm"
        removed = await self.receipts.get(strm_key)
        if not artifact or (not removed and (artifact["state"] != "committed" or artifact["revision"] != data["artifact_revision"])):
            return JobOutcome("failed", code="PLAN_STALE")
        if policy["delete_strm"] and (not removed or removed["state"] != "confirmed"):
            expected = {k: artifact[k] for k in ("artifact_id", "revision", "relative_path", "absolute_path", "content_sha256")}
            await self.writer.remove(claim, artifact, artifact["file_id"], expected, strm_key, self.writer.grants)
        try:
            cloud = await self._delete_cloud(claim, artifact, data.get("source_proof")) if policy["delete_cloud"] else "disabled"
        except MediaWorkflowError as exc:
            receipt = await self.receipts.get(claim.job_id + ":cloud")
            if not receipt or receipt["state"] not in {"dispatched", "unknown"} or exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + 5000, code=exc.code)
        result = {"artifact_id": data["artifact_id"], "strm": "removed" if policy["delete_strm"] else "disabled", "cloud": cloud}
        if cloud == "unknown":
            return JobOutcome("reconciling", result, available_at_ms=self.jobs.clock() + 5000, code="OPERATION_OUTCOME_UNKNOWN")
        return JobOutcome("succeeded", result)

    @staticmethod
    def _same_observation(observed, data):
        return observed is not None and all(observed[key] == data.get(key, 1) for key in _OBSERVATION_FIELDS)

    async def _delete_cloud(self, claim, artifact, source_proof=None, *, allow_dispatch=True):
        binding, file_id = artifact["binding_id"], artifact["file_id"]
        key = claim.job_id + ":cloud"
        receipt = await self.receipts.get(key)
        if receipt and receipt["state"] == "confirmed":
            await self._project_removed(binding, file_id, receipt["updated_at_ms"])
            return "removed"
        if not allow_dispatch and (not receipt or receipt["state"] == "prepared"):
            return "not_started"
        proof = await self._cloud_proof(binding, file_id, receipt, source_proof)
        if proof is None:
            return "unmanaged"
        identity = await self.db.fetchone("SELECT principal_digest FROM mw_bindings WHERE binding_id=? AND state='verified'", (binding,))
        if not identity or await self.drive.verify_binding(binding) != identity[0]:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "云文件所属账号无法核验")
        if not receipt or receipt["state"] == "prepared":
            if await self._shared_elsewhere(artifact):
                return "shared"
            await self._dispatch_cloud_delete(claim, key, binding, file_id, proof, source_proof)
        return await self._read_back_delete(claim, key, binding, file_id, proof)

    async def _cloud_proof(self, binding, file_id, receipt, source_proof):
        """The source identity that proves the file is ours; None for a file this library never managed."""
        # A confirmed managed STRM freezes its observed source identity. Older artifacts
        # can still use independently read-back copy receipts.
        row = await self.db.fetchone(
            """SELECT receipt_json FROM mw_operation_receipts WHERE kind='copy' AND state='confirmed' AND binding_id=?
            AND json_extract(receipt_json,'$.entry.binding_id')=? AND json_extract(receipt_json,'$.entry.file_id')=?
            AND json_extract(receipt_json,'$.entry.is_dir')=0 AND length(json_extract(receipt_json,'$.entry.sha1'))>0
            ORDER BY updated_at_ms DESC LIMIT 1""",
            (binding, binding, file_id),
        )
        if not row and not source_proof and not receipt:
            return None
        return receipt["intent"] if receipt else source_proof or json.loads(row["receipt_json"])["entry"]

    async def _shared_elsewhere(self, artifact) -> bool:
        return (
            await self.db.fetchone(
                "SELECT 1 FROM mw_artifacts WHERE binding_id=? AND file_id=? AND state='committed' AND artifact_id<>?",
                (artifact["binding_id"], artifact["file_id"], artifact["artifact_id"]),
            )
            is not None
        )

    async def _dispatch_cloud_delete(self, claim, key, binding, file_id, proof, source_proof) -> None:
        current = await self.drive.stat(binding, file_id)
        if any(proof.get(k) != v for k, v in cloud_identity(current).items()) or current.is_dir:
            raise MediaWorkflowError("PLAN_STALE", "受管云文件已改变")
        if source_proof:
            if any(proof.get(k) != getattr(current, k) for k in ("pickcode", "modified_at_ms")):
                raise MediaWorkflowError("PLAN_STALE", "受管云文件已改变")
            root = proof.get("root_id")
            if root and not any(parent.file_id == root for parent in await cloud_parents(self.drive, current, stop_at=root)):
                raise MediaWorkflowError("PLAN_STALE", "受管云文件已移出原映射目录")
        delete = getattr(self.drive, "delete", None)
        if delete is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前网盘不支持文件删除")
        async with self.db.transaction() as tx:
            await self.jobs.checkpoint_in(tx, claim, "cloud", {"state": "running"})
            await self.receipts.prepare_in(
                tx, key, claim.job_id, "cloud", "emby.cloud_delete", proof, sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()
            )
        await self.receipts.mark_dispatched(claim, key)
        try:
            await delete(binding, file_id, key)
        except (OSError, MediaWorkflowError):
            # The provider may have accepted the request. Read back before deciding.
            pass

    async def _read_back_delete(self, claim, key, binding, file_id, proof) -> str:
        try:
            await self.drive.stat(binding, file_id)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND" and not any([e.file_id == file_id async for e in directory_entries(self.drive, binding, proof["parent_id"])]):
                await self.receipts.confirm(claim, key, {"deleted": proof})
                await self._project_removed(binding, file_id, (await self.receipts.get(key))["updated_at_ms"])
                return "removed"
        await self.receipts.mark_unknown(claim, key, "OPERATION_OUTCOME_UNKNOWN")
        return "unknown"

    async def control(self, execution):
        claim, data = execution.claim, execution.job["input"]
        await self.writer.reconcile(claim)
        artifact = await self.db.fetchone("SELECT * FROM mw_artifacts WHERE artifact_id=?", (data["artifact_id"],))
        if not artifact:
            return JobOutcome("waiting_review", code="PLAN_STALE")
        cloud = await self._delete_cloud(claim, artifact, data.get("source_proof"), allow_dispatch=False)
        if cloud == "unknown":
            return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + 5000, code="OPERATION_OUTCOME_UNKNOWN")
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim)
            unresolved = await self.jobs._has_unresolved(tx, claim.job_id)
        if unresolved:
            return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        removed = await self.receipts.get(claim.job_id + ":strm")
        result = {"artifact_id": data["artifact_id"], "strm": "removed" if removed and removed["state"] == "confirmed" else "disabled", "cloud": cloud}
        if job["cancel_requested_at_ms"] is not None:
            return JobOutcome("cancelled", result)
        if job["error_code"] == "TASK_TIMEOUT":
            return JobOutcome("failed", result, code="TASK_TIMEOUT")
        if cloud == "not_started":
            return JobOutcome("queued")
        return JobOutcome("succeeded", result)

    async def request_reconcile(self, context, key, server_id, job_id, revision):
        async def command(tx):
            row = await tx.fetchone(
                """SELECT * FROM mw_jobs WHERE job_id=? AND kind='emby.delete' AND owner_key='library:default'
                   AND json_extract(input_json,'$.server_id')=?""",
                (job_id, server_id),
            )
            if not row:
                raise MediaWorkflowError("NOT_FOUND", "Emby 删除任务不存在")
            self.jobs._check_revision(row, revision)
            if row["state"] != "waiting_review" or row["lease_owner"] is not None or not await self.jobs._has_unresolved(tx, job_id):
                raise MediaWorkflowError("INVALID_STATE", "该任务没有可重新核验的删除回执")
            now = self.jobs.clock()
            await tx.execute("UPDATE mw_jobs SET state='reconciling',revision=revision+1,available_at_ms=?,updated_at_ms=? WHERE job_id=?", (now, now, job_id))
            await self.jobs.events.append_in(
                tx,
                "job.updated",
                context=context,
                owner_key=row["owner_key"],
                job_id=job_id,
                attempt_no=row["attempt_no"],
                payload={"state": "reconciling", "message": "重新核验已派发的 Emby 删除操作"},
                now_ms=now,
            )
            return 202, {"job_id": job_id, "state": "reconciling", "revision": revision + 1, "attempt_no": row["attempt_no"], "created": False}

        return await self.servers.requests.execute(
            context.actor_key, "emby.reconcile-deletion", key, {"server_id": server_id, "job_id": job_id, "expected_revision": revision}, command
        )

    async def _project_removed(self, binding, file_id, observed_at):
        await self.db.execute(
            """UPDATE mw_cloud_files SET state='missing',verified_at_ms=? WHERE binding_id=? AND file_id=?
                                 AND (verified_at_ms IS NULL OR verified_at_ms<=?)""",
            (observed_at, binding, file_id, observed_at),
        )
