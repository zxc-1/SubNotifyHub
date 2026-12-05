"""Manage definitions and orchestrate automatic work through existing durable jobs."""

import json
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import PurePosixPath
from uuid import uuid4

from pydantic import TypeAdapter, ValidationError

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.plans import _fresh
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand, JobReceipt
from domain.media_workflows.share_links import account_share_credential
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.automation_models import AutoSaveCreate, AutoSaveDefinition, Definition, filename_pattern, renamed_file
from services.media_workflows.config import AutoSaveDefaults
from services.media_workflows.cursors import decode_cursor, encode_cursor
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.share_analysis import _credential
from services.media_workflows.library.verification import directory_entries
from services.media_workflows.stores.events import timestamp
from services.media_workflows.stores.job_errors import recorded_error_code
from services.media_workflows.stores.plans import COMPLETE_SHARE_MANIFEST_SQL, execution_key
from services.media_workflows.stores.strm import StrmStore
from services.media_workflows.strm.generator import Mapping, cloud_parents, resolve_mapping

_DEFINITIONS = TypeAdapter(Definition)
_SELECT = """SELECT t.*,s.enabled,CASE WHEN s.enabled=1 AND s.next_run_at_ms>=0
             AND (SELECT scheduler_paused FROM mw_runtime_control WHERE singleton=1)=0
             THEN s.next_run_at_ms END AS next_run_at_ms
             FROM mw_automation_tasks t JOIN mw_schedules s USING(schedule_id)"""
_PAUSE_MS = 1000


def _view(row) -> dict:
    fields = json.loads(row["definition_json"])
    fields["source_configured"] = fields.pop("secret_ref", None) is not None
    meta = {"task_id": row["task_id"], "revision": row["revision"], "next_run_at": timestamp(row["next_run_at_ms"]), "archived": bool(row["archived"])}
    return {**fields, **meta}


