"""Shared validation and receipt handling for recently replaced cloud files."""

from pathlib import Path

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.planner import verify_source
from services.media_workflows.library.verification import directory_entries

_UNKNOWN = "OPERATION_OUTCOME_UNKNOWN"
_FENCE_ERRORS = {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}


class ReplacementOperations:
    def __init__(self, db, drive, jobs, receipts, writer=None, grants=None):
        self.db, self.drive, self.jobs, self.receipts = db, drive, jobs, receipts
        self.writer, self.grants = writer, grants

    async def _verify_replacement_sources(self, key, replacement):
        for index, artifact in enumerate(replacement["artifacts"]):
            if self.writer is None or self.grants is None:
                raise MediaWorkflowError("STRM_MAPPING_PENDING", "旧版本仍有受管 STRM，无法安全清理")
            receipt = await self.receipts.get(f"{key}:strm:{index}")
            if receipt and receipt["state"] == "confirmed":
                continue
            recorded = await self.db.fetchone("SELECT state,revision FROM mw_artifacts WHERE artifact_id=?", (artifact["before"]["artifact_id"],))
            observed = self.writer.inspect(Path(artifact["profile"]["output_root"]), artifact["before"]["relative_path"])
            if (
                not recorded
                or recorded["state"] != "committed"
                or recorded["revision"] != artifact["before"]["revision"]
                or observed
                and observed.digest != artifact["before"]["content_sha256"]
            ):
                raise MediaWorkflowError("PLAN_STALE", "待替换的 STRM 已变化")
        for old in replacement["old_files"]:
            receipt = await self.receipts.get(f"{key}:old:{old['file_id']}")
            if receipt and receipt["state"] in {"confirmed", "dispatched", "unknown"}:
                continue
            await self._verify_old_version(old)
            if await self._replacement_has_owner(old, replacement.get("subscription_id")):
                raise MediaWorkflowError("PLAN_STALE", "旧版本仍有订阅引用")

    async def _verify_old_version(self, before):
        actual = await verify_source(self.drive, before)
        strong_identity = before.get("sha1") or before.get("pickcode") or before.get("modified_at_ms") is not None
        if not strong_identity or any(before.get(field) is not None and getattr(actual, field) != before[field] for field in ("pickcode", "modified_at_ms")):
            raise MediaWorkflowError("PLAN_STALE", "旧版本缺少稳定身份或已在预览后发生变化")

    async def _replacement_has_owner(self, before, subscription_id, *, tx=None):
        return await (tx or self.db).fetchone(
            """SELECT 1 FROM mw_subscription_deliveries WHERE binding_id=? AND file_id=? AND subscription_id IS NOT ?
               UNION ALL SELECT 1 FROM mw_subscription_items WHERE binding_id=? AND file_id=? AND subscription_id IS NOT ? LIMIT 1""",
            (before["binding_id"], before["file_id"], subscription_id, before["binding_id"], before["file_id"], subscription_id),
        )

    async def _remove_replaced(self, claim, key, before, subscription_id):
        old = await self.receipts.get(key)
        if old and old["state"] == "confirmed":
            return
        if old is None or old["state"] == "prepared":
            await self._verify_old_version(before)
            delete = getattr(self.drive, "delete", None)
            if delete is None:
                raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "当前网盘无法移除被替换的旧版本")
            async with self.db.transaction() as tx:
                if await self._replacement_has_owner(before, subscription_id, tx=tx):
                    raise MediaWorkflowError("PLAN_STALE", "旧版本仍有订阅引用")
                await self.jobs.checkpoint_in(tx, claim, key, {"state": "running"})
                await self.receipts.prepare_in(tx, key, claim.job_id, key, "organization.replace_old", before, key)
            await self.receipts.mark_dispatched(claim, key)
            try:
                await delete(before["binding_id"], before["file_id"], key)
            except MediaWorkflowError as exc:
                if exc.code in _FENCE_ERRORS:
                    raise
            except OSError:
                pass
        if not await self._confirm_replacement_remove(claim, key, before):
            raise MediaWorkflowError(_UNKNOWN, "旧版本删除待核验")

    async def _confirm_replacement_remove(self, claim, key, before):
        if not await self._removed_or_unknown(claim, key, before):
            return False
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            await tx.execute("UPDATE mw_cloud_files SET state='missing' WHERE binding_id=? AND file_id=?", (before["binding_id"], before["file_id"]))
        await self.receipts.confirm(claim, key, {"deleted": before})
        return True

    async def _directory_absent(self, folder):
        binding, identifier = folder["binding_id"], folder["file_id"]
        try:
            await self.drive.stat(binding, identifier)
        except MediaWorkflowError as exc:
            if exc.code != "NOT_FOUND":
                raise
            async for entry in directory_entries(self.drive, binding, folder["parent_id"]):
                if entry.file_id == identifier:
                    return False
            return True
        return False

    async def _confirm_removed_directory(self, claim, key, folder):
        if not await self._removed_or_unknown(claim, key, folder):
            return False
        await self.receipts.confirm(claim, key, {"deleted": folder})
        return True

    async def _removed_or_unknown(self, claim, key, folder):
        try:
            absent = await self._directory_absent(folder)
        except MediaWorkflowError as exc:
            if exc.code in _FENCE_ERRORS:
                raise
            absent = False
        except OSError:
            absent = False
        if not absent:
            await self.receipts.mark_unknown(claim, key, _UNKNOWN)
        return absent
