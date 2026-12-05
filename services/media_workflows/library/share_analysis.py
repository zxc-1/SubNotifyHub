"""Persist separate share manifests and admit exact, selectively received leaves."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict
from typing import Protocol
from uuid import uuid4

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand, PlanAction
from domain.media_workflows.share_links import account_share_credential
from domain.share115.url import parse_share_url
from services.media_workflows.config import MatchConfig, OrganizationConfig, SubscriptionQuality
from services.media_workflows.db import SqlTransaction
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.corrections import correction_identity, validated_episodes
from services.media_workflows.library.matcher import MediaMatcher
from services.media_workflows.library.planner import (
    existing_media_versions,
    find_named,
    media_quality_rank,
    media_slots,
    name_key,
    quality_replacements,
    replacement_artifacts,
)
from services.media_workflows.library.recognition import recognize_entries
from services.media_workflows.library.share_analysis_views import (
    apply_identity,
    group_view,
    link_subtitles,
    matches_filter,
    media_hint,
    prepare_entry,
    summary,
)
from services.media_workflows.library.share_naming import share_targets
from services.media_workflows.stores.analysis import _check_filter, _cursor, _encode_cursor
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.plans import COMPLETE_SHARE_MANIFEST_SQL, PlanStore
from services.media_workflows.stores.secrets import SecretsStore

_OWNER = "library:default"
_MANIFEST = "share_manifest"
_LIMIT = 5000
_PUBLIC_FIELDS = (
    "entry_key",
    "name",
    "relative_path",
    "size",
    "sha1",
    "group_key",
    "media_type",
    "tmdb_id",
    "title",
    "year",
    "episodes",
    "decision",
    "kind",
    "canonical",
    "original",
    "quality",
    "candidates",
    "reasons",
    "confidence",
    "media_hint",
    "companion_entry_key",
    "manual_identity",
    "organization_state",
    "organization_target",
)


class ShareSource(Protocol):
    async def page(self, credential: dict, parent_id: str, cursor: str | None) -> tuple[list[dict], str | None, bool]: ...


def _credential(url: str, password: str | None) -> dict:
    code, embedded = parse_share_url(url)
    if not code or password is not None and embedded is not None and password != embedded:
        raise MediaWorkflowError("VALIDATION_ERROR", "115 分享地址或独立密码不符合要求")
    return {"share_code": code, "receive_code": password if password is not None else embedded}


def _split_path(path: str) -> tuple[str, ...]:
    parts = tuple(path.split("/"))
    if any(not part or part in {".", ".."} or "\\" in part or any(ord(char) < 32 for char in part) for part in parts):
        raise MediaWorkflowError("PATH_CONFLICT", "分享文件包含无法安全接收的相对路径")
    return parts


def _public(entry: dict) -> dict:
    return {name: entry.get(name) for name in _PUBLIC_FIELDS}


def _corrected_entries(selected: list[dict], body: dict, identity: dict | None, revision: int) -> list[dict]:
    """Apply the requested identity to each selected entry; a TV map skips entries it leaves without episodes."""
    episode_map = body.get("episode_map", {})
    changed = []
    for entry in selected:
        episodes = episode_map.get(entry["entry_key"], body.get("episodes", []))
        if identity and identity["media_type"] == "tv" and episode_map and not episodes:
            continue
        if identity:
            episodes = validated_episodes(episodes, identity["media_type"], identity.get("tmdb_id"))
        apply_identity(entry, body["decision"], identity, episodes)
        entry["correction"] = {"revision": revision + 1}
        changed.append(entry)
    if not changed:
        raise MediaWorkflowError("VALIDATION_ERROR", "请至少为一个所选文件指定季集")
    return changed


def _filter(entries: list[dict], filters: dict | None) -> list[dict]:
    values = {key: value for key, value in (filters or {}).items() if value is not None}
    allowed = {"group_key", "media_type", "media_hint", "tmdb_id", "title", "year", "decision", "organization_state"}
    if values.keys() - allowed:
        raise MediaWorkflowError("VALIDATION_ERROR", "不支持的分享筛选字段")
    for key, value in values.items():
        if key == "title":
            if not isinstance(value, str) or not value.strip() or len(value) > 200:
                raise MediaWorkflowError("VALIDATION_ERROR", "分享标题筛选不能为空")
        elif key != "decision" or value != "raw":
            _check_filter(key, value)
    return [entry for entry in entries if matches_filter(entry, values)]


def _page(scope: list, entries: list[dict], limit: int, cursor: str | None) -> dict:
    if type(limit) is not int or not 1 <= limit <= 200:
        raise MediaWorkflowError("VALIDATION_ERROR", "无效的分享分页长度")
    position = _cursor(scope, cursor) or "0"
    if not position.isascii() or not position.isdecimal() or len(position) > 19:
        raise MediaWorkflowError("INVALID_CURSOR", "分享分页游标无效")
    offset = int(position)
    return {
        "items": entries[offset : offset + limit],
        "total": len(entries),
        "next_cursor": _encode_cursor(scope, str(offset + limit)) if offset + limit < len(entries) else None,
        "revision": scope[1],
        "organization_revision": scope[2],
    }


class ShareWorkbench:
    def __init__(
        self,
        sources: ShareSource,
        plans: PlanStore,
        secrets: SecretsStore,
        jobs: JobStore,
        requests: IdempotencyStore,
        *,
        matcher: MediaMatcher | None = None,
        drive=None,
    ) -> None:
        self.sources = sources
        self.plans = plans
        self.secrets = secrets
        self.jobs = jobs
        self.requests = requests
        self.matcher = matcher
        self.drive = drive
        self.db = plans.db

    async def create(self, context: CommandContext, key: str, body: dict) -> tuple[int, dict]:
        credential = account_share_credential(body["url"], body.get("password")) or _credential(body["url"], body.get("password"))
        provider = credential.get("provider", "pan115")
        binding_id = body.get("binding_id")
        mode = body.get("mode", "raw")
        if mode not in {"raw", "tmdb"} or body.get("provider") not in {None, provider}:
            raise MediaWorkflowError("VALIDATION_ERROR", "分享地址与所选网盘类型不一致")
        if provider != "pan115" and not binding_id:
            raise MediaWorkflowError("VALIDATION_ERROR", "该分享需要绑定同网盘账号")
        if binding_id:
            credential = {**credential, "binding_id": binding_id}
        if mode == "tmdb" and self.matcher is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "分享 TMDB 分析不可用")

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            if binding_id:
                account = await tx.fetchone("SELECT provider_id,state FROM mw_bindings WHERE binding_id=?", (binding_id,))
                if account is None or account["state"] != "verified" or account["provider_id"] != provider:
                    raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "该分享需要同类型的已验证账号")
            root = "0"
            if root_key := body.get("root_entry_key"):
                root = await self._scope_root(tx, root_key, credential)
            control = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
            secret_ref = await self.secrets.put(credential, purpose="share_access", owner_ref=_OWNER, created_at_ms=self.jobs.clock(), tx=tx)
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "share.analyze",
                    provider,
                    uuid4().hex,
                    {"secret_ref": secret_ref, "root_id": root, "mode": mode, "provider": provider, "binding_id": binding_id},
                    control["active_config_revision"],
                    _OWNER,
                    context,
                ),
            )
            return 202, asdict(receipt)

        return await self.requests.execute(
            context.actor_key,
            "share.analyze",
            key,
            {
                "credential": credential,
                "mode": mode,
                "root_entry_key": body.get("root_entry_key"),
            },
            command,
        )

    async def _scope_root(self, tx: SqlTransaction, entry_key: str, credential: dict) -> str:
        row = await tx.fetchone(
            f"""
            SELECT json_extract(j.input_json,'$.secret_ref') AS secret_ref,
                   json_extract(directory.value,'$.id') AS directory_id
            FROM mw_job_steps s JOIN mw_jobs j ON j.job_id=s.job_id,
                 json_each(s.checkpoint_json,'$.directories') AS directory
            WHERE j.kind='share.analyze' AND j.owner_key=? AND s.step_key=?
              AND ((j.state='succeeded' AND {COMPLETE_SHARE_MANIFEST_SQL})
                   OR (j.state='partial_success' AND j.error_code='SCAN_INCOMPLETE'
                       AND json_extract(s.checkpoint_json,'$.truncated')=1))
              AND json_extract(directory.value,'$.entry_key')=?
            """,
            (_OWNER, _MANIFEST, entry_key),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "分享根目录不属于已发布的清单")
        original = await self.secrets.get(row["secret_ref"], purpose="share_access", owner_ref=_OWNER, now_ms=self.jobs.clock(), tx=tx)
        if original != credential:
            raise MediaWorkflowError("NOT_FOUND", "分享根目录不属于当前分享凭据")
        return row["directory_id"]

    async def _snapshot(self, tx: SqlTransaction, analysis_id: str) -> tuple[dict, dict]:
        row = await tx.fetchone(
            f"""SELECT j.revision,j.state,j.input_json,j.config_revision,j.config_snapshot_json,j.created_at_ms,
                       j.finished_at_ms,s.checkpoint_json,({COMPLETE_SHARE_MANIFEST_SQL}) AS complete
                FROM mw_jobs j LEFT JOIN mw_job_steps s ON s.job_id=j.job_id AND s.step_key=?
                WHERE j.job_id=? AND j.owner_key=? AND j.kind='share.analyze'""",
            (_MANIFEST, analysis_id, _OWNER),
        )
        if row is None:
            raise MediaWorkflowError("NOT_FOUND", "分享分析不存在")
        job = dict(row)
        checkpoint = job.pop("checkpoint_json")
        manifest = json.loads(checkpoint) if checkpoint else {"entries": [], "truncated": False}
        manifest["complete"] = bool(job.pop("complete"))
        self._upgrade_entries(job, manifest)
        await self._organization_states(tx, analysis_id, manifest)
        return job, manifest

    @staticmethod
    def _upgrade_entries(row, manifest):
        inputs = json.loads(row["input_json"])
        config = json.loads(row["config_snapshot_json"])
        policy = MatchConfig.model_validate(config.get("match", {}))
        quality = SubscriptionQuality.model_validate(config.get("subscription_defaults", {}).get("quality", {})).at_revision(row["config_revision"])
        for entry in manifest["entries"]:
            if "kind" not in entry:
                saved = dict(entry)
                prepare_entry(entry, inputs["mode"], quality, policy)
                if entry["kind"] == "video":
                    entry.update({key: saved[key] for key in ("canonical", "quality", "decision", "episodes", "media_type", "tmdb_id") if key in saved})
            entry["media_hint"] = media_hint(entry)
        link_subtitles(manifest["entries"])

    async def _organization_states(self, tx, analysis_id, manifest):
        rows = await tx.fetchall(
            """SELECT p.plan_id,a.state,a.before_json,coalesce(f.receipt_json,r.receipt_json) AS receipt_json
               FROM mw_plans p JOIN mw_plan_actions a USING(plan_id)
               LEFT JOIN mw_operation_receipts r ON r.operation_key=a.operation_key || ':move' AND r.state='confirmed'
               LEFT JOIN mw_operation_receipts f ON f.operation_key=a.operation_key || ':final-name' AND f.state='confirmed'
               WHERE p.share_analysis_job_id=? AND a.kind='receive' AND a.state NOT IN ('pending','skipped')
               ORDER BY (a.state='confirmed' AND coalesce(f.receipt_json,r.receipt_json) IS NOT NULL) DESC,
                        p.created_at_ms DESC,p.rowid DESC,a.ordinal""",
            (analysis_id,),
        )
        states = {}
        for row in rows:
            key = json.loads(row["before_json"]).get("file_ref", {}).get("entry_key")
            if not key or key in states:
                continue
            receipt = json.loads(row["receipt_json"] or "{}")
            state = "unknown" if row["state"] == "dispatched" else row["state"]
            states[key] = {"state": state, "target": receipt.get("entry"), "plan_id": row["plan_id"]}
        version = int(hashlib.sha256(json.dumps(states, sort_keys=True).encode()).hexdigest()[:15], 16) if states else 0
        manifest["organization_revision"] = version
        for entry in manifest["entries"]:
            organization = states.get(entry["entry_key"], {})
            entry["organization_state"] = organization.get("state", "pending")
            entry["organization_target"] = organization.get("target")
            entry["_organization_revision"] = version

    async def _source_view(self, tx, row):
        inputs = json.loads(row["input_json"])
        credential = await self.secrets.get(inputs["secret_ref"], purpose="share_access", owner_ref=_OWNER, now_ms=self.jobs.clock(), tx=tx)
        provider = inputs.get("provider", credential.get("provider", "pan115"))
        prefix = {"pan115": "https://115.com/s/", "quark": "https://pan.quark.cn/s/", "uc": "https://drive.uc.cn/s/", "cloud189": "https://cloud.189.cn/t/"}[
            provider
        ]
        return {
            "provider": provider,
            "binding_id": inputs.get("binding_id", credential.get("binding_id")),
            "url": prefix + credential["share_code"],
            "password_configured": bool(credential.get("receive_code") or credential.get("password")),
            "root_id": inputs["root_id"],
        }

    async def get(self, analysis_id: str) -> dict:
        async with self.db.transaction() as tx:
            row, manifest = await self._snapshot(tx, analysis_id)
            source = await self._source_view(tx, row)
        return {
            "analysis_id": analysis_id,
            "job_id": analysis_id,
            "revision": row["revision"],
            "state": row["state"],
            "organization_revision": manifest["organization_revision"],
            "mode": json.loads(row["input_json"])["mode"],
            "source": source,
            "complete": manifest["complete"],
            "truncated": manifest["truncated"],
            "summary": summary(manifest["entries"], manifest.get("directories", [])),
            "created_at_ms": row["created_at_ms"],
            "finished_at_ms": row["finished_at_ms"],
            "directories": [{key: directory[key] for key in ("entry_key", "relative_path")} for directory in manifest.get("directories", [])],
        }

    async def latest(self) -> dict:
        async with self.db.transaction() as tx:
            row = await tx.fetchone(
                "SELECT job_id FROM mw_jobs WHERE owner_key=? AND kind='share.analyze' AND parent_job_id IS NULL AND origin='admin_api'"
                " ORDER BY created_at_ms DESC,rowid DESC LIMIT 1",
                (_OWNER,),
            )
            if row is None:
                return {"analysis": None, "organization": None, "strm": None}
            analysis_id = row["job_id"]
            organization = await tx.fetchone(
                """SELECT j.job_id,j.state,p.plan_id,p.state AS plan_state,
                    json_extract(j.input_json,'$.target_root_id') AS target_root_id,
                    x.job_id AS execution_job_id,x.state AS execution_state
                    FROM mw_jobs j LEFT JOIN mw_plans p ON p.job_id=j.job_id AND p.kind='share_receive'
                    LEFT JOIN mw_jobs x ON x.kind='plan.execute' AND x.dedupe_key='plan.execute:' || p.plan_id
                    WHERE j.owner_key=? AND j.kind='plan.build' AND json_extract(j.input_json,'$.analysis_id')=?
                      AND json_extract(j.input_json,'$.plan_kind')='share_receive'
                    ORDER BY j.created_at_ms DESC,j.rowid DESC LIMIT 1""",
                (_OWNER, analysis_id),
            )
            strm = await tx.fetchone(
                "SELECT job_id,state,result_json FROM mw_jobs WHERE owner_key=? AND kind='share.strm'"
                " AND json_extract(input_json,'$.analysis_id')=? ORDER BY created_at_ms DESC,rowid DESC LIMIT 1",
                (_OWNER, analysis_id),
            )
        return {
            "analysis": await self.get(analysis_id),
            "organization": dict(organization) if organization else None,
            "strm": {"job_id": strm["job_id"], "state": strm["state"], "result": json.loads(strm["result_json"] or "null")} if strm else None,
        }

    async def files(self, analysis_id: str, *, limit: int = 50, cursor: str | None = None, filters: dict | None = None) -> dict:
        async with self.db.transaction() as tx:
            row, manifest = await self._snapshot(tx, analysis_id)
        scope = [analysis_id, row["revision"], manifest["organization_revision"], filters or {}, "files"]
        return _page(scope, [_public(entry) for entry in _filter(manifest["entries"], filters)], limit, cursor)

    async def groups(self, analysis_id: str, *, limit: int = 50, cursor: str | None = None, filters: dict | None = None) -> dict:
        async with self.db.transaction() as tx:
            row, manifest = await self._snapshot(tx, analysis_id)
        grouped: dict[str, list[dict]] = defaultdict(list)
        for entry in _filter(manifest["entries"], filters):
            grouped[entry["group_key"]].append(entry)
        groups = [group_view(key, rows) for key, rows in sorted(grouped.items())]
        scope = [analysis_id, row["revision"], manifest["organization_revision"], filters or {}, "groups"]
        return _page(scope, groups, limit, cursor)

    async def handle(self, execution: JobExecution) -> JobOutcome:
        args = execution.job["input"]
        claim = execution.claim
        credential = await self.secrets.get(args["secret_ref"], purpose="share_access", owner_ref=_OWNER, now_ms=self.jobs.clock())
        manifest = next((step["checkpoint"] for step in execution.job["steps"] if step["key"] == _MANIFEST), None)
        # Older unfinished checkpoints may already have discarded their first unread page.
        if manifest is None or "attempt_no" not in manifest:
            manifest = {"queue": [[args["root_id"], "", None]], "entries": [], "directories": [], "seen": [args["root_id"]]}
        if "budget_start" not in manifest or manifest.get("truncated") and manifest["attempt_no"] != claim.attempt_no:
            manifest["budget_start"] = len(manifest["seen"])
        manifest["attempt_no"] = claim.attempt_no

        async def checkpoint(value):
            await self.jobs.checkpoint(claim, _MANIFEST, value)

        manifest = await self._scan(credential, args, execution.job["config_snapshot"], execution.job["config_revision"], manifest, checkpoint, claim.job_id)
        if not manifest["complete"]:
            return JobOutcome("partial_success", {"analysis_id": claim.job_id, "complete": False}, code="SCAN_INCOMPLETE")
        return JobOutcome("succeeded", {"analysis_id": claim.job_id, "complete": True, "counts": {"files": len(manifest["entries"])}})

    async def inspect(self, credential, config, revision, *, recognition=None):
        """Read the same complete manifest for an interactive, non-organizing entry."""

        async def checkpoint(value):
            return None

        manifest = {"queue": [["0", "", None]], "entries": [], "directories": [], "seen": ["0"], "budget_start": 1}
        args = {"root_id": "0", "mode": "tmdb", "recognition": recognition or {}}
        return await self._scan(credential, args, config, revision, manifest, checkpoint, uuid4().hex)

    async def _scan(self, credential, args, config, revision, manifest, checkpoint, identity):
        queue, entries, directories = manifest["queue"], manifest["entries"], manifest["directories"]
        seen = set(manifest["seen"])
        policy = MatchConfig.model_validate(config.get("match", {}))
        quality = SubscriptionQuality.model_validate(config.get("subscription_defaults", {}).get("quality", {})).at_revision(revision)
        while queue:
            parent_id, prefix, cursor = queue[0]
            page, next_cursor, complete = await self.sources.page(credential, parent_id, cursor)
            missing_cursor = not complete and (not next_cursor or next_cursor == cursor)
            over_budget = len(seen) - manifest["budget_start"] + len(page) > _LIMIT
            if missing_cursor or over_budget:
                manifest.update(complete=False, truncated=over_budget and not missing_cursor)
                await checkpoint(manifest)
                return manifest
            queue.pop(0)
            for item in page:
                item_id = item["id"]
                if item_id in seen or not isinstance(item_id, str) or not item_id:
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "分享文件身份重复或不合法")
                seen.add(item_id)
                if len(_split_path(item["name"])) != 1:
                    raise MediaWorkflowError("SCAN_INCOMPLETE", "115 分享条目包含多个路径分量")
                path = f"{prefix}/{item['name']}" if prefix else item["name"]
                _split_path(path)
                entry_key = hashlib.sha256(f"{identity}:{item_id}".encode()).hexdigest()
                if item["is_dir"]:
                    directories.append({"id": item_id, "relative_path": path, "entry_key": entry_key})
                    queue.append([item_id, path, None])
                    continue
                group = path.split("/", 1)[0]
                view = {
                    "id": item_id,
                    "parent_id": parent_id,
                    "entry_key": entry_key,
                    "name": item["name"],
                    "relative_path": path,
                    "size": item.get("size"),
                    "sha1": item.get("sha1"),
                    "group_key": group,
                    "title": group,
                    "episodes": [],
                    "decision": "raw",
                }
                prepare_entry(view, args["mode"], quality, policy)
                entries.append(view)
            if next_cursor is not None:
                queue.insert(0, [parent_id, prefix, next_cursor])
            manifest.update(complete=not queue, truncated=False, seen=sorted(seen))
            await checkpoint(manifest)
        if args["mode"] == "tmdb":
            await recognize_entries(entries, self.matcher, policy, recognition=args.get("recognition"), season_mappings=config.get("season_mappings", ()))
        link_subtitles(entries)
        await checkpoint(manifest)
        return manifest

    async def correct(self, context, key, analysis_id, body, *, entry_key=None):
        operation = "share.correct_one" if entry_key else "share.correct_many"
        request = {"analysis_id": analysis_id, "entry_key": entry_key, **body}
        previous = await self.requests.replay(context.actor_key, operation, key, request)
        if previous:
            return previous
        if body["decision"] == "manual" and body.get("tmdb_id") and self.matcher is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "分享 TMDB 校正不可用")
        catalog = self.matcher.catalog if self.matcher else None
        identity = await correction_identity(catalog, body)

        async def command(tx):
            return await self._apply_correction(tx, context, analysis_id, body, entry_key, identity)

        return await self.requests.execute(context.actor_key, operation, key, request, command)

    async def _apply_correction(self, tx, context, analysis_id, body, entry_key, identity):
        row, manifest = await self._snapshot(tx, analysis_id)
        if row["state"] != "succeeded" or not manifest["complete"]:
            raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "分享分析尚未完成")
        if row["revision"] != body["expected_revision"]:
            raise MediaWorkflowError("REVISION_CONFLICT", "分享分析已变化", details={"current_revision": row["revision"]})
        entries = manifest["entries"]
        selected = self._correction_selection(entries, body, entry_key)
        changed = _corrected_entries(selected, body, identity, row["revision"])
        video_keys = {entry["entry_key"] for entry in changed if entry["kind"] == "video"}
        for entry in entries:
            correction = entry.get("correction")
            if entry.get("companion_entry_key") in video_keys and (not correction or correction.get("companion")):
                entry["correction"] = {"revision": row["revision"] + 1, "companion": True}
        link_subtitles(entries)
        await tx.execute(
            "UPDATE mw_job_steps SET checkpoint_json=?,updated_at_ms=? WHERE job_id=? AND step_key=?",
            (json.dumps(manifest, ensure_ascii=False), self.jobs.clock(), analysis_id, _MANIFEST),
        )
        await tx.execute("UPDATE mw_jobs SET revision=revision+1,updated_at_ms=? WHERE job_id=?", (self.jobs.clock(), analysis_id))
        await tx.execute(
            "UPDATE mw_plans SET state='stale',revision=revision+1 WHERE share_analysis_job_id=? AND state IN ('building','ready')", (analysis_id,)
        )
        revision = row["revision"] + 1
        await self.jobs.events.append_in(
            tx, "analysis.updated", context=context, owner_key=_OWNER, payload={"analysis_id": analysis_id, "revision": revision, "state": "corrected"}
        )
        if entry_key:
            return 200, {**_public(changed[0]), "analysis_revision": revision}
        return 200, {"analysis_id": analysis_id, "revision": revision, "items": [_public(entry) for entry in changed]}

    def _correction_selection(self, entries: list[dict], body: dict, entry_key: str | None) -> list[dict]:
        if entry_key:
            selected = [entry for entry in entries if entry["entry_key"] == entry_key]
            if not selected:
                raise MediaWorkflowError("NOT_FOUND", "分享文件不属于本次分析")
        else:
            selected = self._select(entries, body["selection"])
        episode_map = body.get("episode_map", {})
        if set(episode_map) - {entry["entry_key"] for entry in selected}:
            raise MediaWorkflowError("VALIDATION_ERROR", "季集映射包含未选择的文件")
        return selected

    async def request_receive(self, context: CommandContext, key: str, analysis_id: str, body: dict) -> tuple[int, dict]:
        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            row, manifest = await self._snapshot(tx, analysis_id)
            if row["revision"] != body["expected_revision"] or row["state"] != "succeeded" or not manifest["complete"]:
                raise MediaWorkflowError("PLAN_STALE", "分享分析版本已变化或快照未完整返回")
            entries = self._select(manifest["entries"], body["selection"])
            binding = await tx.fetchone("SELECT state,provider_id FROM mw_bindings WHERE binding_id=?", (body["binding_id"],))
            if binding is None or binding["state"] != "verified":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "接收目标绑定未验证")
            control = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
            manifest_request = json.loads(row["input_json"])
            config = await tx.fetchone("SELECT payload_json FROM mw_config_versions WHERE revision=?", (control["active_config_revision"],))
            entries = share_targets(entries, OrganizationConfig.model_validate(json.loads(config[0]).get("organization", {})), mode=manifest_request["mode"])
            entries = [{**leaf, "target_root_id": "0" if leaf.get("cloud_absolute") else body["target_root_id"]} for leaf in entries]
            credential = await self.secrets.get(manifest_request["secret_ref"], purpose="share_access", owner_ref=_OWNER, now_ms=self.jobs.clock(), tx=tx)
            provider = credential.get("provider", "pan115")
            if binding["provider_id"] != provider or credential.get("binding_id", body["binding_id"]) != body["binding_id"]:
                raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "接收目标与分享来源账号不符")
            payload = {
                "plan_kind": "share_receive",
                "provider": provider,
                "analysis_id": analysis_id,
                "share_analysis_revision": row["revision"],
                "entries": entries,
                "secret_ref": manifest_request["secret_ref"],
                "source_root_id": manifest_request["root_id"],
                "binding_id": body["binding_id"],
                "target_root_id": body["target_root_id"],
            }
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "plan.build",
                    analysis_id,
                    uuid4().hex,
                    payload,
                    control["active_config_revision"],
                    _OWNER,
                    context,
                ),
            )
            return 202, asdict(receipt)

        return await self.requests.execute(context.actor_key, "share.receive_preview", key, {**body, "analysis_id": analysis_id}, command)

    @staticmethod
    def _select(entries: list[dict], selection: dict) -> list[dict]:
        if not isinstance(selection, dict):
            raise MediaWorkflowError("VALIDATION_ERROR", "必须指定一种分享文件选择方式")
        selector = {key: value for key, value in selection.items() if key != "organization_revision"}
        if len(selector) != 1:
            raise MediaWorkflowError("VALIDATION_ERROR", "必须指定一种分享文件选择方式")
        if selection.get("organization_revision") is not None:
            expected = selection["organization_revision"]
            if type(expected) is not int or expected < 0:
                raise MediaWorkflowError("VALIDATION_ERROR", "整理状态版本无效")
            if any(entry.get("_organization_revision", 0) != expected for entry in entries):
                raise MediaWorkflowError("PLAN_STALE", "分享整理状态已变化")
        key, requested = next(iter(selector.items()))
        if key == "filter" and isinstance(requested, dict):
            chosen = _filter(entries, requested)
        elif key in {"entry_keys", "group_keys"} and isinstance(requested, list) and requested and len(requested) <= _LIMIT:
            attr = "entry_key" if key == "entry_keys" else "group_key"
            expected = set(requested)
            chosen = [entry for entry in entries if entry[attr] in expected]
            if {entry[attr] for entry in chosen} != expected:
                raise MediaWorkflowError("PLAN_STALE", "部分选择已不在本次分享分析范围内")
        else:
            raise MediaWorkflowError("VALIDATION_ERROR", "无效的分享文件选择")
        if not 1 <= len(chosen) <= _LIMIT:
            raise MediaWorkflowError("VALIDATION_ERROR", "请选择 1 到 5000 个分享叶子文件")
        return chosen

    async def _lookup_target_folder(self, binding, root, parts, cached):
        key = (root, parts)
        if key not in cached:
            if not parts:
                entry = await self.drive.stat(binding, root)
                if (entry.binding_id, entry.file_id, entry.is_dir) != (binding, root, True):
                    raise MediaWorkflowError("PLAN_STALE", "分享接收根目录身份已变化")
                cached[key] = root
            else:
                parent = await self._lookup_target_folder(binding, root, parts[:-1], cached)
                entry = await find_named(self.drive, binding, parent, parts[-1]) if parent is not None else None
                if entry and (not entry.is_dir or entry.name != parts[-1]):
                    raise MediaWorkflowError("PATH_CONFLICT", "分享接收目录与已有条目冲突")
                cached[key] = entry.file_id if entry else None
        return cached[key]

    async def build_receive_plan(self, execution: JobExecution) -> JobOutcome:
        args = execution.job["input"]
        actions, conflicts = [], []
        reserved = set()
        async with self.db.transaction() as tx:
            source, _ = await self._snapshot(tx, args["analysis_id"])
        use_quality = self.drive is not None and json.loads(source["input_json"]).get("mode") == "tmdb"
        policy = SubscriptionQuality.model_validate(execution.job["config_snapshot"].get("subscription_defaults", {}).get("quality", {})).at_revision(
            execution.job["config_revision"]
        )
        matches = {
            item["entry_key"]: {**item, "metadata": item, "evidence": {"canonical": item.get("canonical"), "quality": item.get("quality")}}
            for item in args["entries"]
            if use_quality and item.get("kind") == "video" and item.get("tmdb_id") and item.get("decision") in {"auto", "manual"}
        }
        ranks = {key: media_quality_rank(match, policy) for key, match in matches.items()}
        ordered = sorted(args["entries"], key=lambda item: (item["entry_key"] not in ranks, tuple(-r for r in ranks.get(item["entry_key"], ()))))
        existing_roots = {}
        selected_slots = set()
        skipped_entries = set()
        replacement_details = {}
        if matches:
            await self.drive.verify_binding(args["binding_id"])
        for item in ordered:
            path = item.get("target_relative_path", item["relative_path"])
            _split_path(path)
            target_root = item.get("target_root_id", "0" if item.get("cloud_absolute") else args["target_root_id"])
            destination = {"relative_path": path, "target_root_id": target_root}
            kind = "receive"
            match = matches.get(item["entry_key"])
            if match:
                folder = _split_path(path)[:-1]
                parent = await self._lookup_target_folder(args["binding_id"], target_root, folder, existing_roots)
                media = media_slots(match)
                slots = {(target_root, folder, slot) for slot in media}
                existing = await existing_media_versions(self.db, self.drive, args["binding_id"], parent, match, policy, parent_names=folder) if parent else []
                covered, old_files = quality_replacements(media, existing, ranks[item["entry_key"]])
                if slots and slots <= selected_slots:
                    destination["reason_code"] = "QUALITY_BATCH_DUPLICATE"
                elif covered:
                    destination.update(reason_code="QUALITY_NOT_BETTER", existing=[entry.summary() for entry in existing])
                elif old_files:
                    destination["replacement"] = {"old_files": old_files, "destination": path, "rank": list(ranks[item["entry_key"]])}
                    replacement_details[item["entry_key"]] = await replacement_artifacts(self.db, old_files)
                selected_slots.update(slots)
            elif item.get("companion_entry_key") in skipped_entries:
                destination["reason_code"] = "QUALITY_PRIMARY_SKIPPED"
            if destination.get("reason_code"):
                kind = "skip"
                skipped_entries.add(item["entry_key"])
            key = (target_root, name_key(path))
            if kind == "receive" and (key in reserved or item["size"] is None and not item.get("sha1")):
                reason = "PATH_CONFLICT" if key in reserved else "SHARE_EVIDENCE_INCOMPLETE"
                conflicts.append({"entry_key": item["entry_key"], "code": reason, "relative_path": path})
                continue
            if kind == "receive":
                reserved.add(key)
            ordinal = len(actions)
            operation_key = "receive_" + hashlib.sha256(f"{execution.claim.job_id}:{item['entry_key']}".encode()).hexdigest()
            actions.append(
                PlanAction(
                    f"action_{ordinal}",
                    kind,
                    {"entry_key": item["entry_key"]},
                    _public(item),
                    destination,
                    operation_key,
                    ordinal,
                )
            )
        async with self.db.transaction() as tx:
            job = await self.jobs.assert_fence(tx, execution.claim, for_dispatch=True)
            row, manifest = await self._snapshot(tx, args["analysis_id"])
            if row["revision"] != args["share_analysis_revision"] or row["state"] != "succeeded" or not manifest["complete"]:
                raise MediaWorkflowError("PLAN_STALE", "分享分析版本已变化")
            plan_id = await self.plans.create_in(
                tx,
                job_id=execution.claim.job_id,
                kind="share_receive",
                binding_id=args["binding_id"],
                config_revision=job["config_revision"],
                inputs={
                    **{key: args[key] for key in ("share_analysis_revision", "target_root_id", "secret_ref", "entries", "source_root_id")},
                    "provider": args.get("provider", "pan115"),
                    "replacement_artifacts": replacement_details,
                },
                actions=actions,
                share_analysis_job_id=args["analysis_id"],
                conflicts=conflicts,
            )
        return JobOutcome("succeeded", {"plan_id": plan_id})