def _key(*parts) -> str:
    return sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class AutomationTasks:
    def __init__(self, db, jobs, requests, schedules, plans, analysis, secrets, drive):
        self.db = db
        self.jobs = jobs
        self.requests = requests
        self.schedules = schedules
        self.plans = plans
        self.analysis = analysis
        self.secrets = secrets
        self.drive = drive

    async def _get(self, task_id, tx=None):
        row = await (tx or self.db).fetchone(_SELECT + " WHERE t.task_id=?", (task_id,))
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "自动任务不存在")
        return row

    async def get(self, task_id):
        return _view(await self._get(task_id))

    async def list(self, kind, limit, cursor=None):
        scope = ["automation-tasks", kind]
        after = decode_cursor(cursor, scope, 1)
        predicate, params = ("t.archived=0 AND t.kind=?", (kind,)) if kind else ("t.archived=0", ())
        async with self.db.transaction() as tx:
            total = (await tx.fetchone(f"SELECT count(*) FROM mw_automation_tasks t WHERE {predicate}", params))[0]
            page = f" WHERE {predicate}" + (" AND t.task_id>?" if after else "") + " ORDER BY t.task_id LIMIT ?"
            rows = await tx.fetchall(_SELECT + page, (*params, *(after or ()), limit + 1))
        next_cursor = encode_cursor(scope, [rows[limit - 1]["task_id"]]) if len(rows) > limit else None
        return {"items": [_view(row) for row in rows[:limit]], "total": total, "next_cursor": next_cursor}

    async def _validate_target(self, tx, definition):
        row = await tx.fetchone("SELECT provider_id,state FROM mw_bindings WHERE binding_id=?", (definition.target.binding_id,))
        if row is None or row["state"] != "verified":
            raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "自动任务需要已核验的网盘绑定")
        return row["provider_id"]

    async def _write(self, tx, task_id, definition, *, secret_ref=None, archived=False):
        if not archived:
            provider = await self._validate_target(tx, definition)
            if secret_ref:
                credential = await self.secrets.get(secret_ref, purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock(), tx=tx)
                if credential.get("provider", "pan115") != provider:
                    raise MediaWorkflowError("VALIDATION_ERROR", "同盘自动转存需要同类型的分享与目标账号")
        schedule = await self.schedules.upsert_in(tx, "automation", task_id, definition.cron, definition.timezone, definition.enabled and not archived)
        values = definition.model_dump(mode="json")
        if secret_ref:
            values["secret_ref"] = secret_ref
        await tx.execute(
            """INSERT INTO mw_automation_tasks(task_id,kind,schedule_id,definition_json,archived) VALUES(?,?,?,?,?)
               ON CONFLICT(task_id) DO UPDATE SET definition_json=excluded.definition_json,
                 revision=mw_automation_tasks.revision+1,archived=excluded.archived""",
            (task_id, definition.kind, schedule, json.dumps(values, ensure_ascii=False), archived),
        )
        return _view(await self._get(task_id, tx))

    async def _store_source(self, tx, credential):
        return await self.secrets.put(credential, purpose="share_access", owner_ref=LIBRARY_OWNER, created_at_ms=self.jobs.clock(), tx=tx)

    async def create(self, context, key, definition):
        auto = isinstance(definition, AutoSaveCreate)
        body = definition.model_dump(mode="json", exclude={"url", "password"})
        password = definition.password.get_secret_value() if auto and definition.password else None
        credential = (account_share_credential(definition.url, password) or _credential(definition.url, password)) if auto else None

        async def command(tx):
            model = definition
            if auto:
                row = await tx.fetchone(
                    """SELECT coalesce(json_extract(c.payload_json,'$.auto_save_defaults'),'{}')
                       FROM mw_config_versions c JOIN mw_runtime_control r ON c.revision=r.active_config_revision"""
                )
                defaults = AutoSaveDefaults.model_validate_json(row[0])
                values = body.copy()
                for field in ("cron", "ignore_extension", "generate_strm"):
                    if field not in definition.model_fields_set:
                        values[field] = getattr(defaults, field)
                if "extensions" not in definition.file_filter.model_fields_set and not definition.include_regex:
                    values["file_filter"] = {**values["file_filter"], "extensions": defaults.extensions}
                model = AutoSaveDefinition.model_validate(values)
            stored = {**credential, "binding_id": definition.target.binding_id} if credential and "provider" in credential else credential
            secret = await self._store_source(tx, stored) if stored else None
            return 201, await self._write(tx, uuid4().hex, model, secret_ref=secret)

        request = {**(definition.model_dump(mode="json", exclude_unset=True, exclude={"url", "password"}) if auto else body), "credential": credential}
        if auto and not {"generate_strm", "ignore_extension"}.intersection(definition.model_fields_set):
            legacy = {k: value for k, value in body.items() if k not in {"generate_strm", "ignore_extension"}}
            previous = await self.requests.replay(
                context.actor_key, "automation.create", key, request, previous_inputs=lambda _: ({**legacy, "credential": credential},)
            )
            if previous:
                return previous
        return await self.requests.execute(context.actor_key, "automation.create", key, request, command)

    async def _current(self, tx, task_id, revision):
        current = await self._get(task_id, tx)
        if current["revision"] != revision:
            raise MediaWorkflowError("REVISION_CONFLICT", "自动任务定义已修改", details={"current_revision": current["revision"]})
        if current["archived"]:
            raise MediaWorkflowError("INVALID_STATE", "自动任务已归档")
        return current

    async def update(self, context, key, task_id, revision, patch, *, source=None, archive=False):
        credential = (account_share_credential(*source) or _credential(*source)) if source else None
        if "kind" in patch:
            raise MediaWorkflowError("VALIDATION_ERROR", "不能修改自动任务类型")

        async def command(tx):
            current = await self._current(tx, task_id, revision)
            raw = json.loads(current["definition_json"])
            secret = raw.pop("secret_ref", None)
            try:
                model = _DEFINITIONS.validate_python({**raw, **patch})
            except ValidationError:
                raise MediaWorkflowError("VALIDATION_ERROR", "自动任务定义不符合要求") from None
            replacement = credential
            if replacement is not None and current["kind"] != "auto_save":
                raise MediaWorkflowError("VALIDATION_ERROR", "仅转存任务可以更新分享来源")
            if secret and raw["target"]["binding_id"] != model.target.binding_id and replacement is None:
                replacement = await self.secrets.get(secret, purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock(), tx=tx)
            if replacement is not None:
                stored = {**replacement, "binding_id": model.target.binding_id} if "provider" in replacement else replacement
                secret = await self._store_source(tx, stored)
            return 200, await self._write(tx, task_id, model, secret_ref=secret, archived=archive)

        body = {"task_id": task_id, "revision": revision, "patch": patch, "source": credential, "archive": archive}
        return await self.requests.execute(context.actor_key, "automation.update", key, body, command)

    async def _enqueue(self, tx, task, context, config_revision, dedupe):
        current = await tx.fetchone(
            """SELECT job_id,state,attempt_no,revision FROM mw_jobs WHERE kind='automation.run' AND subject_ref=? AND owner_key=?
               AND state NOT IN ('succeeded','partial_success','failed','cancelled') ORDER BY created_at_ms DESC LIMIT 1""",
            (task["task_id"], LIBRARY_OWNER),
        )
        if current is not None:
            return JobReceipt(current["job_id"], current["state"], current["attempt_no"], current["revision"], False)
        definition = json.loads(task["definition_json"])
        args = {"definition": definition, "definition_revision": task["revision"], "task_timeout_seconds": definition["timeout_seconds"]}
        return await self.jobs.create_in(tx, JobCommand("automation.run", task["task_id"], dedupe, args, config_revision, LIBRARY_OWNER, context))

    async def run(self, context, key, task_id, revision):
        async def command(tx):
            task = await self._current(tx, task_id, revision)
            config_revision = (await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1"))[0]
            return 202, asdict(await self._enqueue(tx, task, context, config_revision, "automation:" + uuid4().hex))

        return await self.requests.execute(context.actor_key, "automation.run", key, {"task_id": task_id, "revision": revision}, command)

    async def schedule_in(self, tx, occurrence):
        task = await self._get(occurrence.subject_id, tx)
        if task["archived"] or not task["enabled"]:
            return None
        key = f"automation:{occurrence.schedule_id}:{occurrence.due_at_ms}"
        return (await self._enqueue(tx, task, occurrence.context, occurrence.config_revision, key)).job_id

    async def history(self, task_id, limit, cursor):
        await self._get(task_id)
        return await self.jobs.list(owner_key=LIBRARY_OWNER, kind="automation.run", subject_ref=task_id, limit=limit, cursor=cursor)

    def _job_command(self, execution, phase, kind, subject, payload):
        return JobCommand(
            kind,
            subject,
            self._dedupe(execution, phase),
            payload,
            execution.job["config_revision"],
            LIBRARY_OWNER,
            replace(execution.context, parent_trace_id=execution.context.trace_id, parent_span_id=execution.span_id),
            parent_job_id=execution.claim.job_id,
        )

    @staticmethod
    def _dedupe(execution, phase):
        return f"auto:{execution.claim.job_id}:{execution.claim.attempt_no}:{phase}"

    async def _child(self, execution, phase, kind, subject, payload):
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            prefix = self._dedupe(execution, phase)
            existing = await tx.fetchone("SELECT job_id FROM mw_jobs WHERE kind=? AND dedupe_key=?", (kind, prefix))
            if existing:
                return existing["job_id"]
            await self.jobs.checkpoint_in(tx, execution.claim, phase, {"state": "running"})
            command = self._job_command(execution, phase, kind, subject, payload)
            return (await self.jobs.create_in(tx, command)).job_id

    async def _plan_child(self, execution, phase, plan):
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            existing = await tx.fetchone("SELECT job_id FROM mw_jobs WHERE kind='plan.execute' AND dedupe_key=?", (execution_key(plan["plan_id"]),))
            if existing:
                return existing["job_id"]
            current = await self.plans.get_in(tx, plan["plan_id"], LIBRARY_OWNER)
            _fresh(current, plan["revision"], plan["digest"], self.jobs.clock())
            if current["state"] != "ready":
                raise MediaWorkflowError("PLAN_NOT_READY", "自动任务计划尚不可执行")
            await self.plans.assert_sources_in(tx, current)
            command = self._job_command(
                execution,
                phase,
                "plan.execute",
                plan["plan_id"],
                {"plan_id": plan["plan_id"], "expected_revision": plan["revision"], "digest": plan["digest"], "mode": plan["kind"]},
            )
            await self.jobs.checkpoint_in(tx, execution.claim, phase, {"state": "running"})
            receipt = await self.jobs.create_in(tx, replace(command, dedupe_key=execution_key(plan["plan_id"])))
            await self.plans.start_in(tx, plan["plan_id"])
            return receipt.job_id

    async def _require(self, job_id):
        job = await self.jobs.get(job_id, owner_key=LIBRARY_OWNER)
        if job["state"] != "succeeded":
            if job["state"] in TERMINAL_JOB_STATES:
                raise MediaWorkflowError(recorded_error_code(job) or "AUTOMATION_CHILD_FAILED", "自动任务子步骤失败", details={"child_id": job_id})
            return None
        return job

    def _waiting(self, child_id):
        return JobOutcome("waiting_external", {"dependency_job_ids": [child_id]}, available_at_ms=self.jobs.clock() + _PAUSE_MS)

    async def _manifest(self, analysis_id):
        row = await self.db.fetchone(
            f"""SELECT j.revision,s.checkpoint_json FROM mw_jobs j JOIN mw_job_steps s ON j.job_id=s.job_id AND s.step_key='share_manifest'
                WHERE j.job_id=? AND j.owner_key=? AND j.state='succeeded' AND {COMPLETE_SHARE_MANIFEST_SQL}""",
            (analysis_id, LIBRARY_OWNER),
        )
        if row is None:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "分享清单不完整，无法自动转存")
        return row["revision"], json.loads(row["checkpoint_json"])["entries"]

    async def _new_files(self, definition, task_id, source, entries):
        selected = []
        binding, target = definition.target.binding_id, definition.target.root_id
        contents = {}

        async def children(parent):
            if parent not in contents:
                contents[parent] = [entry async for entry in directory_entries(self.drive, binding, parent)]
            return contents[parent]

        previous = {
            row["source_key"]: json.loads(row["metadata_json"])
            for row in await self.db.fetchall("SELECT source_key,metadata_json FROM mw_automation_files WHERE task_id=?", (task_id,))
        }
        include = filename_pattern(definition.include_regex) if definition.include_regex else None
        exclude = filename_pattern(definition.exclude_regex) if definition.exclude_regex else None
        filters = definition.file_filter
        for leaf in entries:
            path = PurePosixPath(leaf["relative_path"])
            extension = path.suffix.casefold()
            size = leaf["size"]
            if (
                filters.extensions is not None
                and extension not in filters.extensions
                or extension in definition.exclude_extensions
                or set(path.parts[:-1]).intersection(definition.exclude_directories)
                or filters.min_bytes is not None
                and (size is None or size < filters.min_bytes)
                or filters.max_bytes is not None
                and (size is None or size > filters.max_bytes)
                or include
                and not _matches(include, leaf["name"])
                or exclude
                and _matches(exclude, leaf["name"])
            ):
                continue
            output = str(path.with_name(renamed_file(definition.filename_template, path.name))) if definition.filename_template else str(path)
            source_key = _key(source, definition.source_root_id, leaf["id"], size, leaf["sha1"], binding, target, output)
            if source_key in previous:
                continue
            if definition.ignore_extension:
                parent = target
                filename = PurePosixPath(output)
                for part in filename.parts[:-1]:
                    folders = [item for item in await children(parent) if item.name == part and item.is_dir]
                    if len(folders) > 1:
                        raise MediaWorkflowError("PATH_CONFLICT", "自动转存目标目录存在重名文件夹")
                    if not folders:
                        break
                    parent = folders[0].file_id
                else:
                    if any(not item.is_dir and PurePosixPath(item.name).stem.casefold() == filename.stem.casefold() for item in await children(parent)):
                        continue
            selected.append({**leaf, "target_relative_path": output, "automation_source_key": source_key})
        return selected

    async def _auto_save(self, execution, definition):
        receives, received = await self._previous_receives(execution, definition)
        if received is None:
            received = await self._receive_share(execution, definition)
            if isinstance(received, JobOutcome):
                return received
        if received is not None:
            receives[received["job_id"]] = received["subject_ref"]
        if not receives:
            return JobOutcome("succeeded", {"counts": {"saved_files": 0}})

        delivered = await self._delivered_files(execution, receives)
        summary = {"counts": {"saved_files": len(delivered)}, "receive_job_id": next(reversed(receives))}
        if definition.generate_strm and delivered and (stopped := await self._saved_strm_outcome(execution, delivered, summary)) is not None:
            return stopped
        if received is None:
            return JobOutcome("succeeded", summary)
        return JobOutcome(received["state"], summary, code=recorded_error_code(received))

    async def _previous_receives(self, execution, definition):
        """Receives that finished in earlier attempts, and the last one when it succeeded."""
        if not (definition.generate_strm and execution.claim.attempt_no > 1):
            return {}, None
        # The job result is cleared on retry, while child plans and confirmed moves survive.
        children = await self.db.fetchall(
            """SELECT job_id,subject_ref,state FROM mw_jobs WHERE parent_job_id=? AND kind='plan.execute'
               AND json_extract(input_json,'$.mode')='share_receive' ORDER BY created_at_ms,rowid""",
            (execution.claim.job_id,),
        )
        receives = {child["job_id"]: child["subject_ref"] for child in children if child["state"] in TERMINAL_JOB_STATES}
        received = None
        if children and children[-1]["state"] == "succeeded":
            received = await self.jobs.get(children[-1]["job_id"], owner_key=LIBRARY_OWNER)
        return receives, received

    async def _delivered_files(self, execution, receives: dict) -> dict:
        delivered = {}
        for receive, plan_id in receives.items():
            plan = await self.plans.get(plan_id, owner_key=LIBRARY_OWNER)
            for entry in await self._record_received(execution, plan, receive):
                delivered[entry["binding_id"], entry["file_id"]] = entry
        return delivered

    async def _saved_strm_outcome(self, execution, delivered: dict, summary: dict) -> JobOutcome | None:
        try:
            pending = await self._generate_saved_strm(execution, list(delivered.values()), summary)
            if pending:
                return pending
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                raise
            return JobOutcome("partial_success", summary, code=exc.code)
        return None

    async def _receive_share(self, execution, definition):
        task_id = execution.job["subject_ref"]
        secret_ref = execution.job["input"]["definition"]["secret_ref"]
        credential = await self.secrets.get(secret_ref, purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock())
        provider = credential.get("provider", "pan115")
        scan = await self._child(
            execution, "share_scan", "share.analyze", provider, {"secret_ref": secret_ref, "root_id": definition.source_root_id, "mode": "raw"}
        )
        if not await self._require(scan):
            return self._waiting(scan)
        revision, entries = await self._manifest(scan)
        files = await self._new_files(definition, task_id, credential["share_code"], entries)
        existing = await self.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='plan.build' AND dedupe_key=?", (self._dedupe(execution, "receive_plan"),))
        if not files and existing is None:
            return None
        build = await self._child(
            execution,
            "receive_plan",
            "plan.build",
            scan,
            {
                "plan_kind": "share_receive",
                "analysis_id": scan,
                "share_analysis_revision": revision,
                "entries": files,
                "secret_ref": secret_ref,
                "source_root_id": definition.source_root_id,
                "provider": provider,
                "binding_id": definition.target.binding_id,
                "target_root_id": definition.target.root_id,
            },
        )
        if (built := await self._require(build)) is None:
            return self._waiting(build)
        plan = await self.plans.get(built["result"]["plan_id"], owner_key=LIBRARY_OWNER)
        receive = await self._plan_child(execution, "receive", plan)
        received = await self.jobs.get(receive, owner_key=LIBRARY_OWNER)
        if received["state"] not in TERMINAL_JOB_STATES:
            return self._waiting(receive)
        return received

    async def _generate_saved_strm(self, execution, delivered, summary):
        binding = delivered[0]["binding_id"]
        rows = await self.db.fetchall(
            """SELECT profile_id,cloud_root_id,json_extract(options_json,'$.mapping_set_id') AS mapping_set_id
               FROM mw_strm_profiles WHERE binding_id=? AND enabled=1 AND archived_at_ms IS NULL ORDER BY profile_id""",
            (binding,),
        )
        if not rows:
            return None
        mapping_sets = {}
        for row in rows:
            profile_id, root_id, set_id = row["profile_id"], row["cloud_root_id"], row["mapping_set_id"]
            group = ("set", set_id) if set_id else ("profile", profile_id)
            mapping_sets.setdefault(group, []).append(Mapping(profile_id, root_id))
        by_profile = {}
        for entry in delivered:
            parents = await cloud_parents(self.drive, await self.drive.stat(binding, entry["file_id"]))
            parent_ids = [parent.file_id for parent in parents]
            for mappings in mapping_sets.values():
                mapping = resolve_mapping(mappings, parent_ids)
                if mapping:
                    by_profile.setdefault(mapping.profile_id, []).append({"binding_id": binding, "file_id": entry["file_id"]})
        summary["counts"]["strm_artifacts"] = 0
        strm = StrmStore(self.db)
        for profile_id, refs in by_profile.items():
            profile = await strm.get(profile_id)
            job_id = await self._child(
                execution,
                "strm:" + profile_id,
                "strm.generate",
                profile_id,
                {
                    "profile_id": profile_id,
                    "profile": profile,
                    "file_refs": refs,
                    "mode": "incremental",
                    "analysis_ref": profile.get("analysis_ref"),
                    "mappings": await strm.mappings(self.db, profile),
                },
            )
            job = await self.jobs.get(job_id)
            if job["state"] == "waiting_review":
                return JobOutcome("partial_success", {**summary, "strm_job_id": job_id}, code=recorded_error_code(job) or "STRM_MAPPING_PENDING")
            if job["state"] not in TERMINAL_JOB_STATES:
                return self._waiting(job_id)
            summary["counts"]["strm_artifacts"] += (job["result"] or {}).get("committed_artifacts", 0)
            if job["state"] != "succeeded":
                return JobOutcome("partial_success", {**summary, "strm_job_id": job_id}, code=recorded_error_code(job) or "STRM_MAPPING_PENDING")
        return None

    async def _record_received(self, execution, plan, receive):
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim)
            projected = await tx.fetchall(
                """SELECT json_extract(a.before_json,'$.file_ref.entry_key') AS entry_key,r.receipt_json
                   FROM mw_plan_actions a JOIN mw_operation_receipts r ON r.operation_key=a.operation_key || ':move'
                   WHERE a.plan_id=? AND r.job_id=? AND r.state='confirmed'
                     AND EXISTS(SELECT 1 FROM mw_cloud_files f WHERE f.binding_id=json_extract(r.receipt_json,'$.entry.binding_id')
                                AND f.file_id=json_extract(r.receipt_json,'$.entry.file_id'))""",
                (plan["plan_id"], receive),
            )
            keys = {leaf["entry_key"]: leaf["automation_source_key"] for leaf in plan["inputs"]["entries"]}
            for item in projected:
                entry = json.loads(item["receipt_json"])["entry"]
                await tx.execute(
                    """INSERT INTO mw_automation_files(task_id,source_key,binding_id,file_id,metadata_json)
                       VALUES(?,?,?,?,?) ON CONFLICT(task_id,source_key) DO UPDATE SET
                         binding_id=excluded.binding_id,file_id=excluded.file_id,metadata_json=excluded.metadata_json""",
                    (execution.job["subject_ref"], keys[item["entry_key"]], entry["binding_id"], entry["file_id"], json.dumps(entry, ensure_ascii=False)),
                )
        return [json.loads(item["receipt_json"])["entry"] for item in projected]

    @staticmethod
    def _organization_key(definition, source):
        return _key(
            "organize",
            definition.target.binding_id,
            definition.target.root_id,
            definition.operation_mode,
            definition.rename,
            *(source.get(key) for key in ("file_id", "name", "size", "sha1")),
        )

    async def _organize_matches(self, definition, task_id, analysis):
        saved = {row["source_key"] for row in await self.db.fetchall("SELECT source_key FROM mw_automation_files WHERE task_id=?", (task_id,))}
        matches = []
        for decision in ("auto", "manual"):
            cursor = None
            while True:
                page = await self.analysis.list_files(analysis["analysis_id"], filters={"decision": decision}, cursor=cursor, limit=200)
                matches.extend(item["match_id"] for item in page["items"] if self._organization_key(definition, item["metadata"]) not in saved)
                if len(matches) > 5000:
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "自动整理选集超过 5000 个文件")
                cursor = page["next_cursor"]
                if cursor is None:
                    break
        return matches

    async def _record_organized(self, execution, definition, plan, child_id):
        sources = {item["file_id"]: item for item in plan["inputs"]["sources"]}
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, execution.claim)
            rows = await tx.fetchall(
                """SELECT json_extract(a.before_json,'$.file_ref.file_id') AS source_id,r.receipt_json
                   FROM mw_plan_actions a JOIN mw_operation_receipts r USING(operation_key)
                   WHERE a.plan_id=? AND r.job_id=? AND r.state='confirmed' AND json_extract(a.after_json,'$.final')=1
                     AND EXISTS(SELECT 1 FROM mw_cloud_files f WHERE f.binding_id=json_extract(r.receipt_json,'$.entry.binding_id')
                                AND f.file_id=json_extract(r.receipt_json,'$.entry.file_id'))""",
                (plan["plan_id"], child_id),
            )
            for row in rows:
                entry = json.loads(row["receipt_json"])["entry"]
                identity = self._organization_key(definition, sources[row["source_id"]])
                await tx.execute(
                    """INSERT INTO mw_automation_files(task_id,source_key,binding_id,file_id,metadata_json) VALUES(?,?,?,?,?)
                       ON CONFLICT(task_id,source_key) DO UPDATE SET binding_id=excluded.binding_id,
                         file_id=excluded.file_id,metadata_json=excluded.metadata_json""",
                    (execution.job["subject_ref"], identity, entry["binding_id"], entry["file_id"], json.dumps(entry, ensure_ascii=False)),
                )

    async def _ancestors(self, binding, root):
        chain = set()
        while root not in chain and len(chain) < 256:
            current = await self.drive.stat(binding, root)
            if (current.binding_id, current.file_id, current.is_dir) != (binding, root, True):
                break
            chain.add(root)
            if root == "0":
                return chain
            root = current.parent_id
        raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "自动整理目录的归属无法核验")

    async def _organize_source(self, execution, definition, root):
        binding = definition.target.binding_id
        target = definition.target.root_id
        if target in await self._ancestors(binding, root) or root in await self._ancestors(binding, target):
            raise MediaWorkflowError("SCAN_SCOPE_MISMATCH", "自动整理的来源和目标目录不能嵌套")
        phase = "organize:" + root
        scan = await self._child(execution, phase + ":scan", "library.scan", root, {"binding_id": binding, "root_id": root, "recursive": True})
        if (scanned := await self._require(scan)) is None:
            return self._waiting(scan)
        snapshot = scanned["result"]["snapshot_id"]
        analyze = await self._child(execution, phase + ":analyze", "library.analyze", snapshot, {"snapshot_id": snapshot, "mode": "tmdb"})
        if (analyzed := await self._require(analyze)) is None:
            return self._waiting(analyze)
        analysis = await self.analysis.get(analyzed["result"]["analysis_id"])
        matches = await self._organize_matches(definition, execution.job["subject_ref"], analysis)
        existing = await self.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='plan.build' AND dedupe_key=?", (self._dedupe(execution, phase + ":plan"),))
        if not matches and not existing:
            skipped = analysis["summary"]["review"]
            return JobOutcome("succeeded", {"counts": {"confirmed_files": 0, "review_files": skipped}})
        build = await self._child(
            execution,
            phase + ":plan",
            "plan.build",
            analysis["analysis_id"],
            {
                "plan_kind": "organize",
                "analysis_id": analysis["analysis_id"],
                "analysis_revision": analysis["revision"],
                "selection": {"match_ids": matches},
                "target_root_id": target,
                "naming": {},
                "rename": definition.rename,
                "operation_mode": definition.operation_mode,
            },
        )
        if (built := await self._require(build)) is None:
            return self._waiting(build)
        plan = await self.plans.get(built["result"]["plan_id"], owner_key=LIBRARY_OWNER)
        execute = await self._plan_child(execution, phase + ":execute", plan)
        completed = await self.jobs.get(execute, owner_key=LIBRARY_OWNER)
        if completed["state"] not in TERMINAL_JOB_STATES:
            return self._waiting(execute)
        await self._record_organized(execution, definition, plan, execute)
        return JobOutcome(completed["state"], completed["result"], code=recorded_error_code(completed))

    async def _organize(self, execution, definition):
        done = {}
        for source in definition.sources:
            if not source.enabled:
                continue
            try:
                outcome = await self._organize_source(execution, definition, source.root_id)
            except MediaWorkflowError as exc:
                if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                    raise
                outcome = JobOutcome("failed", code=exc.code)
            if outcome.state == "waiting_external":
                return outcome
            done[source.root_id] = {"state": outcome.state, "error_code": outcome.code, **(outcome.result or {})}
        failed = [value for value in done.values() if value["state"] != "succeeded"]
        state = (
            ("partial_success" if len(failed) < len(done) or any(item["state"] == "partial_success" for item in failed) else "failed")
            if failed
            else "succeeded"
        )
        return JobOutcome(state, {"sources": done}, code=failed[0]["error_code"] if failed else None)

    async def execute(self, execution: JobExecution):
        raw = execution.job["input"]["definition"]
        definition = _DEFINITIONS.validate_python({key: value for key, value in raw.items() if key != "secret_ref"})
        try:
            outcome = await self._auto_save(execution, definition) if definition.kind == "auto_save" else await self._organize(execution, definition)
        except MediaWorkflowError as exc:
            if exc.code in {"LEASE_LOST", "TASK_TIMEOUT", "MEDIA_DB_BUSY"}:
                raise
            outcome = JobOutcome("failed", details_to_result(exc.details), code=exc.code)
        return outcome

    async def control(self, execution: JobExecution):
        async with self.db.transaction() as tx:
            parent = await self.jobs.assert_fence(tx, execution.claim)
            children = await tx.fetchall("SELECT job_id,revision,state,kind,subject_ref FROM mw_jobs WHERE parent_job_id=?", (execution.claim.job_id,))
            live = [row for row in children if row["state"] not in TERMINAL_JOB_STATES]
            deadline = execution.job["started_at_ms"] + execution.job["input"]["task_timeout_seconds"] * 1000
            timed_out = parent["error_code"] == "TASK_TIMEOUT" or self.jobs.clock() >= deadline
            stopping = timed_out or parent["cancel_requested_at_ms"] is not None
            if not stopping and live and all(child["kind"] == "strm.generate" and child["state"] == "waiting_review" for child in live):
                return await self._fail_reviews(tx, execution, live)
            if stopping:
                for child in live:
                    if child["state"] not in {"cancel_requested", "reconciling"}:
                        await self.jobs.cancel_in(tx, child["job_id"], child["revision"], context=execution.context, owner_key=LIBRARY_OWNER)
            if live or timed_out and parent["state"] == "waiting_external":
                state = "reconciling" if stopping or parent["state"] == "reconciling" else "waiting_external"
                return JobOutcome(
                    state,
                    {"dependency_job_ids": [child["job_id"] for child in live]},
                    available_at_ms=self.jobs.clock() + _PAUSE_MS,
                    code="TASK_TIMEOUT" if timed_out else None,
                )
        await self._record_children(execution, children)
        if not stopping:
            return JobOutcome("queued")
        return JobOutcome("cancelled" if parent["cancel_requested_at_ms"] is not None else "failed", code="TASK_TIMEOUT" if timed_out else None)

    async def _fail_reviews(self, tx, execution: JobExecution, live: list) -> JobOutcome:
        """Close STRM children left waiting for review so the task can run again."""
        for child in live:
            review = await tx.fetchone("SELECT result_json,error_code FROM mw_jobs WHERE job_id=?", (child["job_id"],))
            if await self.jobs._has_unresolved(tx, child["job_id"]):
                return JobOutcome("waiting_review", {"dependency_job_ids": [child["job_id"]]}, code="OPERATION_OUTCOME_UNKNOWN")
            await self.jobs.finish_review_in(
                tx,
                child["job_id"],
                child["revision"],
                "failed",
                json.loads(review["result_json"] or "{}"),
                context=execution.context,
                owner_key=LIBRARY_OWNER,
                code=review["error_code"],
            )
        return JobOutcome("queued")

    async def _record_children(self, execution: JobExecution, children: list) -> None:
        for child in children:
            if child["kind"] == "plan.execute":
                plan = await self.plans.get(child["subject_ref"], owner_key=LIBRARY_OWNER)
                if plan["kind"] == "share_receive":
                    await self._record_received(execution, plan, child["job_id"])
                elif plan["kind"] == "organize":
                    definition = _DEFINITIONS.validate_python(execution.job["input"]["definition"])
                    await self._record_organized(execution, definition, plan, child["job_id"])


def _matches(pattern, name: str) -> bool:
    try:
        pattern.validate_python(name)
    except ValidationError:
        return False
    return True


def details_to_result(details):
    return {"dependency_job_ids": [details["child_id"]]} if details and "child_id" in details else None
