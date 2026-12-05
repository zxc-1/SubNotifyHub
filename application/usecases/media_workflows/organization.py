"""Accept an organization preview with a frozen selection and configuration revision."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import TYPE_CHECKING
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.config import OrganizationConfig
from services.media_workflows.db import SqlTransaction
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore

if TYPE_CHECKING:
    from services.media_workflows.stores.analysis import AnalysisStore


class OrganizationCommands:
    def __init__(self, analyses: AnalysisStore, jobs: JobStore, requests: IdempotencyStore) -> None:
        self.analyses = analyses
        self.jobs = jobs
        self.requests = requests

    async def create(self, context: CommandContext, key: str, body: dict) -> tuple[int, dict]:
        operation = "organization.preview"
        request = body
        if body.get("operation_mode", "none") == "none":
            # Older requests shared one digest for the absent and explicit "none" modes.
            legacy = {**body, "operation_mode": "none"}
            if "operation_mode" in body:
                request = {**body, "operation_mode_explicit": True}
            previous = await self.requests.replay(context.actor_key, operation, key, request, previous_inputs=lambda _: (legacy,))
            if previous is not None:
                return previous

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            analysis = await tx.fetchone(
                """SELECT a.analysis_id FROM mw_analyses a JOIN mw_jobs j ON j.job_id=a.job_id
                    WHERE a.analysis_id=? AND j.owner_key=?""",
                (body["analysis_id"], LIBRARY_OWNER),
            )
            if analysis is None:
                raise MediaWorkflowError("NOT_FOUND", "分析不存在")
            matches = await self.analyses.freeze_selection(body["analysis_id"], body["analysis_revision"], body["selection"], tx=tx)
            if not 1 <= len(matches) <= 5000:
                raise MediaWorkflowError("VALIDATION_ERROR", "请选择 1 到 5000 个叶子文件")
            config = await tx.fetchone(
                """SELECT revision,payload_json FROM mw_config_versions
                   WHERE revision=(SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1)"""
            )
            naming = body.get("naming", {})
            expected_config = naming.get("config_revision")
            if expected_config is not None and expected_config != config["revision"]:
                raise MediaWorkflowError("PLAN_STALE", "整理规则版本已变化，请重新加载后预览")
            organization = OrganizationConfig.model_validate(json.loads(config["payload_json"]).get("organization", {}))
            rule_ids = naming.get("rule_ids")
            if rule_ids is not None and set(rule_ids) - {rule.rule_id for rule in organization.rules}:
                raise MediaWorkflowError("VALIDATION_ERROR", "所选整理规则不存在")
            operation_mode = body.get("operation_mode", organization.default_operation_mode)
            frozen = []
            for match in matches:
                view = {
                    name: match[name]
                    for name in ("match_id", "binding_id", "file_id", "relative_path", "media_type", "tmdb_id", "episodes", "decision", "evidence")
                }
                view["metadata"] = {name: match["metadata"][name] for name in ("binding_id", "file_id", "parent_id", "name", "size", "sha1", "is_dir")}
                frozen.append(view)
            receipt = await self.jobs.create_in(
                tx,
                JobCommand(
                    "plan.build",
                    body["analysis_id"],
                    uuid4().hex,
                    {**body, "operation_mode": operation_mode, "matches": frozen, "plan_kind": "organize"},
                    config["revision"],
                    LIBRARY_OWNER,
                    context,
                ),
            )
            return 202, asdict(receipt)

        return await self.requests.execute(context.actor_key, operation, key, request, command)
