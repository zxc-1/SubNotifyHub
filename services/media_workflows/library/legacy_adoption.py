"""Keep imported STRM paths intact, with verified source evidence and encrypted rollback bytes."""

import base64
import hashlib
import json
import os
import stat
from pathlib import Path
from sqlite3 import Row
from urllib.parse import parse_qsl, urlsplit

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CloudEntry, JobClaim, PlanAction
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.db import SqlTransaction
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.legacy_import import LegacyImportService
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import PlanStore
from services.media_workflows.stores.secrets import SecretsStore
from services.media_workflows.strm.grants import GrantService
from services.media_workflows.strm.paths import output_parent, path_key, safe_output_path
from services.media_workflows.strm.writer import ArtifactWriter

_BACKUP = "legacy_strm_backup"
_MAX_BYTES = 64 * 1024


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _backup_step(operation_key: str) -> str:
    return "legacy_backup_" + _sha(operation_key.encode())[:24]


def _artifact_conflict() -> MediaWorkflowError:
    return MediaWorkflowError("LEGACY_ARTIFACT_UNPROVEN", "旧 STRM 文件缺少可核验的同实例自有文件证据")


def _path_conflict() -> MediaWorkflowError:
    return MediaWorkflowError("PATH_CONFLICT", "该 STRM 路径已由其他文件或操作占用")


def _playback_query_fields(query: str, parameters: dict) -> tuple[dict, dict]:
    """Return (configured parameter names, parsed query fields); ValueError means the query is not ours."""
    configured = {
        "file_id": parameters.get("file_id", "fid"),
        "pickcode": parameters.get("pickcode", "pickcode"),
        "account": parameters.get("account", "uid"),
    }
    pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, max_num_fields=10)
    fields = dict(pairs)
    # Older native exports used fid/uid. MediaHelp defaults to fileId/account.
    for field, alias in (("file_id", "fileId"), ("account", "account")):
        if field not in parameters and alias in fields and alias not in configured.values():
            if configured[field] in fields:
                raise ValueError
            configured[field] = alias
    if len(fields) != len(pairs) or set(fields) - set(configured.values()):
        raise ValueError
    return configured, fields


