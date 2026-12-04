"""Fence local STRM writes and recover the filesystem/SQLite commit boundary."""

import hashlib
import json
import os
import stat
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobClaim
from services.media_workflows.db import Db, SqlTransaction
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.strm.access import preserve_access, remove_staging_directory, staging_directory
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.paths import output_parent, path_key, safe_output_path
from services.media_workflows.strm.url_parameters import playback_url, source_query

_KINDS = "'write_strm','relocate_strm','adopt_strm','remove_strm'"
_MAX_STRM_BYTES = 16384


def _conflict() -> MediaWorkflowError:
    return MediaWorkflowError("PATH_CONFLICT", "STRM path contains content without matching ownership evidence")


@dataclass(frozen=True)
class LocalFile:
    digest: str
    device: int
    inode: int

    @property
    def identity(self) -> list[int]:
        return [self.device, self.inode]


def _local(fd: int, name: str) -> LocalFile | None:
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    except FileNotFoundError:
        return None
    except OSError:
        raise _conflict() from None
    with os.fdopen(descriptor, "rb") as file:
        data = os.fstat(file.fileno())
        if not stat.S_ISREG(data.st_mode) or data.st_size > _MAX_STRM_BYTES:
            raise _conflict()
        return LocalFile(hashlib.sha256(file.read(_MAX_STRM_BYTES + 1)).hexdigest(), data.st_dev, data.st_ino)


def _name_collision(fd: int, name: str) -> bool:
    key = path_key(name)
    with os.scandir(fd) as entries:
        return any(path_key(item.name) == key and item.name != name and not _same_spelling(fd, item.name, name) for item in entries)


def _check_expected(artifact, expected: dict | None) -> None:
    if expected is not None:
        matches = (not artifact and expected == {"artifact_id": None}) or (artifact and all(artifact[field] == value for field, value in expected.items()))
        if not matches:
            raise MediaWorkflowError("PLAN_STALE", "managed STRM changed after preview")


def _check_existing_files(artifact, relocating: bool, expected_file: LocalFile | None, target_file: LocalFile | None, adopt_digest: str | None) -> None:
    """Local files at the old and new paths must match the recorded artifact or the declared adoption."""
    if artifact and artifact["state"] != "revoked" and expected_file:
        receipt = json.loads(artifact["receipt_json"] or "{}")
        if expected_file.digest != artifact["content_sha256"] or (receipt.get("identity") and expected_file.identity != receipt["identity"]):
            raise _conflict()
    if target_file and (not artifact or relocating or artifact["state"] == "revoked"):
        if relocating or adopt_digest is None or target_file.digest != adopt_digest:
            raise _conflict()
    if adopt_digest is not None and (not target_file or target_file.digest != adopt_digest):
        raise _conflict()


