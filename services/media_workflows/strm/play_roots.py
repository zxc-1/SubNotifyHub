"""Resolve a configured share path through recoverable directory creation."""

import hashlib
import json

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.library.planner import cloud_identity, find_named


def copy_root_spec(config, binding):
    return config.get("copy_roots", {}).get(binding) or "path:" + config.get("share_target_path", "/分享播放")


class PlaybackRoots:
    def __init__(self, drive, jobs, receipts):
        self.drive, self.jobs, self.receipts = drive, jobs, receipts

    async def _find_directory(self, intent):
        binding, parent, name = (intent[key] for key in ("binding_id", "parent_id", "name"))
        listed = await find_named(self.drive, binding, parent, name)
        if listed is None:
            return None
        if not listed.is_dir or listed.name != name:
            raise MediaWorkflowError("PATH_CONFLICT", "分享播放路径被其他文件占用")
        try:
            actual = await self.drive.stat(binding, listed.file_id)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                raise MediaWorkflowError("PLAN_STALE", "分享播放目录在列出后已消失") from exc
            raise
        if (actual.binding_id, actual.file_id, actual.parent_id, actual.name, actual.is_dir) != (binding, listed.file_id, parent, name, True):
            raise MediaWorkflowError("PLAN_STALE", "分享播放目录身份已变化")
        return actual

    async def observe(self, claim, key, intent):
        old = await self.receipts.get(key)
        confirmed = old["state"] == "confirmed"
        try:
            found = await self._find_directory(intent)
        except (OSError, MediaWorkflowError) as exc:
            if confirmed or getattr(exc, "code", None) in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
            found = None
        if confirmed:
            if found is None or old["receipt"]["file_id"] != found.file_id:
                raise MediaWorkflowError("PLAN_STALE", "分享播放目录身份已变化")
            return found
        if found is None:
            await self.receipts.mark_unknown(claim, key, "OPERATION_OUTCOME_UNKNOWN")
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "分享播放目录创建结果待核验")
        await self.receipts.confirm(claim, key, cloud_identity(found))
        return found

    async def _mkdir(self, claim, key, intent):
        binding, parent, name = (intent[field] for field in ("binding_id", "parent_id", "name"))
        async with self.receipts.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            busy = await tx.fetchone(
                """SELECT 1
                   FROM mw_operation_receipts r
                   JOIN mw_jobs j ON j.job_id=r.job_id
                   WHERE r.binding_id=? AND r.job_id<>? AND r.kind='playback.root.mkdir'
                   AND (r.state IN ('dispatched','unknown') OR r.state='prepared' AND j.state='running')
                   AND json_extract(r.intent_json,'$.parent_id')=? AND json_extract(r.intent_json,'$.name')=?""",
                (binding, claim.job_id, parent, name),
            )
            if busy:
                raise MediaWorkflowError("BINDING_BUSY", "其他播放任务正在创建相同目录", retryable=True)
            await self.jobs.checkpoint_in(tx, claim, key, {"state": "running"})
            digest = hashlib.sha256(json.dumps(intent, sort_keys=True).encode()).hexdigest()
            await self.receipts.prepare_in(tx, key, claim.job_id, key, "playback.root.mkdir", intent, digest)
        # Another job may have created the directory between the first listing and our reservation.
        if found := await self._find_directory(intent):
            return found
        directory = await self.drive.stat(binding, parent)
        if (directory.binding_id, directory.file_id, directory.is_dir) != (binding, parent, True):
            raise MediaWorkflowError("PLAN_STALE", "分享播放目录不属于目标账号")
        await self.receipts.mark_dispatched(claim, key)
        try:
            await self.drive.mkdir(binding, parent, name, key)
        except (OSError, MediaWorkflowError) as exc:
            if getattr(exc, "code", None) in {"LEASE_LOST", "TASK_TIMEOUT"}:
                raise
        return await self.observe(claim, key, intent)

    async def ensure(self, claim, binding, spec, *, expected_id=None):
        if not spec.startswith("path:"):
            return spec
        parent = "0"
        for index, name in enumerate(filter(None, spec[5:].split("/"))):
            key = f"playroot:{claim.job_id}:{index}"
            intent = {"binding_id": binding, "parent_id": parent, "name": name}
            old = await self.receipts.get(key)
            if old and (old["kind"] != "playback.root.mkdir" or old["intent"] != intent):
                raise MediaWorkflowError("PLAN_STALE", "分享播放目录计划已变化")
            if old and old["state"] != "prepared":
                found = await self.observe(claim, key, intent)
            else:
                found = await self._find_directory(intent)
                if found is None:
                    if expected_id is not None:
                        raise MediaWorkflowError("PLAN_STALE", "原分享播放路径已消失")
                    found = await self._mkdir(claim, key, intent)
            parent = found.file_id
        if expected_id is not None and parent != expected_id:
            raise MediaWorkflowError("PLAN_STALE", "分享播放目录已经被替换")
        return parent