class LegacyAdoption:
    def __init__(
        self,
        imports: LegacyImportService,
        plans: PlanStore,
        writer: ArtifactWriter,
        drive: MediaDrivePort,
        grants: GrantService,
        secrets: SecretsStore,
        jobs: JobStore,
    ) -> None:
        self.imports = imports
        self.plans = plans
        self.writer = writer
        self.drive = drive
        self.grants = grants
        self.secrets = secrets
        self.jobs = jobs
        self.db = plans.db

    async def check_subject_in(self, tx: SqlTransaction, import_id: str, revision: int, profile_id: str) -> dict:
        job, document = await self.imports._document(tx, import_id)
        if job["state"] != "succeeded" or job["revision"] != revision:
            raise MediaWorkflowError("PLAN_STALE", "旧导入预览版本已变化")
        link = await tx.fetchone(
            """SELECT 1 FROM mw_legacy_links WHERE source_instance_id=? AND local_id=? AND entity_kind='strm_profile'""",
            (document["source_instance_id"], profile_id),
        )
        if not link:
            raise MediaWorkflowError("NOT_FOUND", "STRM 配置未由该来源实例导入")
        return document

    def _read(self, profile: dict, relative: str) -> tuple[bytes, list[int]]:
        root = Path(profile["output_root"])
        if not relative.casefold().endswith(".strm"):
            raise _artifact_conflict()
        safe_output_path(root, relative, self.writer.roots)
        try:
            with output_parent(root, relative, self.writer.roots) as (parent_fd, name):
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
                with os.fdopen(fd, "rb") as source:
                    info = os.fstat(source.fileno())
                    if not stat.S_ISREG(info.st_mode):
                        raise _artifact_conflict()
                    data = source.read(_MAX_BYTES + 1)
        except OSError as exc:
            raise _artifact_conflict() from exc
        if not data or len(data) > _MAX_BYTES:
            raise _artifact_conflict()
        return data, [info.st_dev, info.st_ino]

    async def _own_file(self, profile: dict, file_id: str) -> CloudEntry:
        binding, root = profile["binding_id"], profile["cloud_root_id"]
        entry = await self.drive.stat(binding, file_id)
        if entry.binding_id != binding or entry.file_id != file_id or entry.is_dir:
            raise _artifact_conflict()
        parent = entry.parent_id
        visited = set()
        while parent != root and parent not in visited and len(visited) < 128:
            visited.add(parent)
            ancestor = await self.drive.stat(binding, parent)
            if (ancestor.binding_id, ancestor.file_id, ancestor.is_dir) != (binding, parent, True):
                raise _artifact_conflict()
            parent = ancestor.parent_id
        if parent != root:
            raise _artifact_conflict()
        root_entry = await self.drive.stat(binding, root)
        if (root_entry.binding_id, root_entry.file_id, root_entry.is_dir) != (binding, root, True):
            raise _artifact_conflict()
        return entry

    @staticmethod
    def _check_url(content: bytes, playback: dict, entry: CloudEntry) -> None:
        try:
            lines = content.decode("utf-8-sig").splitlines()
            if len(lines) != 1 or lines[0].strip() != lines[0]:
                raise ValueError
            url = urlsplit(lines[0])
            old = urlsplit(playback["base_url"])
            if not old.hostname or old.scheme not in {"http", "https"} or (url.scheme, url.netloc) != (old.scheme, old.netloc):
                raise ValueError
            paths = {old.path.rstrip("/") + suffix for suffix in ("/videoPlayUrl", "/stream")}
            if url.path not in paths or url.fragment or url.username or url.password:
                raise ValueError
            parameters = playback.get("query_parameters", {})
            configured, fields = _playback_query_fields(url.query, parameters)
            file_value, pickcode = fields.get(configured["file_id"]), fields.get(configured["pickcode"])
            if not (file_value or pickcode):
                raise ValueError
            if file_value is not None and file_value != entry.file_id or pickcode is not None and pickcode != entry.pickcode:
                raise ValueError
            account = playback.get("account_id")
            if account is not None and fields.get(configured["account"]) != account:
                raise ValueError
            if account is None and configured["account"] in fields:
                raise ValueError
        except (ValueError, UnicodeError, KeyError, TypeError) as exc:
            raise _artifact_conflict() from exc

    async def handle_preview(self, execution: JobExecution) -> JobOutcome:
        request = execution.job["input"]
        claim = execution.claim
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            if existing := await tx.fetchone("SELECT plan_id FROM mw_plans WHERE job_id=? AND kind='strm_adopt'", (claim.job_id,)):
                return JobOutcome("succeeded", {"plan_id": existing[0]})
            document = await self.check_subject_in(tx, request["import_id"], request["expected_revision"], request["profile_id"])
            profile = await self.imports.strm.get(request["profile_id"], tx=tx)
        await self.drive.verify_binding(profile["binding_id"])
        actions, conflicts, backups = [], [], {}
        original = await self._previous(request["original_plan_id"], request) if request["direction"] == "rollback" else {}
        for relative in request["relative_paths"]:
            try:
                applied = await self._applied_action(profile, relative, request)
                if applied is not None:
                    before, reference = applied
                elif request["direction"] == "adopt":
                    before, reference = await self._adopt_before(profile, relative, document, request["import_id"])
                else:
                    before, reference, backup = await self._rollback_before(profile, relative, original)
                    backups[relative] = backup
                ordinal = len(actions)
                operation_key = "legacy_strm_" + _sha(f"{claim.job_id}:{relative}:{request['direction']}".encode())
                actions.append(
                    PlanAction(
                        f"action_{ordinal}",
                        "skip" if applied is not None else "adopt_strm",
                        reference,
                        before,
                        {"relative_path": relative, "direction": request["direction"]},
                        operation_key,
                        ordinal,
                    )
                )
            except MediaWorkflowError as exc:
                conflicts.append({"relative_path": relative, "code": exc.code})
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            plan_id = await self.plans.create_in(
                tx,
                job_id=claim.job_id,
                kind="strm_adopt",
                binding_id=profile["binding_id"],
                config_revision=job["config_revision"],
                inputs={**request, "profile_revision": profile["revision"], "backup_sources": backups},
                actions=actions,
                conflicts=conflicts,
            )
        return JobOutcome("succeeded", {"plan_id": plan_id})

    async def _confirmed_write(self, profile: dict, relative: str, import_id: str, direction: str, original_plan_id: str | None = None) -> Row | None:
        return await self.db.fetchone(
            """SELECT a.artifact_id,a.file_id,a.revision,a.content_sha256,a.path_key,a.operation_key,p.plan_id,r.receipt_json
               FROM mw_artifacts a JOIN mw_plan_actions x ON x.operation_key=a.operation_key
               JOIN mw_plans p ON p.plan_id=x.plan_id JOIN mw_operation_receipts r ON r.operation_key=x.operation_key
               WHERE a.profile_id=? AND a.binding_id=? AND a.relative_path=? AND a.state=?
                 AND x.kind='adopt_strm' AND x.state='confirmed' AND p.kind='strm_adopt' AND r.kind='adopt_strm' AND r.state='confirmed'
                 AND json_extract(p.input_json,'$.inputs.profile_id')=a.profile_id
                 AND json_extract(p.input_json,'$.inputs.import_id')=? AND json_extract(p.input_json,'$.inputs.direction')=?
                 AND (? IS NULL OR json_extract(p.input_json,'$.inputs.original_plan_id')=?)""",
            (
                profile["profile_id"],
                profile["binding_id"],
                relative,
                "committed" if direction == "adopt" else "revoked",
                import_id,
                direction,
                original_plan_id,
                original_plan_id,
            ),
        )

    @staticmethod
    def _check_written_file(row: Row, path: Path, digest: str, file_identity: list[int]) -> None:
        if row["path_key"] != path_key(path) or digest != row["content_sha256"]:
            raise MediaWorkflowError("PLAN_STALE", "原计划处理过的 STRM 内容或路径已变化")
        if file_identity != json.loads(row["receipt_json"] or "{}").get("identity"):
            raise _path_conflict()

    async def _applied_action(self, profile: dict, relative: str, request: dict) -> tuple[dict, dict] | None:
        direction = request["direction"]
        row = await self._confirmed_write(profile, relative, request["import_id"], direction, request.get("original_plan_id"))
        if row is None:
            return None
        path = safe_output_path(Path(profile["output_root"]), relative, self.writer.roots)
        content, file_identity = self._read(profile, relative)
        self._check_written_file(row, path, _sha(content), file_identity)
        if direction == "adopt":
            await self._own_file(profile, row["file_id"])
            fields = dict(parse_qsl(urlsplit(content.decode("utf-8").strip()).query))
            await self.grants.validate(row["artifact_id"], fields.get("grant", ""), fields.get("token", ""))
        before = {key: row[key] for key in ("plan_id", "artifact_id", "revision", "content_sha256")}
        return before, {"binding_id": profile["binding_id"], "file_id": row["file_id"]}

    async def _adopt_before(self, profile: dict, relative: str, document: dict, import_id: str) -> tuple[dict, dict]:
        matches = [
            row
            for row in document["legacy_artifacts"]
            if row.get("relative_path") == relative
            and row.get("binding_id") == profile["binding_id"]
            and row.get("source_instance_id", document["source_instance_id"]) == document["source_instance_id"]
        ]
        if len(matches) != 1 or not isinstance(matches[0].get("file_id"), str):
            raise _artifact_conflict()
        mapping = matches[0]
        file_id = mapping["file_id"]
        identity = await self._own_file(profile, file_id)
        content, file_identity = self._read(profile, relative)
        self._check_url(content, document["legacy_playback"], identity)
        digest = _sha(content)
        if mapping.get("content_sha256") and mapping["content_sha256"] != digest:
            raise _artifact_conflict()
        path = safe_output_path(Path(profile["output_root"]), relative, self.writer.roots)
        current = await self.db.fetchall(
            """SELECT artifact_id FROM mw_artifacts WHERE path_key=? OR (profile_id=? AND file_id=?)""",
            (path_key(path), profile["profile_id"], file_id),
        )
        before = {"legacy_digest": digest, "file_identity": file_identity, "source_instance_id": document["source_instance_id"]}
        if current:
            restored = await self._confirmed_write(profile, relative, import_id, "rollback")
            if len(current) != 1 or not restored or current[0]["artifact_id"] != restored["artifact_id"] or restored["file_id"] != file_id:
                raise _path_conflict()
            self._check_written_file(restored, path, digest, file_identity)
            before["previous_artifact"] = {key: restored[key] for key in ("artifact_id", "revision", "operation_key", "content_sha256")} | {"state": "revoked"}
        return before, {"binding_id": profile["binding_id"], "file_id": file_id}

    async def _previous(self, plan_id: str, request: dict) -> dict:
        plan = await self.plans.get(plan_id)
        if (
            plan["kind"] != "strm_adopt"
            or plan["inputs"]["direction"] != "adopt"
            or plan["inputs"]["profile_id"] != request["profile_id"]
            or plan["inputs"]["import_id"] != request["import_id"]
            or not plan["execution_job_id"]
        ):
            raise _artifact_conflict()
        actions = {}
        cursor = None
        while True:
            page = await self.plans.actions(plan_id, cursor=cursor, limit=100)
            for action in page["items"]:
                if action["state"] == "confirmed":
                    actions[action["after"]["relative_path"]] = action
            cursor = page["next_cursor"]
            if cursor is None:
                return {"execution_job_id": plan["execution_job_id"], "actions": actions}

    async def _repair_preserves_adoption(self, current: Row, original_job: str, original_operation: str) -> bool:
        adopted = await self.writer.receipts.get(original_operation)
        if not adopted or adopted["job_id"] != original_job or (adopted["kind"], adopted["state"]) != ("adopt_strm", "confirmed"):
            return False
        subject = {key: current[key] for key in ("artifact_id", "profile_id", "binding_id", "file_id", "relative_path", "absolute_path", "path_key")}
        subject["digest"] = current["content_sha256"]
        adoption = adopted["receipt"] or {}
        start = adoption.get("revision")
        if (
            type(start) is not int
            or start >= current["revision"]
            or adoption.get("artifact_id") != current["artifact_id"]
            or any(adopted["intent"].get(key) != value for key, value in subject.items())
        ):
            return False

        # Receipts from earlier releases already record the resulting revision and installed inode.
        # Every intervening revision must be a confirmed repair of the missing path with unchanged content.
        repairs = await self.db.fetchall(
            """SELECT r.operation_key,r.intent_json,json_extract(r.receipt_json,'$.revision') AS revision
               FROM mw_operation_receipts r JOIN mw_jobs j USING(job_id)
               WHERE r.kind='write_strm' AND r.state='confirmed' AND j.kind='strm.repair'
                 AND r.binding_id=? AND r.request_digest=? AND json_extract(r.receipt_json,'$.artifact_id')=?
                 AND json_extract(r.receipt_json,'$.revision') BETWEEN ? AND ? ORDER BY revision""",
            (current["binding_id"], subject["digest"], current["artifact_id"], start + 1, current["revision"]),
        )
        if len(repairs) != current["revision"] - start or repairs[-1]["operation_key"] != current["operation_key"]:
            return False
        for revision, repair in enumerate(repairs, start=start + 1):
            intent = json.loads(repair["intent_json"])
            if (
                repair["revision"] != revision
                or intent.get("before") is not None
                or intent.get("old_path") is not None
                or intent.get("old_path_key") != subject["path_key"]
                or any(intent.get(key) != value for key, value in subject.items())
            ):
                return False
        return True

    async def _rollback_before(self, profile: dict, relative: str, original: dict) -> tuple[dict, dict, dict]:
        action = original["actions"].get(relative)
        if action is None:
            raise _artifact_conflict()
        file_id = action["file_ref"]["file_id"]
        current = await self.db.fetchone(
            """SELECT a.*,r.receipt_json FROM mw_artifacts a
               JOIN mw_operation_receipts r ON r.operation_key=a.operation_key AND r.state='confirmed'
               WHERE a.profile_id=? AND a.binding_id=? AND a.file_id=? AND a.relative_path=? AND a.state='committed'""",
            (profile["profile_id"], profile["binding_id"], file_id, relative),
        )
        if current is None or (
            current["operation_key"] != action["operation_key"]
            and not await self._repair_preserves_adoption(current, original["execution_job_id"], action["operation_key"])
        ):
            raise MediaWorkflowError("PLAN_STALE", "已接管文件或归属已发生变化")
        content, file_identity = self._read(profile, relative)
        path = safe_output_path(Path(profile["output_root"]), relative, self.writer.roots)
        self._check_written_file(current, path, _sha(content), file_identity)
        backup = await self._backup_from_job(original["execution_job_id"], action["operation_key"])
        if backup is None:
            raise _artifact_conflict()
        before = {key: current[key] for key in ("artifact_id", "revision", "content_sha256")}
        return {**before, "legacy_digest": action["before"]["legacy_digest"], "file_identity": file_identity}, action["file_ref"], backup

    async def _backup_from_job(self, job_id: str, operation_key: str) -> dict | None:
        row = await self.db.fetchone(
            "SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key=?",
            (job_id, _backup_step(operation_key)),
        )
        return json.loads(row[0])["backup"] if row else None

    async def _execution_source(self, claim: JobClaim, profile: dict, action: dict, digest: str) -> tuple[list[int], bool]:
        frozen = action["before"].get("file_identity")
        receipt = await self.db.fetchone(
            """SELECT intent_json FROM mw_operation_receipts WHERE job_id=? AND operation_key=?
               AND kind='adopt_strm' AND state IN ('prepared','dispatched','unknown','confirmed')""",
            (claim.job_id, action["operation_key"]),
        )
        if receipt is not None:
            # An older plan can resume after its writer durably reserved this exact file.
            intent = json.loads(receipt["intent_json"])
            subject = {
                "profile_id": profile["profile_id"],
                "binding_id": profile["binding_id"],
                "file_id": action["file_ref"]["file_id"],
                "relative_path": action["after"]["relative_path"],
                "before": digest,
            }
            original = intent.get("before_identity")
            if any(intent.get(key) != value for key, value in subject.items()) or (frozen is not None and original != frozen):
                raise MediaWorkflowError("PLAN_STALE", "STRM 操作回执与原预览不一致")
            frozen = original
        if not isinstance(frozen, list) or len(frozen) != 2 or any(type(part) is not int for part in frozen):
            raise MediaWorkflowError("PLAN_STALE", "旧预览缺少原文件身份，请重新预览")
        return frozen, receipt is not None

    async def _put_backup(self, claim: JobClaim, profile: dict, action: dict, document: dict, original: list[int], reserved: bool) -> None:
        operation = action["operation_key"]
        backup = await self._backup_from_job(claim.job_id, operation)
        if reserved:
            if backup is None:
                raise _artifact_conflict()
            return
        relative = action["after"]["relative_path"]
        content, identity = self._read(profile, relative)
        if _sha(content) != action["before"]["legacy_digest"]:
            raise MediaWorkflowError("PLAN_STALE", "旧 STRM 已在预览后被修改")
        if original != identity:
            raise _path_conflict()
        entry = await self._own_file(profile, action["file_ref"]["file_id"])
        self._check_url(content, document["legacy_playback"], entry)
        if backup is not None:
            return
        owner = f"legacy:{profile['profile_id']}:{operation}"
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            secret_ref = await self.secrets.put(
                {"bytes_b64": base64.b64encode(content).decode("ascii")}, purpose=_BACKUP, owner_ref=owner, created_at_ms=self.jobs.clock(), tx=tx
            )
            await tx.execute(
                """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,pickcode,modified_at_ms,verified_at_ms,state)
                   VALUES (?,?,?,?,0,?,?,?,?,?,'present') ON CONFLICT(binding_id,file_id) DO UPDATE SET
                   parent_id=excluded.parent_id,name=excluded.name,size=excluded.size,sha1=excluded.sha1,pickcode=excluded.pickcode,
                   modified_at_ms=excluded.modified_at_ms,verified_at_ms=excluded.verified_at_ms,state='present'""",
                (entry.binding_id, entry.file_id, entry.parent_id, entry.name, entry.size, entry.sha1, entry.pickcode, entry.modified_at_ms, self.jobs.clock()),
            )
            await self.jobs.checkpoint_in(
                tx,
                claim,
                _backup_step(operation),
                {"state": "confirmed", "backup": {"secret_ref": secret_ref, "owner_ref": owner}},
            )

    async def _actions(self, plan_id: str):
        cursor = None
        while True:
            page = await self.plans.actions(plan_id, cursor=cursor, limit=100)
            for action in page["items"]:
                yield action
            cursor = page["next_cursor"]
            if cursor is None:
                return

    async def _project(self, claim: JobClaim, plan: dict, action: dict, *, rollback: bool) -> None:
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim)
            if rollback:
                restore = action["before"]
                artifact = await tx.fetchone(
                    "SELECT operation_key,state,content_sha256 FROM mw_artifacts WHERE artifact_id=?",
                    (restore["artifact_id"],),
                )
                if not artifact or artifact["operation_key"] != action["operation_key"] or artifact["content_sha256"] != restore["legacy_digest"]:
                    raise MediaWorkflowError("PLAN_STALE", "回滚对应的 STRM 路径归属已变化")
                if artifact["state"] != "revoked":
                    await self.grants.revoke(restore["artifact_id"], tx=tx)
                    await tx.execute("UPDATE mw_artifacts SET state='revoked',revision=revision+1 WHERE artifact_id=?", (restore["artifact_id"],))
            await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], "confirmed")

    async def execute_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        claim = execution.claim
        inputs = plan["inputs"]
        profile = await self.imports.strm.get(inputs["profile_id"])
        async with self.db.transaction() as tx:
            document = await self.check_subject_in(tx, inputs["import_id"], inputs["expected_revision"], profile["profile_id"])
        rollback = inputs["direction"] == "rollback"
        errors = []
        completed = 0
        skipped = 0
        async for action in self._actions(plan["plan_id"]):
            if action["state"] == "confirmed":
                completed += 1
                continue
            if action["state"] == "skipped":
                skipped += 1
                continue
            relative = action["after"]["relative_path"]
            before, key, file_id = action["before"], action["operation_key"], action["file_ref"]["file_id"]
            try:
                if action["kind"] == "skip":
                    if await self._applied_action(profile, relative, inputs) != (before, action["file_ref"]):
                        raise MediaWorkflowError("PLAN_STALE", "上次处理该 STRM 的记录已变化")
                    async with self.db.transaction() as tx:
                        await self.jobs.assert_fence(tx, claim)
                        await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], "skipped")
                    skipped += 1
                    continue
                digest = before["content_sha256"] if rollback else before["legacy_digest"]
                file_identity, reserved = await self._execution_source(claim, profile, action, digest)
                if rollback:
                    reference = inputs["backup_sources"][relative]
                    sealed = await self.secrets.get(reference["secret_ref"], purpose=_BACKUP, owner_ref=reference["owner_ref"], now_ms=self.jobs.clock())
                    content = base64.b64decode(sealed["bytes_b64"], validate=True)
                    if _sha(content) != before["legacy_digest"]:
                        raise _artifact_conflict()
                    expected = {name: before[name] for name in ("artifact_id", "revision", "content_sha256")}
                else:
                    await self._put_backup(claim, profile, action, document, file_identity, reserved)
                    expected = before.get("previous_artifact", {"artifact_id": None})
                    content = None
                await self.writer.write(
                    claim, profile, file_id, relative, content, operation_key=key, adopt_digest=digest, adopt_identity=file_identity, expected=expected
                )
                await self._project(claim, plan, action, rollback=rollback)
                completed += 1
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT"}:
                    raise
                if exc.code == "STRM_MAPPING_PENDING":
                    return JobOutcome("reconciling", {"completed": completed}, code=exc.code)
                async with self.db.transaction() as tx:
                    await self.jobs.assert_fence(tx, claim)
                    await self.plans.action_state_in(tx, plan["plan_id"], action["action_id"], "failed", error_code=exc.code)
                errors.append({"relative_path": relative, "code": exc.code})
        result = {"direction": inputs["direction"], "completed": completed, "skipped": skipped, "errors": errors}
        state = ("partial_success" if completed or skipped else "failed") if errors else "succeeded"
        return JobOutcome(state, result, code=errors[0]["code"] if errors else None)

    async def reconcile_plan(self, execution: JobExecution, plan: dict) -> JobOutcome:
        claim = execution.claim
        await self.writer.reconcile(claim)
        async for action in self._actions(plan["plan_id"]):
            if action["state"] == "confirmed":
                continue
            op = await self.db.fetchone("SELECT state FROM mw_operation_receipts WHERE operation_key=? AND job_id=?", (action["operation_key"], claim.job_id))
            if op and op["state"] == "confirmed":
                await self._project(claim, plan, action, rollback=plan["inputs"]["direction"] == "rollback")
        if await self.jobs.has_unresolved(claim):
            return JobOutcome("waiting_review", code="OPERATION_OUTCOME_UNKNOWN")
        async with self.db.transaction() as tx:
            row = await self.jobs.assert_fence(tx, claim)
        if row["cancel_requested_at_ms"] is not None:
            return JobOutcome("cancelled")
        if row["error_code"] == "TASK_TIMEOUT":
            return JobOutcome("failed", code="TASK_TIMEOUT")
        return JobOutcome("queued")