def _same_spelling(fd: int, first: str, second: str) -> bool:
    # Case-insensitive or normalization-insensitive filesystems resolve both spellings.
    try:
        first_stat = os.stat(first, dir_fd=fd, follow_symlinks=False)
        second_stat = os.stat(second, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return (first_stat.st_dev, first_stat.st_ino) == (second_stat.st_dev, second_stat.st_ino)


class ArtifactWriter:
    def __init__(self, db: Db, jobs: JobStore, allowed_roots: tuple[Path, ...], grants: GrantService | None = None):
        self.db = db
        self.jobs = jobs
        self.roots = allowed_roots
        self.grants = grants
        self.receipts = ReceiptStore(db, jobs, jobs.events)

    def inspect(self, root: Path, relative_path: str) -> LocalFile | None:
        safe_output_path(root, relative_path, self.roots)
        try:
            with output_parent(root, relative_path, self.roots) as (fd, name):
                if _name_collision(fd, name):
                    raise _conflict()
                return _local(fd, name)
        except FileNotFoundError:
            return None

    async def commit(self, claim: JobClaim, artifact_id: str, content: bytes) -> dict:
        row = await self.db.fetchone(
            """SELECT a.profile_id,a.binding_id,a.file_id,a.relative_path,p.output_root
               FROM mw_artifacts a JOIN mw_strm_profiles p USING(profile_id) WHERE a.artifact_id=?""",
            (artifact_id,),
        )
        if not row:
            raise MediaWorkflowError("NOT_FOUND", "STRM artifact was not found")
        return await self.write(claim, dict(row), row["file_id"], row["relative_path"], content)

    async def write(
        self,
        claim: JobClaim,
        profile: dict,
        file_id: str,
        relative_path: str,
        content: bytes | None = None,
        *,
        operation_key: str | None = None,
        adopt_digest: str | None = None,
        adopt_identity: list[int] | None = None,
        expected: dict | None = None,
    ) -> dict:
        root = Path(profile["output_root"])
        target_path = safe_output_path(root, relative_path, self.roots)
        operation_key, content, outcome = await self._reserve(
            claim, profile, file_id, relative_path, target_path, content, operation_key, adopt_digest, adopt_identity, expected
        )
        if outcome is not None:
            return outcome
        assert operation_key is not None and content is not None
        pending = await self._load(operation_key)
        try:
            await self._stage(claim, root, pending, content)
            await self._install(claim, root, pending)
            await self._confirm(claim, pending)
            result = await self._finish(claim, root, pending)
            return {**result, "changed": pending["job_id"] == claim.job_id}
        except MediaWorkflowError as exc:
            if exc.code in {"PATH_CONFLICT", "PATH_OUTSIDE_ALLOWED_ROOT"}:
                await self._reject_uninstalled(claim, pending)
            raise
        except OSError as exc:
            raise MediaWorkflowError("STRM_MAPPING_PENDING", "STRM write is pending filesystem reconciliation", retryable=True) from exc

    async def _reserve(
        self,
        claim: JobClaim,
        profile: dict,
        file_id: str,
        relative: str,
        target: Path,
        content: bytes | None,
        operation_key: str | None,
        adopt_digest: str | None,
        adopt_identity: list[int] | None,
        expected: dict | None,
    ) -> tuple[str | None, bytes | None, dict | None]:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            artifact = await tx.fetchone(
                """SELECT a.*,r.receipt_json FROM mw_artifacts a JOIN mw_operation_receipts r USING(operation_key)
                   WHERE profile_id=? AND a.binding_id=? AND file_id=?""",
                (profile["profile_id"], profile["binding_id"], file_id),
            )
            identity = artifact["artifact_id"] if artifact else f"artifact_{uuid4().hex}"
            key = path_key(target)
            conflict = await tx.fetchone("SELECT artifact_id FROM mw_artifacts WHERE path_key=? AND artifact_id<>?", (key, identity))
            if conflict:
                raise _conflict()
            if operation_key:
                previous = await tx.fetchone(
                    "SELECT receipt_json,state FROM mw_operation_receipts WHERE operation_key=? AND job_id=?",
                    (operation_key, claim.job_id),
                )
                if previous and previous["state"] == "confirmed":
                    await self._count_committed(tx, claim, file_id, relative)
                    return None, None, json.loads(previous["receipt_json"])
            old_key = artifact["path_key"] if artifact else key
            active = await self._pending(tx, identity, key, old_key)
            if active:
                return await self._resume_active(tx, claim, profile, identity, key, active, operation_key, adopt_identity, content)
            _check_expected(artifact, expected)
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            root = Path(profile["output_root"])
            target_file = self.inspect(root, relative)
            if adopt_identity is not None and (not target_file or target_file.identity != adopt_identity):
                raise _conflict()
            relocating = bool(artifact and artifact["state"] == "committed" and artifact["absolute_path"] != str(target))
            if relocating and old_key == key:
                raise _conflict()
            old_path = artifact["relative_path"] if relocating else None
            old_root = self._root(dict(artifact)) if relocating else root
            old_file = self.inspect(old_root, old_path) if old_path else None
            expected_file = old_file if relocating else target_file
            _check_existing_files(artifact, relocating, expected_file, target_file, adopt_digest)
            content, unchanged = await self._unchanged_commit_in(tx, claim, profile, file_id, relative, identity, artifact, relocating, target_file, content)
            if unchanged is not None:
                return None, None, unchanged

            revision = artifact["revision"] if artifact else 0
            request_identity = f"{claim.job_id}\0{identity}\0{key}\0{revision}"
            operation = operation_key or f"strm_{hashlib.sha256(request_identity.encode()).hexdigest()}"
            kind = "relocate_strm" if relocating else "adopt_strm" if adopt_digest is not None else "write_strm"
            intent = {
                "artifact_id": identity,
                "profile_id": profile["profile_id"],
                "binding_id": profile["binding_id"],
                "file_id": file_id,
                "relative_path": relative,
                "absolute_path": str(target),
                "path_key": key,
                "old_path_key": old_key,
                "old_path": old_path,
                "old_output_root": str(old_root),
                "before": target_file.digest if target_file else None,
                "before_identity": target_file.identity if target_file else None,
                "old_digest": old_file.digest if old_file else None,
                "old_identity": old_file.identity if old_file else None,
                "temp": f".strm-{uuid4().hex}.tmp",
            }
            await self._add_source_identity_in(tx, profile, file_id, intent)
            await self.jobs.checkpoint_in(tx, claim, "artifacts", {})
            await self.receipts.prepare_in(tx, operation, claim.job_id, "artifacts", kind, intent, key)
            if not artifact:
                await tx.execute(
                    """INSERT INTO mw_artifacts(artifact_id,profile_id,binding_id,file_id,relative_path,absolute_path,path_key,
                         content_sha256,state,operation_key) VALUES (?,?,?,?,?,?,?,'','writing',?)""",
                    (identity, profile["profile_id"], profile["binding_id"], file_id, relative, str(target), key, operation),
                )
            elif artifact["state"] == "revoked":
                await tx.execute("UPDATE mw_artifacts SET state='writing',operation_key=? WHERE artifact_id=?", (operation, identity))
            content = await self._content(tx, profile, identity, content, claim)
            intent["digest"] = hashlib.sha256(content).hexdigest()
            await tx.execute(
                """UPDATE mw_operation_receipts SET state='dispatched',intent_json=?,request_digest=? WHERE operation_key=?""",
                (json.dumps(intent, sort_keys=True), intent["digest"], operation),
            )
            if not artifact:
                await tx.execute("UPDATE mw_artifacts SET content_sha256=? WHERE artifact_id=?", (intent["digest"], identity))
            return operation, content, None

    async def _resume_active(
        self,
        tx: SqlTransaction,
        claim: JobClaim,
        profile: dict,
        identity: str,
        key: str,
        active,
        operation_key: str | None,
        adopt_identity: list[int] | None,
        content: bytes | None,
    ) -> tuple[str, bytes, None]:
        """Continue the unfinished write that already owns this artifact and path."""
        intent = json.loads(active["intent_json"])
        if (intent["artifact_id"], intent["path_key"]) != (identity, key) or active["kind"] == "remove_strm":
            raise MediaWorkflowError("STRM_MAPPING_PENDING", "another STRM operation owns this path", retryable=True)
        if operation_key is not None and operation_key != active["operation_key"] and active["job_id"] == claim.job_id:
            raise _conflict()
        if adopt_identity is not None and adopt_identity != intent.get("before_identity"):
            raise _conflict()
        content = await self._content(tx, profile, identity, content, claim)
        if hashlib.sha256(content).hexdigest() != intent["digest"]:
            raise _conflict()
        return active["operation_key"], content, None

    async def _unchanged_commit_in(
        self,
        tx: SqlTransaction,
        claim: JobClaim,
        profile: dict,
        file_id: str,
        relative: str,
        identity: str,
        artifact,
        relocating: bool,
        target_file: LocalFile | None,
        content: bytes | None,
    ) -> tuple[bytes | None, dict | None]:
        """Return the content to write and, when a committed STRM already holds it, the unchanged outcome."""
        if artifact and artifact["state"] == "committed" and not relocating:
            content = await self._content(tx, profile, identity, content, claim)
            if target_file and hashlib.sha256(content).hexdigest() == target_file.digest:
                await self._count_committed(tx, claim, file_id, relative)
                return content, self._outcome(identity, artifact["revision"], target_file.identity, changed=False)
        return content, None

    @staticmethod
    async def _add_source_identity_in(tx: SqlTransaction, profile: dict, file_id: str, intent: dict) -> None:
        source = await tx.fetchone(
            "SELECT * FROM mw_cloud_files WHERE binding_id=? AND file_id=? AND state='present' AND verified_at_ms IS NOT NULL",
            (profile["binding_id"], file_id),
        )
        if source and not source["is_dir"] and (source["sha1"] or source["pickcode"] or source["modified_at_ms"] is not None):
            intent["source_identity"] = {
                field: source[field] for field in ("binding_id", "file_id", "parent_id", "name", "size", "sha1", "pickcode", "modified_at_ms")
            } | {"is_dir": False, "root_id": profile.get("cloud_root_id")}

    async def _content(self, tx: SqlTransaction, profile: dict, identity: str, content: bytes | None, claim: JobClaim) -> bytes:
        if content is None:
            if self.grants is None:
                raise RuntimeError("STRM content requires a grant service")
            row = await tx.fetchone("SELECT f.* FROM mw_artifacts a JOIN mw_cloud_files f USING(binding_id,file_id) WHERE artifact_id=?", (identity,))
            config = await tx.fetchone(
                "SELECT c.payload_json FROM mw_jobs j JOIN mw_config_versions c ON c.revision=j.config_revision WHERE job_id=?", (claim.job_id,)
            )
            aliases = json.loads(config[0]).get("strm", {}).get("url_parameters", {})
            query = source_query(aliases, {"file_id": row["pickcode"] or row["file_id"], "account": row["binding_id"], "file_name": row["name"]}) if row else {}
            grant, token = await self.grants.issue(identity, tx=tx, url_query=query)
            query = await self.grants.url_query(identity, grant, tx=tx)
            content = (playback_url(profile["base_url"], identity, grant, token, query) + "\n").encode()
        if not 0 < len(content) <= _MAX_STRM_BYTES:
            raise MediaWorkflowError("VALIDATION_ERROR", "invalid STRM content size")
        return content

    @staticmethod
    async def _pending(tx: SqlTransaction, artifact_id: str, key: str, old_key: str):
        return await tx.fetchone(
            f"""SELECT * FROM mw_operation_receipts WHERE kind IN ({_KINDS}) AND state IN ('prepared','dispatched','unknown')
                AND (json_extract(intent_json,'$.artifact_id')=?
                OR json_extract(intent_json,'$.path_key') IN (?,?)
                OR json_extract(intent_json,'$.old_path_key') IN (?,?)) LIMIT 1""",
            (artifact_id, key, old_key, key, old_key),
        )

    async def _load(self, operation_key: str) -> dict:
        receipt = await self.receipts.get(operation_key)
        assert receipt is not None
        return receipt

    @staticmethod
    async def _current_phase(tx: SqlTransaction, key: str) -> dict:
        row = await tx.fetchone("SELECT state,receipt_json FROM mw_operation_receipts WHERE operation_key=?", (key,))
        if row["state"] == "rejected":
            raise _conflict()
        return json.loads(row["receipt_json"] or "{}")

    @staticmethod
    def _discard_created_stage(fd: int, name: str, created: os.stat_result) -> None:
        # An interrupted write may leave bytes without a durable receipt.
        # Discard only the file opened with O_EXCL by this attempt.
        with suppress(OSError):
            current = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                os.unlink(name, dir_fd=fd)
                os.fsync(fd)

    async def _stage(self, claim: JobClaim, root: Path, pending: dict, content: bytes) -> None:
        intent = pending["intent"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            prior = await self._current_phase(tx, pending["operation_key"])
            replacing = intent["before_identity"] is not None
            if prior.get("identity"):
                if not replacing or prior.get("stage_directory") or prior.get("mapped"):
                    return
                # A receipt from before private replacement staging may already be installed.
                observed = self.inspect(root, intent["relative_path"])
                if observed and observed.identity == prior["identity"] and observed.digest == intent["digest"]:
                    return
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            with output_parent(root, intent["relative_path"], self.roots, create=True) as (fd, _):
                with staging_directory(fd, intent["temp"], create=replacing) as stage:
                    if replacing:
                        directory = os.fstat(stage)
                        prior["stage_directory"] = [directory.st_dev, directory.st_ino]
                    if not prior.get("identity"):
                        prior["identity"] = self._write_stage(stage, intent["temp"], content)
                    if replacing:
                        os.fsync(fd)
                await self._receipt_phase(tx, pending, prior)

    def _write_stage(self, fd: int, name: str, content: bytes) -> list[int]:
        try:
            descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        except FileExistsError:
            raise _conflict() from None
        with os.fdopen(descriptor, "wb") as file:
            data = os.fstat(file.fileno())
            try:
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
                os.fsync(fd)
            except OSError:
                self._discard_created_stage(fd, name, data)
                raise
        return [data.st_dev, data.st_ino]

    async def _install(self, claim: JobClaim, root: Path, pending: dict) -> None:
        intent = pending["intent"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            phase = await self._current_phase(tx, pending["operation_key"])
            if phase.get("mapped"):
                return
            with output_parent(root, intent["relative_path"], self.roots) as (fd, name):
                if _name_collision(fd, name):
                    raise _conflict()
                existing = _local(fd, name)
                if existing and existing.identity == phase["identity"] and existing.digest == intent["digest"]:
                    return
                await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                temp = intent["temp"]
                with staging_directory(fd, temp, identity=phase.get("stage_directory")) as stage:
                    staged = _local(stage, temp)
                    if stage != fd and staged is None:
                        # Resume old receipts whose private file was staged beside the target.
                        legacy = _local(fd, temp)
                        if legacy and legacy.identity == phase["identity"] and legacy.digest == intent["digest"]:
                            os.rename(temp, temp, src_dir_fd=fd, dst_dir_fd=stage)
                            os.fsync(stage)
                            os.fsync(fd)
                            staged = legacy
                    if not staged or staged.identity != phase["identity"] or staged.digest != intent["digest"]:
                        raise _conflict()
                    if existing:
                        if existing.digest != intent["before"] or existing.identity != intent["before_identity"] or stage == fd:
                            raise _conflict()
                        preserve_access(fd, name, existing.identity, stage, temp, staged.identity)
                        if _local(fd, name) != existing or _local(stage, temp) != staged:
                            raise _conflict()
                        os.replace(temp, name, src_dir_fd=stage, dst_dir_fd=fd)
                        os.fsync(stage)
                    else:
                        if intent["before"] is not None:
                            raise _conflict()
                        try:
                            os.link(temp, name, src_dir_fd=stage, dst_dir_fd=fd, follow_symlinks=False)
                        except FileExistsError:
                            raise _conflict() from None
                    os.fsync(fd)

    async def _count_committed(self, tx: SqlTransaction, claim: JobClaim, file_id: str, relative: str) -> None:
        # Consume the matching progress marker in the same transaction that confirms (or reuses) the mapping.
        await tx.execute(
            """UPDATE mw_job_steps
               SET checkpoint_json=json_remove(json_set(checkpoint_json,'$.committed_artifacts',
                       json_extract(checkpoint_json,'$.committed_artifacts')+1),'$.pending_artifact'),updated_at_ms=?
               WHERE job_id=? AND step_key=? AND state='running' AND json_extract(checkpoint_json,'$.pending_artifact.file_id')=?
                 AND json_extract(checkpoint_json,'$.pending_artifact.relative_path')=?""",
            (self.jobs.clock(), claim.job_id, f"write.{claim.attempt_no}", file_id, relative),
        )

    async def _confirm(self, claim: JobClaim, pending: dict) -> None:
        intent = pending["intent"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            phase = await self._current_phase(tx, pending["operation_key"])
            if phase.get("mapped"):
                await self._count_committed(tx, claim, intent["file_id"], intent["relative_path"])
                return
            actual = self.inspect(self._root(intent), intent["relative_path"])
            if not actual or actual.digest != intent["digest"] or actual.identity != phase["identity"]:
                raise _conflict()
            artifact = await tx.fetchone(
                """UPDATE mw_artifacts SET relative_path=?,absolute_path=?,path_key=?,content_sha256=?,state='committed',
                   operation_key=?,revision=revision+1,committed_at_ms=?
                   WHERE artifact_id=? RETURNING artifact_id,revision""",
                (
                    intent["relative_path"],
                    intent["absolute_path"],
                    intent["path_key"],
                    actual.digest,
                    pending["operation_key"],
                    self.jobs.clock(),
                    intent["artifact_id"],
                ),
            )
            await self._receipt_phase(tx, pending, {**phase, **self._outcome(artifact["artifact_id"], artifact["revision"], actual.identity), "mapped": True})
            await self._count_committed(tx, claim, intent["file_id"], intent["relative_path"])

    async def _finish(self, claim: JobClaim, root: Path, pending: dict) -> dict:
        intent = pending["intent"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            row = await tx.fetchone("SELECT receipt_json,state FROM mw_operation_receipts WHERE operation_key=?", (pending["operation_key"],))
            phase = json.loads(row["receipt_json"])
            if row["state"] == "confirmed":
                return phase
            if intent["old_path"] and intent["old_identity"]:
                removed = self._unlink_owned(Path(intent.get("old_output_root", root)), intent["old_path"], intent["old_digest"], intent["old_identity"])
                if not removed:
                    phase["preserved_old_path"] = True
            self._clear_stage(root, intent, phase)
            phase.pop("stage_directory", None)
            await self._receipt_phase(tx, pending, phase, confirmed=True)
            return phase

    async def remove(
        self,
        claim: JobClaim,
        profile: dict,
        file_id: str,
        expected: dict,
        operation_key: str,
        grants: GrantService,
        *,
        replacement: dict | None = None,
    ) -> dict:
        root = self._root(expected) if "absolute_path" in expected else Path(profile["output_root"])
        safe_output_path(root, expected["relative_path"], self.roots)
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            existing = await tx.fetchone("SELECT * FROM mw_operation_receipts WHERE operation_key=?", (operation_key,))
            if existing:
                if existing["job_id"] != claim.job_id or existing["kind"] != "remove_strm":
                    raise _conflict()
                if existing["state"] == "confirmed":
                    return json.loads(existing["receipt_json"])
            else:
                await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                artifact = await tx.fetchone(
                    """SELECT a.*,r.receipt_json FROM mw_artifacts a JOIN mw_operation_receipts r USING(operation_key)
                       WHERE profile_id=? AND a.binding_id=? AND file_id=? AND a.state='committed'""",
                    (profile["profile_id"], profile["binding_id"], file_id),
                )
                if not artifact or any(artifact[name] != value for name, value in expected.items()):
                    raise MediaWorkflowError("PLAN_STALE", "managed STRM changed after cleanup preview")
                if await self._pending(tx, artifact["artifact_id"], artifact["path_key"], artifact["path_key"]):
                    raise MediaWorkflowError("STRM_MAPPING_PENDING", "another STRM operation owns this path", retryable=True)
                observed = self.inspect(root, artifact["relative_path"])
                old = json.loads(artifact["receipt_json"] or "{}")
                if observed and (observed.digest != artifact["content_sha256"] or old.get("identity") and observed.identity != old["identity"]):
                    raise _conflict()
                intent = {
                    **expected,
                    "binding_id": profile["binding_id"],
                    "profile_id": profile["profile_id"],
                    "file_id": file_id,
                    "path_key": artifact["path_key"],
                    "output_root": str(root),
                    "identity": observed.identity if observed else None,
                }
                if replacement is not None:
                    intent["replacement"] = replacement
                await self.jobs.checkpoint_in(tx, claim, "artifacts", {})
                await self.receipts.prepare_in(tx, operation_key, claim.job_id, "artifacts", "remove_strm", intent, intent["content_sha256"])
                await tx.execute("UPDATE mw_operation_receipts SET state='dispatched' WHERE operation_key=?", (operation_key,))
        pending = await self._load(operation_key)
        try:
            return await self._apply_removal(claim, pending, grants)
        except MediaWorkflowError as exc:
            if exc.code in {"PATH_CONFLICT", "PATH_OUTSIDE_ALLOWED_ROOT"}:
                await self._reject_uninstalled(claim, pending)
            raise

    async def _apply_removal(self, claim: JobClaim, pending: dict, grants: GrantService) -> dict:
        intent = pending["intent"]
        root = Path(intent["output_root"])
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            row = await tx.fetchone("SELECT state,receipt_json FROM mw_operation_receipts WHERE operation_key=?", (pending["operation_key"],))
            if row["state"] == "confirmed":
                return json.loads(row["receipt_json"])
            current = self.inspect(root, intent["relative_path"])
            if current:
                await self.jobs.assert_fence(tx, claim, for_dispatch=True)
                if replacement := intent.get("replacement"):
                    await self._verify_replacement_in(tx, intent, replacement)
                if not intent["identity"] or not self._unlink_owned(root, intent["relative_path"], intent["content_sha256"], intent["identity"]):
                    raise _conflict()
            await grants.revoke(intent["artifact_id"], tx=tx)
            await tx.execute(
                """UPDATE mw_artifacts SET state='revoked',revision=revision+1,operation_key=?,
                   relative_path=?,path_key=? WHERE artifact_id=?""",
                (pending["operation_key"], ".revoked/" + intent["artifact_id"], "revoked:" + intent["artifact_id"], intent["artifact_id"]),
            )
            result = {"artifact_id": intent["artifact_id"], "changed": True, "revision": intent["revision"] + 1, "relative_path": intent["relative_path"]}
            await self._receipt_phase(tx, pending, result, confirmed=True)
            return result

    async def _verify_replacement_in(self, tx, intent, replacement):
        row = await tx.fetchone(
            """SELECT a.* FROM mw_artifacts a WHERE a.artifact_id=? AND a.state='committed' AND a.binding_id=? AND a.file_id=?
               AND EXISTS(SELECT 1 FROM mw_playback_grants g WHERE g.artifact_id=a.artifact_id AND g.revoked_at_ms IS NULL
                          AND (g.expires_at_ms IS NULL OR g.expires_at_ms>?))""",
            (replacement["artifact_id"], intent["binding_id"], intent["file_id"], self.jobs.clock()),
        )
        if row is None or any(row[key] != value for key, value in replacement.items()):
            raise MediaWorkflowError("PATH_CONFLICT", "新映射产物或播放授权已变化，保留原 STRM")
        observed = self.inspect(self._root(dict(row)), row["relative_path"])
        if observed is None or observed.digest != row["content_sha256"]:
            raise MediaWorkflowError("PATH_CONFLICT", "新映射产物已变化，保留原 STRM")

    async def reconcile(self, claim: JobClaim) -> None:
        """Confirm already-observable mutations under a replacement lease."""
        rows = await self.db.fetchall(
            f"""SELECT operation_key FROM mw_operation_receipts WHERE job_id=? AND kind IN ({_KINDS})
                AND state IN ('prepared','dispatched','unknown') ORDER BY operation_key""",
            (claim.job_id,),
        )
        for row in rows:
            pending = await self._load(row["operation_key"])
            intent = pending["intent"]
            if pending["kind"] == "remove_strm":
                root = Path(intent["output_root"])
                if self.inspect(root, intent["relative_path"]) is None and self.grants:
                    await self._apply_removal(claim, pending, self.grants)
                else:
                    await self._reject_uninstalled(claim, pending)
                continue
            root = self._root(intent)
            checkpoint = pending["receipt"] or {}
            try:
                observed = self.inspect(root, intent["relative_path"])
            except MediaWorkflowError as exc:
                if exc.code not in {"PATH_CONFLICT", "PATH_OUTSIDE_ALLOWED_ROOT"}:
                    raise
                observed = None
            if checkpoint.get("mapped") or (observed and observed.digest == intent["digest"] and observed.identity == checkpoint.get("identity")):
                await self._confirm(claim, pending)
                await self._finish(claim, root, pending)
            else:
                await self._reject_uninstalled(claim, pending)

    async def _reject_uninstalled(self, claim: JobClaim, pending: dict) -> None:
        intent = pending["intent"]
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            latest = await tx.fetchone("SELECT state,receipt_json FROM mw_operation_receipts WHERE operation_key=?", (pending["operation_key"],))
            if latest["state"] not in {"prepared", "dispatched", "unknown"}:
                return
            phase = json.loads(latest["receipt_json"] or "{}")
            if phase.get("mapped"):
                return
            if phase.get("identity") and intent.get("temp"):
                root = self._root(intent)
                try:
                    destination = self.inspect(root, intent["relative_path"])
                except MediaWorkflowError:
                    destination = None
                if destination and destination.digest == intent["digest"] and destination.identity == phase["identity"]:
                    return
                self._clear_stage(root, intent, phase)
            await tx.execute(
                "UPDATE mw_artifacts SET state='missing',revision=revision+1 WHERE operation_key=? AND state='writing'",
                (pending["operation_key"],),
            )
            await tx.execute(
                """UPDATE mw_operation_receipts SET state='rejected',receipt_json='{"changed":false}',updated_at_ms=?
                   WHERE operation_key=?""",
                (self.jobs.clock(), pending["operation_key"]),
            )

    @staticmethod
    def _root(intent: dict) -> Path:
        root = Path(intent["absolute_path"])
        for _ in Path(intent["relative_path"]).parts:
            root = root.parent
        return root

    def _clear_stage(self, root: Path, intent: dict, phase: dict) -> None:
        temp = intent["temp"]
        self._unlink_owned(root, str(Path(intent["relative_path"]).with_name(temp)), intent["digest"], phase["identity"])
        if directory := phase.get("stage_directory"):
            # A moved or replaced staging directory no longer belongs to this receipt.
            with suppress(FileNotFoundError, MediaWorkflowError), output_parent(root, intent["relative_path"], self.roots) as (fd, _):
                with staging_directory(fd, temp, identity=directory) as stage:
                    owned = _local(stage, temp)
                    if owned and owned.identity == phase["identity"] and owned.digest == intent["digest"]:
                        os.unlink(temp, dir_fd=stage)
                        os.fsync(stage)
                remove_staging_directory(fd, temp, directory)

    def _unlink_owned(self, root: Path, relative: str, digest: str, identity: list[int]) -> bool:
        try:
            with output_parent(root, relative, self.roots) as (fd, name):
                current = _local(fd, name)
                if current is None:
                    return True
                if current.digest != digest or current.identity != identity:
                    return False
                os.unlink(name, dir_fd=fd)
                os.fsync(fd)
                return True
        except FileNotFoundError:
            return True
        except MediaWorkflowError:
            return False

    async def _receipt_phase(self, tx: SqlTransaction, pending: dict, data: dict, *, confirmed: bool = False) -> None:
        await tx.execute(
            "UPDATE mw_operation_receipts SET receipt_json=?,state=?,updated_at_ms=? WHERE operation_key=?",
            (json.dumps(data, sort_keys=True), "confirmed" if confirmed else "dispatched", self.jobs.clock(), pending["operation_key"]),
        )

    @staticmethod
    def _outcome(artifact_id: str, revision: int, identity: list[int], *, changed: bool = True) -> dict:
        return {"artifact_id": artifact_id, "revision": revision, "identity": identity, "changed": changed}
