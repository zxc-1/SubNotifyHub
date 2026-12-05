"""Queue admitted Telegram shares and execute their frozen automatic action."""

import hashlib
from dataclasses import replace

from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.subscription_entrypoints import entry_context, library_actor
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobCommand
from domain.media_workflows.share_links import account_share_credential
from domain.media_workflows.states import TERMINAL_JOB_STATES
from services.media_workflows.bot_organization_notifications import reply_in
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.parser import VIDEO_EXTENSIONS, extension
from services.media_workflows.library.recognition import recognition_hints
from services.media_workflows.library.share_analysis import _credential
from services.media_workflows.library.share_naming import share_targets
from services.media_workflows.stores.job_errors import recorded_error_code

KIND = "bot.organization"
_INTERVAL = 1000


class BotOrganization:
    def __init__(self, runtime):
        self.runtime = runtime
        self.db = runtime.db
        self.jobs = runtime.jobs

    async def admit(
        self, *, chat_id: int, user_id: int, message_id: int, update_id: str, urls: list[str], tmdb_id=None, season=None, media_type=None, hint_text=None
    ) -> list[str]:
        if not urls or not chat_id or not user_id or not message_id:
            return []
        actor = library_actor("tg", str(user_id))
        context = entry_context(actor, "tg", self.runtime.backend_instance_id)
        async with self.db.transaction() as tx:
            saved = await self.runtime.config.get(tx=tx)
            config = saved["values"]["bot_organization"]
            if not config["enabled"]:
                return []
            recognition = recognition_hints(tmdb_id=tmdb_id, season=season, media_type=media_type, hint_text=hint_text)
            target = config["target"] or saved["values"]["subscription_defaults"]["target"]
            if not target:
                raise MediaWorkflowError("VALIDATION_ERROR", "请先选择机器人整理或订阅的目标目录")
            binding = await self.runtime.library.binding(target["binding_id"], tx=tx)
            if binding.state != "verified":
                raise MediaWorkflowError("CREDENTIAL_UNAVAILABLE", "机器人分享处理需要已验证的网盘账号")
            ids = []
            pending = await tx.fetchone(
                """SELECT job_id FROM mw_jobs WHERE kind=? AND json_extract(input_json,'$.chat_id')=?
                   AND state NOT IN ('succeeded','failed','partial_success','cancelled') ORDER BY rowid DESC LIMIT 1""",
                (KIND, chat_id),
            )
            predecessor = pending[0] if pending else None
            for url in urls:
                secret = account_share_credential(url, None) or _credential(url, None)
                provider = secret.get("provider", "pan115")
                if provider != binding.provider_id:
                    raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "机器人分享与目标账号的网盘类型不一致")
                code = secret["share_code"]
                if provider != "pan115":
                    secret["binding_id"] = binding.binding_id
                    code = provider + ":" + code
                identity = hashlib.sha256(f"{chat_id}/{user_id}/{message_id}/{code}".encode()).hexdigest()
                existing = await tx.fetchone("SELECT job_id FROM mw_jobs WHERE kind=? AND dedupe_key=?", (KIND, identity))
                if existing:
                    if existing[0] not in ids:
                        ids.append(existing[0])
                    continue
                ref = await self.runtime.secrets.put(secret, purpose="share_access", owner_ref=LIBRARY_OWNER, created_at_ms=self.jobs.clock(), tx=tx)
                payload = {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "message_id": message_id,
                    "update_id": update_id,
                    "action": config["action"],
                    "silent_mode": config["silent_mode"],
                    "target": target,
                    "secret_ref": ref,
                    "provider": provider,
                    "predecessor": predecessor,
                    "recognition": recognition,
                }
                receipt = await self.jobs.create_in(tx, JobCommand(KIND, identity, identity, payload, saved["revision"], LIBRARY_OWNER, context))
                await reply_in(self.runtime.outbox, tx, self.runtime.events, receipt.job_id, LIBRARY_OWNER, context, 1, payload, "queued")
                ids.append(receipt.job_id)
                predecessor = receipt.job_id
            return ids

    async def _child(self, execution, phase, kind, subject, payload):
        claim = execution.claim
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            context = replace(execution.context, parent_trace_id=execution.context.trace_id, parent_span_id=execution.span_id)
            command = JobCommand(
                kind, subject, f"bot:{claim.job_id}:{phase}", payload, execution.job["config_revision"], LIBRARY_OWNER, context, parent_job_id=claim.job_id
            )
            return (await self.jobs.create_in(tx, command)).job_id

    async def _started(self, execution):
        claim = execution.claim
        async with self.db.transaction() as tx:
            await self.jobs.assert_fence(tx, claim, for_dispatch=True)
            if await tx.fetchone("SELECT 1 FROM mw_job_steps WHERE job_id=? AND step_key='bot.started'", (claim.job_id,)):
                return
            await self.jobs.checkpoint_in(tx, claim, "bot.started", {"state": "confirmed"})
            await reply_in(
                self.runtime.outbox,
                tx,
                self.runtime.events,
                claim.job_id,
                LIBRARY_OWNER,
                execution.context,
                claim.attempt_no,
                execution.job["input"],
                "started",
            )

    async def _subscription(self, execution, leaf):
        body = execution.job["input"]
        actor = library_actor("tg", str(body["user_id"]))
        commands = self.runtime.subscription_commands
        key = "bot:" + execution.claim.job_id
        # Attach the observed share before activating a new subscription that uses manual sources.
        payload = {
            "media_type": leaf["media_type"],
            "tmdb_id": leaf["tmdb_id"],
            "title": leaf["title"],
            "target": body["target"],
            "selection": {"mode": "all"},
            "lifecycle": "paused",
            "schedule": {"enabled": True},
        }
        result = await commands.ensure(actor, payload, key + ":ensure", context=execution.context, merge_existing_selection=False)
        item = result["subscription"]
        secret = await self.runtime.secrets.get(body["secret_ref"], purpose="share_access", owner_ref=LIBRARY_OWNER, now_ms=self.jobs.clock())
        provider = secret.get("provider", "pan115")
        urls = {"pan115": "https://115.com/s/", "quark": "https://pan.quark.cn/s/", "uc": "https://drive.uc.cn/s/", "cloud189": "https://cloud.189.cn/t/"}
        source = await commands.add_source(
            actor,
            item["subscription_id"],
            item["revision"],
            urls[provider] + secret["share_code"],
            secret.get("receive_code", secret.get("password")),
            key + ":source",
            context=execution.context,
        )
        if result["created"]:
            await commands.resume(actor, item["subscription_id"], source["revision"], key + ":resume", context=execution.context)
        return item["subscription_id"]

    @staticmethod
    def _wait(job_id, now):
        return JobOutcome("waiting_external", {"dependency_job_ids": [job_id]}, available_at_ms=now + _INTERVAL)

    @staticmethod
    def _destinations(entries, config, root_id):
        # Absolute organization rules address the account root instead of the chosen target directory.
        return [{**leaf, "target_root_id": "0" if leaf["cloud_absolute"] else root_id} for leaf in share_targets(entries, config, mode="tmdb")]

    async def execute(self, execution: JobExecution) -> JobOutcome:
        body = execution.job["input"]
        previous = body.get("predecessor")
        if previous:
            prior = await self.db.fetchone("SELECT state FROM mw_jobs WHERE job_id=?", (previous,))
            if prior and prior["state"] not in TERMINAL_JOB_STATES:
                return JobOutcome("waiting_retry", available_at_ms=self.jobs.clock() + _INTERVAL)
        await self._started(execution)
        helpers = self.runtime.automations
        provider = body.get("provider", "pan115")
        analysis_id = await self._child(
            execution,
            "analysis",
            "share.analyze",
            provider,
            {"secret_ref": body["secret_ref"], "root_id": "0", "mode": "tmdb", "recognition": body.get("recognition", {})},
        )
        if not await helpers._require(analysis_id):
            return self._wait(analysis_id, self.jobs.clock())
        revision, manifest = await helpers._manifest(analysis_id)
        videos = [leaf for leaf in manifest if extension(leaf["name"]) in VIDEO_EXTENSIONS]
        if not videos:
            raise MediaWorkflowError("NOT_FOUND", "分享清单中没有媒体文件")
        action = body["action"]
        target = body["target"]
        if action == "generate_strm":
            request = {
                "analysis_id": analysis_id,
                "expected_revision": revision,
                "entry_keys": [leaf["entry_key"] for leaf in videos],
                "binding_id": target["binding_id"],
                "target_root_id": target["root_id"],
            }
            _, written = await self.runtime.share_playback.issue(execution.context, execution.claim.job_id + ":strm", request)
            return JobOutcome("succeeded", {"action": action, "committed_artifacts": len(written["items"])})
        config = OrganizationConfig.model_validate(execution.job["config_snapshot"].get("organization", {}))
        resolved_videos = [leaf for leaf in videos if leaf.get("tmdb_id") and leaf["decision"] in {"auto", "manual"}]
        if not resolved_videos:
            raise MediaWorkflowError("ANALYSIS_REVIEW_REQUIRED", "分享文件无法确认作品身份")
        video_keys = {leaf["entry_key"] for leaf in resolved_videos}
        entries = [
            leaf
            for leaf in manifest
            if leaf["entry_key"] in video_keys
            or (leaf.get("kind") == "subtitle" and leaf["decision"] in {"auto", "manual"} and leaf.get("companion_entry_key") in video_keys)
        ]
        selected = self._destinations(entries, config, target["root_id"])
        result = {"action": action, "unmatched_files": len(videos) - len(resolved_videos)}
        if action == "subscribe_and_organize":
            identities = {(entry["media_type"], entry["tmdb_id"]) for entry in resolved_videos}
            if len(identities) == 1 and len(resolved_videos) == len(videos):
                result["subscription_id"] = await self._subscription(execution, resolved_videos[0])
            else:
                result["action"] = "organize"
        build = await self._child(
            execution,
            "receive-plan",
            "plan.build",
            analysis_id,
            {
                "plan_kind": "share_receive",
                "provider": provider,
                "analysis_id": analysis_id,
                "share_analysis_revision": revision,
                "entries": selected,
                "binding_id": target["binding_id"],
                "target_root_id": target["root_id"],
                "source_root_id": "0",
                "secret_ref": body["secret_ref"],
            },
        )
        if not (prepared := await helpers._require(build)):
            return self._wait(build, self.jobs.clock())
        plan = await self.runtime.plans.get(prepared["result"]["plan_id"])
        receive = await helpers._plan_child(execution, "receive", plan)
        outcome = await self.jobs.get(receive, owner_key=LIBRARY_OWNER)
        if outcome["state"] not in TERMINAL_JOB_STATES:
            return self._wait(receive, self.jobs.clock())
        return JobOutcome(outcome["state"], {**(outcome["result"] or {}), **result, "receive_job_id": receive}, code=recorded_error_code(outcome))

    async def control(self, execution: JobExecution) -> JobOutcome:
        async with self.db.transaction() as tx:
            parent = await self.jobs.assert_fence(tx, execution.claim)
            children = await tx.fetchall("SELECT job_id,state,revision FROM mw_jobs WHERE parent_job_id=?", (execution.claim.job_id,))
            live = [child for child in children if child["state"] not in TERMINAL_JOB_STATES]
            cancelled = parent["cancel_requested_at_ms"] is not None
            timed_out = parent["error_code"] == "TASK_TIMEOUT"
            if cancelled or timed_out:
                for child in live:
                    if child["state"] not in {"cancel_requested", "reconciling"}:
                        await self.jobs.cancel_in(tx, child["job_id"], child["revision"], context=execution.context, owner_key=LIBRARY_OWNER)
                if live or timed_out and parent["state"] == "waiting_external":
                    return JobOutcome("reconciling", available_at_ms=self.jobs.clock() + _INTERVAL, code="TASK_TIMEOUT" if timed_out else None)
                return JobOutcome("cancelled" if cancelled else "failed", code="TASK_TIMEOUT" if timed_out else None)
            if live:
                return self._wait(live[0]["job_id"], self.jobs.clock())
        return JobOutcome("queued")
