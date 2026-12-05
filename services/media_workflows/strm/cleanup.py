"""Build and apply explicit removals of verified local artifacts."""

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobClaim
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.db import Db
from services.media_workflows.strm.generator import Mapping, action, checked_snapshot, cloud_parents, resolve_mapping
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.writer import ArtifactWriter


class StrmCleanup:
    def __init__(self, db: Db, writer: ArtifactWriter, grants: GrantService, drive: MediaDrivePort):
        self.db = db
        self.writer = writer
        self.grants = grants
        self.drive = drive

    async def _absence(self, profile: dict, file_id: str) -> str | None:
        binding = profile["binding_id"]
        await self.drive.verify_binding(binding)
        try:
            file = await self.drive.stat(binding, file_id)
        except MediaWorkflowError as exc:
            if exc.code == "NOT_FOUND":
                return "missing"
            raise
        if file.binding_id != binding or file.file_id != file_id or file.is_dir:
            raise MediaWorkflowError("SOURCE_CHANGED", "cloud file identity no longer matches the artifact")
        parents = await cloud_parents(self.drive, file, stop_at=profile["cloud_root_id"])
        return None if any(parent.file_id == profile["cloud_root_id"] for parent in parents) else "outside_root"

    async def preview(self, profile: dict, snapshot_id: str, *, job_id: str):
        await checked_snapshot(self.db, profile, snapshot_id)
        actions, diagnostics = [], []
        cursor = ""
        while True:
            rows = await self.db.fetchall(
                """SELECT * FROM mw_artifacts a WHERE profile_id=? AND artifact_id>? AND state='committed'
                   AND NOT EXISTS(SELECT 1 FROM mw_snapshot_entries e WHERE e.snapshot_id=? AND e.file_id=a.file_id)
                   ORDER BY artifact_id LIMIT 128""",
                (profile["profile_id"], cursor, snapshot_id),
            )
            if not rows:
                return actions, diagnostics
            for row in rows:
                try:
                    reason = await self._absence(profile, row["file_id"])
                    if reason is None:
                        diagnostics.append({"artifact_id": row["artifact_id"], "code": "SOURCE_CHANGED"})
                        continue
                    observed = self.writer.inspect(self.writer._root(dict(row)), row["relative_path"])
                    if observed and observed.digest != row["content_sha256"]:
                        raise MediaWorkflowError("PATH_CONFLICT", "managed STRM has externally modified content")
                    before = {key: row[key] for key in ("artifact_id", "relative_path", "absolute_path", "content_sha256", "revision")}
                    actions.append(
                        action(
                            job_id,
                            len(actions),
                            "remove_strm",
                            row["binding_id"],
                            row["file_id"],
                            before,
                            {"reason": reason, "state": "revoked", "snapshot_id": snapshot_id},
                        )
                    )
                except MediaWorkflowError as exc:
                    diagnostics.append({"artifact_id": row["artifact_id"], "code": exc.code})
            cursor = rows[-1]["artifact_id"]

    async def _replacement(self, profile, file_id, mappings):
        await self.drive.verify_binding(profile["binding_id"])
        file = await self.drive.stat(profile["binding_id"], file_id)
        if (file.binding_id, file.file_id, file.is_dir) != (profile["binding_id"], file_id, False):
            raise MediaWorkflowError("SOURCE_CHANGED", "映射切换的云文件身份已变化")
        parents = await cloud_parents(self.drive, file)
        owner = resolve_mapping([Mapping(**item) for item in mappings], [parent.file_id for parent in parents])
        if owner is None or owner.profile_id == profile["profile_id"]:
            return None
        replacement = await self.db.fetchone(
            """SELECT a.* FROM mw_artifacts a WHERE a.profile_id=? AND a.binding_id=? AND a.file_id=? AND a.state='committed'
               AND EXISTS(SELECT 1 FROM mw_playback_grants g WHERE g.artifact_id=a.artifact_id AND g.revoked_at_ms IS NULL
                          AND (g.expires_at_ms IS NULL OR g.expires_at_ms>?))""",
            (owner.profile_id, profile["binding_id"], file_id, self.writer.jobs.clock()),
        )
        if replacement is None:
            raise MediaWorkflowError("STRM_MAPPING_PENDING", "新映射尚未生成可用的受管 STRM")
        observed = self.writer.inspect(self.writer._root(dict(replacement)), replacement["relative_path"])
        if observed is None or observed.digest != replacement["content_sha256"]:
            raise MediaWorkflowError("PATH_CONFLICT", "新映射产物缺失或已被修改，保留原 STRM")
        return {key: replacement[key] for key in ("artifact_id", "profile_id", "revision", "content_sha256", "absolute_path")}

    async def mapping_transfers(self, profile, snapshot_id, mappings, *, job_id, snapshot_profile=None):
        snapshot_profile = snapshot_profile or profile
        if snapshot_profile["binding_id"] != profile["binding_id"]:
            raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "映射清理必须属于同一个账号")
        await checked_snapshot(self.db, snapshot_profile, snapshot_id)
        actions, diagnostics, cursor = [], [], ""
        while True:
            rows = await self.db.fetchall(
                """SELECT a.* FROM mw_artifacts a JOIN mw_snapshot_entries e ON e.file_id=a.file_id AND e.snapshot_id=?
                   WHERE a.profile_id=? AND a.state='committed' AND a.artifact_id>? ORDER BY a.artifact_id LIMIT 128""",
                (snapshot_id, profile["profile_id"], cursor),
            )
            if not rows:
                return actions, diagnostics
            for row in rows:
                try:
                    replacement = await self._replacement(profile, row["file_id"], mappings)
                    if replacement is None:
                        continue
                    before = {key: row[key] for key in ("artifact_id", "relative_path", "absolute_path", "content_sha256", "revision")}
                    actions.append(
                        action(
                            job_id,
                            len(actions),
                            "remove_strm",
                            row["binding_id"],
                            row["file_id"],
                            before,
                            {
                                "reason": "mapping_changed",
                                "snapshot_id": snapshot_id,
                                "snapshot_profile": snapshot_profile,
                                "mappings": mappings,
                                "replacement": replacement,
                            },
                        )
                    )
                except MediaWorkflowError as exc:
                    diagnostics.append({"artifact_id": row["artifact_id"], "code": exc.code})
            cursor = rows[-1]["artifact_id"]

    async def apply(
        self,
        claim: JobClaim,
        profile: dict,
        file_ref: dict,
        before: dict,
        after: dict,
        operation_key: str,
    ) -> dict:
        await checked_snapshot(self.db, after.get("snapshot_profile", profile), after["snapshot_id"])
        if file_ref["binding_id"] != profile["binding_id"]:
            raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "STRM removal scope does not match its binding")
        if after["reason"] == "mapping_changed":
            if await self._replacement(profile, file_ref["file_id"], after["mappings"]) != after["replacement"]:
                raise MediaWorkflowError("PLAN_STALE", "新映射产物或云文件归属已变化")
        elif await self._absence(profile, file_ref["file_id"]) != after["reason"]:
            raise MediaWorkflowError("PLAN_STALE", "cloud file status changed after cleanup preview")
        return await self.writer.remove(claim, profile, file_ref["file_id"], before, operation_key, self.grants, replacement=after.get("replacement"))
