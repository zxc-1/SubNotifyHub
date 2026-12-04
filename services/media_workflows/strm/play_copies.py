"""Materialize and retire individually owned playback files using fenced jobs."""

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from dataclasses import asdict
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.acquisition import SourceCandidate, TransferRequest
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand, MediaEvidence
from integrations.media_workflows.pan115_receive import Pan115ReceiveAdapter
from services.media_workflows.jobs.registry import JobOutcome
from services.media_workflows.library.planner import cloud_identity
from services.media_workflows.library.staging import StagingService
from services.media_workflows.library.verification import directory_entries
from services.media_workflows.strm.play_roots import PlaybackRoots

_DAY = 86400000
_LEASE = 300000


class PlaybackCopies:
    def __init__(self, db, jobs, receipts, secrets, drive, sources, *, background):
        self.db, self.jobs, self.receipts, self.secrets, self.drive, self.sources = db, jobs, receipts, secrets, drive, sources
        self.staging = StagingService(drive, jobs, receipts)
        self.roots = PlaybackRoots(drive, jobs, receipts)
        self.wait_seconds = 15 if background else 0

    async def _enqueue(self, tx, kind, subject, dedupe, payload):
        control = await tx.fetchone("SELECT active_config_revision,runtime_instance_id FROM mw_runtime_control")
        context = CommandContext("system:playback", "system", uuid4().hex, uuid4().hex, "native:" + control["runtime_instance_id"])
        return await self.jobs.create_in(tx, JobCommand(kind, subject, dedupe, payload, control["active_config_revision"], LIBRARY_OWNER, context))

    @asynccontextmanager
    async def stream_lease(self, lease):
        async def renew():
            while True:
                await asyncio.sleep(_LEASE / 3000)
                await self.db.execute("UPDATE mw_play_leases SET expires_at_ms=? WHERE lease_id=?", (self.jobs.clock() + _LEASE, lease))

        heartbeat = asyncio.create_task(renew())
        try:
            yield
        finally:
            heartbeat.cancel()
            await asyncio.gather(heartbeat, return_exceptions=True)
            await self.db.execute("DELETE FROM mw_play_leases WHERE lease_id=?", (lease,))

    async def owned_file(self, entry, user, device, *, root, limit):
        if not user or not device or max(len(user), len(device)) > 256:
            return entry.file_id, None
        group = "owned:" + hashlib.sha256(json.dumps([entry.binding_id, entry.file_id]).encode()).hexdigest()
        session = hashlib.sha256(json.dumps([user, device]).encode()).hexdigest()
        now = self.jobs.clock()
        async with self.db.transaction() as tx:
            active = await tx.fetchall("SELECT session_key,copy_id FROM mw_play_leases WHERE origin_key=? AND expires_at_ms>?", (group, now))
            users = {row["session_key"] for row in active}
            if session not in users and len(users) >= limit:
                raise MediaWorkflowError("PLAYBACK_LIMIT_REACHED", "该文件同时播放的设备数已达上限", retryable=True)
            # A primary session continues using the original for seeks; another device gets its own copy.
            own = next((row for row in active if row["session_key"] == session), None)
            primary = not active or own is not None and own["copy_id"] is None
            if primary:
                lease = uuid4().hex
                await tx.execute("INSERT INTO mw_play_leases VALUES(?,?,?,NULL,?)", (lease, group, session, now + _LEASE))
                return entry.file_id, lease
            origin = group + ":" + session
            cid = await self._request_copy_in(tx, origin, entry.binding_id, root, {"owned": cloud_identity(entry)}, now)
            # Reserve a slot while the worker creates the file. Repeated range requests share the reservation.
            await tx.execute(
                "INSERT INTO mw_play_leases VALUES(?,?,?,?,?) ON CONFLICT(lease_id) "
                "DO UPDATE SET expires_at_ms=excluded.expires_at_ms,copy_id=excluded.copy_id",
                ("pending:" + origin, group, session, cid, now + _LEASE),
            )
        identity, lease = await self._await_copy(cid, entry.binding_id, group, session, reservation="pending:" + origin)
        return identity["file_id"], lease

    async def _request_copy_in(self, tx, origin, binding, root, payload, now):
        row = await tx.fetchone("SELECT * FROM mw_play_copies WHERE origin_key=? AND state<>'deleted'", (origin,))
        if (
            row is not None
            and row["state"] == "pending"
            and await tx.fetchone(
                """SELECT 1 FROM mw_jobs j WHERE j.job_id=? AND j.state='cancelled'
               AND NOT EXISTS(
                   SELECT 1 FROM mw_operation_receipts r WHERE r.job_id=j.job_id
                   AND (r.kind='playback.root.mkdir' AND r.state IN ('dispatched','unknown')
                        OR r.kind<>'playback.root.mkdir' AND r.state<>'prepared')
               )""",
                (row["job_id"],),
            )
        ):
            await tx.execute("DELETE FROM mw_play_leases WHERE copy_id=?", (row["copy_id"],))
            await tx.execute("UPDATE mw_play_copies SET state='deleted' WHERE copy_id=?", (row["copy_id"],))
            row = None
        if row is None:
            cid = uuid4().hex
            job = await self._enqueue(tx, "playback.materialize", cid, cid, {"copy_id": cid, "copy_root": root, **payload})
            await tx.execute(
                """INSERT INTO mw_play_copies(copy_id,origin_key,binding_id,target_root_id,job_id,state,touched_at_ms)
                   VALUES(?,?,?,?,?,'pending',?)""",
                (cid, origin, binding, root, job.job_id, now),
            )
            return cid
        if row["state"] == "deleting":
            raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "播放副本正在清理", retryable=True)
        return row["copy_id"]

    async def get_copy(self, origin, binding, root, payload, *, session, lease_group=None):
        async with self.db.transaction() as tx:
            cid = await self._request_copy_in(tx, origin, binding, root, payload, self.jobs.clock())
        return await self._await_copy(cid, binding, lease_group or origin, session)

    async def _await_copy(self, cid, binding, group, session, *, reservation=None):
        end = asyncio.get_running_loop().time() + self.wait_seconds
        while True:
            async with self.db.transaction() as tx:
                row = await tx.fetchone("SELECT * FROM mw_play_copies WHERE copy_id=?", (cid,))
                if row["state"] == "ready":
                    lease = uuid4().hex
                    await tx.execute("INSERT INTO mw_play_leases VALUES(?,?,?,?,?)", (lease, group, session, cid, self.jobs.clock() + _LEASE))
                    if reservation:
                        await tx.execute("DELETE FROM mw_play_leases WHERE lease_id=?", (reservation,))
                    await tx.execute("UPDATE mw_play_copies SET touched_at_ms=? WHERE copy_id=?", (self.jobs.clock(), cid))
                    identity = json.loads(row["identity_json"])
                    break
                job = await tx.fetchone("SELECT state FROM mw_jobs WHERE job_id=?", (row["job_id"],))
            if not job or job[0] in {"failed", "cancelled", "waiting_review"} or asyncio.get_running_loop().time() >= end:
                raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "播放副本尚未就绪", retryable=True)
            await asyncio.sleep(0.2)
        try:
            actual = await self.drive.stat(binding, identity["file_id"])
            if cloud_identity(actual) != identity:
                raise MediaWorkflowError("PLAYBACK_UNAVAILABLE", "播放副本身份或内容已发生变化")
        except BaseException:
            await self.db.execute("DELETE FROM mw_play_leases WHERE lease_id=?", (lease,))
            raise
        return identity, lease

    async def _copy_owned(self, claim, cid, stage, source):
        key = "playcopy:" + cid
        binding = source["binding_id"]
        old = await self.receipts.get(key)
        if old and old["state"] == "confirmed":
            actual = await self.drive.stat(binding, old["receipt"]["entry"]["file_id"])
            if cloud_identity(actual) != old["receipt"]["entry"]:
                raise MediaWorkflowError("PLAN_STALE", "已创建的播放副本发生变化")
            return actual
        if not old or old["state"] == "prepared":
            actual = await self.drive.stat(binding, source["file_id"])
            if cloud_identity(actual) != source or source["is_dir"]:
                raise MediaWorkflowError("PLAN_STALE", "复制源已变化")
            if [e async for e in directory_entries(self.drive, binding, stage.file_id)]:
                raise MediaWorkflowError("PATH_CONFLICT", "副本暂存目录已有未登记文件")
            intent = {"binding_id": binding, "source": source, "parent_id": stage.file_id}
            async with self.db.transaction() as tx:
                await self.jobs.checkpoint_in(tx, claim, "play_copy", {"state": "running"})
                await self.receipts.prepare_in(tx, key, claim.job_id, "play_copy", "playback.copy", intent, cid)
            await self.receipts.mark_dispatched(claim, key)
            try:
                await self.drive.copy(binding, source["file_id"], stage.file_id, key)
            except (OSError, MediaWorkflowError) as exc:
                if getattr(exc, "code", "") in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
        matches = [
            entry
            async for entry in directory_entries(self.drive, binding, stage.file_id)
            if not entry.is_dir and entry.name == source["name"] and entry.size == source["size"] and (not source.get("sha1") or entry.sha1 == source["sha1"])
        ]
        if len(matches) == 1 and matches[0].file_id != source["file_id"]:
            actual = await self.drive.stat(binding, matches[0].file_id)
            if cloud_identity(actual) == cloud_identity(matches[0]):
                await self.receipts.confirm(claim, key, {"entry": cloud_identity(actual)})
                return actual
        await self.receipts.mark_unknown(claim, key, "OPERATION_OUTCOME_UNKNOWN")
        raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "尚不能确认播放副本身份")

    async def materialize(self, execution):
        raw, claim = execution.job["input"], execution.claim
        cid = raw["copy_id"]
        row = await self.db.fetchone("SELECT * FROM mw_play_copies WHERE copy_id=?", (cid,))
        if row["state"] != "pending":
            return JobOutcome("succeeded", {"copy_id": cid})
        binding, root = row["binding_id"], row["target_root_id"]
        await self.drive.verify_binding(binding)
        source = await self._share_source(raw, cid, binding)
        try:
            root_spec = raw.get("copy_root", source["target_root_id"] if source is not None else root)
            expected_id = root if root_spec.startswith("path:") and not root.startswith("path:") else None
            resolved = await self.roots.ensure(claim, binding, root_spec, expected_id=expected_id)
            if resolved != root:
                async with self.db.transaction() as tx:
                    await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                    await tx.execute("UPDATE mw_play_copies SET target_root_id=? WHERE copy_id=?", (resolved, cid))
                root = resolved
            stage = await self.staging.ensure(claim, "playstage:" + cid, binding, root)
            if source is not None:
                leaf = raw["leaf"]
                candidate = SourceCandidate(
                    leaf["entry_key"],
                    raw.get("provider", "pan115"),
                    {"file_id": leaf["id"], "name": leaf["name"], "parent_id": leaf["parent_id"]},
                    raw["share_secret_ref"],
                    MediaEvidence(leaf["name"], None, (), {}, 1, ()),
                    leaf["size"],
                    leaf.get("sha1"),
                    (),
                )
                adapter = Pan115ReceiveAdapter(self.drive, self.jobs, self.receipts, self.secrets, claim)
                result = await adapter.ensure_submitted(TransferRequest("playreceive:" + cid, candidate, binding, stage.file_id, LIBRARY_OWNER))
                if result.state != "verified" or result.target is None:
                    if result.state == "unknown":
                        return JobOutcome("reconciling", code="OPERATION_OUTCOME_UNKNOWN", available_at_ms=self.jobs.clock() + 5_000)
                    return JobOutcome("failed", code=result.error_code or "PLAYBACK_UNAVAILABLE")
                target = result.target
            else:
                target = await self._copy_owned(claim, cid, stage, raw["owned"])
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, claim)
                await tx.execute(
                    "UPDATE mw_play_copies SET state='ready',stage_json=?,identity_json=?,touched_at_ms=? WHERE copy_id=? AND state='pending'",
                    (json.dumps(cloud_identity(stage)), json.dumps(cloud_identity(target)), self.jobs.clock(), cid),
                )
            return JobOutcome("succeeded", {"copy_id": cid})
        except MediaWorkflowError as exc:
            if exc.code == "BINDING_BUSY":
                return JobOutcome("waiting_retry", code=exc.code, available_at_ms=self.jobs.clock() + 5000)
            if exc.code == "OPERATION_OUTCOME_UNKNOWN":
                return JobOutcome("reconciling", code=exc.code, available_at_ms=self.jobs.clock() + 5_000)
            raise

    async def _share_source(self, raw, cid, binding):
        """Return the authorized share source of a share copy (None for an owned copy), checking the leaf before its first receive."""
        if not (sid := raw.get("source_id")):
            return None
        source = await self.db.fetchone("SELECT * FROM mw_share_play_sources WHERE source_id=? AND revoked_at_ms IS NULL", (sid,))
        if not source:
            raise MediaWorkflowError("PLAYBACK_FORBIDDEN", "分享播放授权已撤销")
        leaf = raw["leaf"]
        old = await self.receipts.get("playreceive:" + cid)
        if not old or old["state"] == "prepared":
            credential = await self.secrets.get(raw["share_secret_ref"], purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock())
            if credential.get("provider", "pan115") != raw.get("provider", "pan115") or credential.get("binding_id", binding) != binding:
                raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "分享清单不属于所选账号")
            found = await self._find_share_leaf(credential, leaf)
            if len(found) != 1 or found[0]["is_dir"] or any(found[0].get(k) != leaf.get(k) for k in ("name", "size", "sha1")):
                raise MediaWorkflowError("PLAN_STALE", "分享来源已变化")
        return source

    async def _find_share_leaf(self, credential, leaf):
        cursor, seen, found = None, set(), []
        while True:
            entries, cursor, complete = await self.sources.page(credential, leaf["parent_id"], cursor)
            found.extend(item for item in entries if item["id"] == leaf["id"])
            if complete and cursor is None:
                break
            if not cursor or cursor in seen or len(seen) > 5000:
                raise MediaWorkflowError("SCAN_INCOMPLETE", "分享分页不完整")
            seen.add(cursor)
        return found

    async def control(self, execution):
        claim = execution.claim
        pending = await self.db.fetchall(
            "SELECT * FROM mw_operation_receipts WHERE job_id=? AND state IN ('dispatched','unknown') ORDER BY updated_at_ms", (claim.job_id,)
        )
        for receipt in pending:
            if (outcome := await self._reconcile_receipt(execution, receipt)) is not None:
                return outcome
        current = await self.db.fetchone("SELECT cancel_requested_at_ms,error_code FROM mw_jobs WHERE job_id=?", (claim.job_id,))
        cancelled = current["cancel_requested_at_ms"] is not None
        if "copy_id" in execution.job["input"]:
            cid = execution.job["input"]["copy_id"]
            row = await self.db.fetchone("SELECT * FROM mw_play_copies WHERE copy_id=?", (cid,))
            key = ("playreceive:" if "source_id" in execution.job["input"] else "playcopy:") + cid
            receipt = await self.receipts.get(key)
            if receipt and receipt["state"] == "confirmed":
                stage = await self.staging.confirmed_directory("playstage:" + cid, row["binding_id"], row["target_root_id"])
                saved = receipt["receipt"]["entry"]
                observed = await self.drive.stat(row["binding_id"], saved["file_id"])
                if saved != cloud_identity(observed) or observed.parent_id != stage.file_id:
                    return JobOutcome("waiting_review", code="PLAN_STALE")
                async with self.db.transaction() as tx:
                    await self.jobs.assert_fence(tx, claim)
                    await tx.execute(
                        "UPDATE mw_play_copies SET state='ready',stage_json=?,identity_json=?,touched_at_ms=? WHERE copy_id=? AND state='pending'",
                        (json.dumps(cloud_identity(stage)), json.dumps(saved), self.jobs.clock(), cid),
                    )
                return JobOutcome("cancelled" if cancelled else "succeeded", {"copy_id": cid})
        if cancelled:
            return JobOutcome("cancelled")
        if current["error_code"] == "TASK_TIMEOUT":
            return JobOutcome("failed", code="TASK_TIMEOUT")
        return JobOutcome("queued")

    async def _reconcile_receipt(self, execution, receipt):
        """Read back one dispatched or unknown side effect; an outcome is returned when it cannot be settled."""
        claim = execution.claim
        intent = json.loads(receipt["intent_json"])
        key, kind, binding = receipt["operation_key"], receipt["kind"], receipt["binding_id"]
        await self.drive.verify_binding(binding)
        if kind in {"playback.delete", "playback.delete_stage"}:
            if not await self._deleted(binding, intent["entry"]):
                return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
            await self.receipts.confirm(claim, key, {"deleted": intent["entry"]["file_id"]})
        elif kind == "share.receive":
            outcome = await Pan115ReceiveAdapter(self.drive, self.jobs, self.receipts, self.secrets, claim).reconcile(key)
            if outcome.state != "verified":
                return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        elif kind == "staging.mkdir":
            await self.staging.ensure(claim, key, binding, intent["parent_id"])
        elif kind == "playback.root.mkdir":
            await self.roots.observe(claim, key, intent)
        elif kind == "playback.copy":
            cid = execution.job["input"]["copy_id"]
            stage = await self.drive.stat(binding, intent["parent_id"])
            await self._copy_owned(claim, cid, stage, intent["source"])
        else:
            return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        return None

    async def queue_cleanup(self, tx, key):
        return asdict(await self._enqueue(tx, "playback.cleanup", "managed_copies", key, {}))

    async def cleanup(self, execution):
        claim = execution.claim
        now = self.jobs.clock()
        cutoff = now - execution.job["config_snapshot"].get("playback", {}).get("copy_retention_days", 7) * _DAY
        await self.db.execute("DELETE FROM mw_play_leases WHERE expires_at_ms<=?", (now,))
        rows = await self.db.fetchall(
            """SELECT * FROM mw_play_copies c WHERE (state='deleting' OR state='ready' AND touched_at_ms<=?)
            AND NOT EXISTS(SELECT 1 FROM mw_play_leases l WHERE l.copy_id=c.copy_id AND l.expires_at_ms>?) ORDER BY copy_id""",
            (cutoff, now),
        )
        removed = 0
        for row in rows:
            cid = row["copy_id"]
            binding = row["binding_id"]
            key = "playclean:" + cid
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                if not await tx.execute(
                    """UPDATE mw_play_copies SET state='deleting' WHERE copy_id=? AND (state='deleting' OR state='ready' AND touched_at_ms<=?)
                   AND NOT EXISTS(SELECT 1 FROM mw_play_leases WHERE copy_id=? AND expires_at_ms>?)""",
                    (cid, cutoff, cid, now),
                ):
                    continue
            stage, file = json.loads(row["stage_json"]), json.loads(row["identity_json"])
            await self.drive.verify_binding(binding)
            old = await self.receipts.get(key)
            if old and old["job_id"] != claim.job_id and old["state"] != "confirmed":
                return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
            if not old or old["state"] == "prepared":
                observed = await self.staging.confirmed_directory("playstage:" + cid, binding, row["target_root_id"])
                actual = await self.drive.stat(binding, file["file_id"])
                if cloud_identity(actual) != file or actual.parent_id != observed.file_id or cloud_identity(observed) != stage:
                    raise MediaWorkflowError("PLAN_STALE", "副本不再属于已确认的播放暂存目录")
                step = "delete_" + cid
                async with self.db.transaction() as tx:
                    await self.jobs.checkpoint_in(tx, claim, step, {"state": "running"})
                    await self.receipts.prepare_in(tx, key, claim.job_id, step, "playback.delete", {"binding_id": binding, "entry": file}, cid)
                await self.receipts.mark_dispatched(claim, key)
                try:
                    await self.drive.delete(binding, file["file_id"], key)
                except (MediaWorkflowError, OSError) as exc:
                    if getattr(exc, "code", "") in {"LEASE_LOST", "TASK_TIMEOUT"}:
                        raise
            if not old or old["state"] != "confirmed":
                if await self._deleted(binding, file):
                    await self.receipts.confirm(claim, key, {"deleted": file["file_id"]})
                else:
                    await self.receipts.mark_unknown(claim, key, "OPERATION_OUTCOME_UNKNOWN")
                    return JobOutcome("reconciling", code="OPERATION_OUTCOME_UNKNOWN", available_at_ms=self.jobs.clock() + 5_000)
            if not await self._retire_stage(claim, row, stage, key + ":stage"):
                return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
            async with self.db.transaction() as tx:
                await self.jobs.assert_fence(tx, claim)
                await tx.execute("UPDATE mw_play_copies SET state='deleted' WHERE copy_id=? AND state='deleting'", (cid,))
            removed += 1
        return JobOutcome("succeeded", {"removed": removed})

    async def _deleted(self, binding, entry):
        try:
            await self.drive.stat(binding, entry["file_id"])
        except MediaWorkflowError as exc:
            if exc.code != "NOT_FOUND":
                raise
            async for child in directory_entries(self.drive, binding, entry["parent_id"]):
                if child.file_id == entry["file_id"]:
                    return False
            return True
        return False

    async def _retire_stage(self, claim, row, stage, key):
        cid, binding = row["copy_id"], row["binding_id"]
        receipt = await self.receipts.get(key)
        if receipt and receipt["state"] == "confirmed":
            return True
        if receipt and receipt["job_id"] != claim.job_id:
            return False
        if not receipt or receipt["state"] == "prepared":
            try:
                observed = await self.staging.confirmed_directory("playstage:" + cid, binding, row["target_root_id"])
            except MediaWorkflowError as exc:
                if exc.code == "NOT_FOUND":
                    return await self._deleted(binding, stage)
                raise
            # Never touch other entries added to this folder. Only the registered file was ours.
            if [entry async for entry in directory_entries(self.drive, binding, observed.file_id)]:
                return True
            if observed.file_id != stage["file_id"]:
                raise MediaWorkflowError("PLAN_STALE", "副本目录身份已改变")
            step = "delete_stage_" + cid
            async with self.db.transaction() as tx:
                await self.jobs.checkpoint_in(tx, claim, step, {"state": "running"})
                await self.receipts.prepare_in(tx, key, claim.job_id, step, "playback.delete_stage", {"binding_id": binding, "entry": stage}, cid)
            await self.receipts.mark_dispatched(claim, key)
            try:
                await self.drive.delete(binding, observed.file_id, key)
            except (OSError, MediaWorkflowError) as exc:
                if getattr(exc, "code", "") in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
        if await self._deleted(binding, stage):
            await self.receipts.confirm(claim, key, {"deleted": stage["file_id"]})
            return True
        await self.receipts.mark_unknown(claim, key, "OPERATION_OUTCOME_UNKNOWN")
        return False
