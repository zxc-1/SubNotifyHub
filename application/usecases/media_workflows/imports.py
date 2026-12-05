"""Admit explicit, idempotent legacy preview, commit and STRM takeover commands."""

from dataclasses import asdict
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import SqlTransaction
from services.media_workflows.library.legacy_import import LegacyImportService, validate_legacy_payload
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore


class ImportCommands:
    def __init__(self, service: LegacyImportService, jobs: JobStore, requests: IdempotencyStore, *, adoption=None) -> None:
        self.service = service
        self.jobs = jobs
        self.requests = requests
        self.adoption = adoption

    async def _submit(self, tx: SqlTransaction, context: CommandContext, kind: str, subject: str, key: str, payload: dict) -> tuple[int, dict]:
        row = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
        receipt = await self.jobs.create_in(tx, JobCommand(kind, subject, key, payload, row[0], LIBRARY_OWNER, context))
        return 202, asdict(receipt)

    async def preview(self, context: CommandContext, key: str, body: dict) -> tuple[int, dict]:
        validate_legacy_payload(body)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            return await self._submit(tx, context, "legacy.preview", body["source_instance_id"], uuid4().hex, body)

        return await self.requests.execute(context.actor_key, "legacy.preview", key, body, command)

    async def commit(self, context: CommandContext, key: str, import_id: str, *, expected_revision: int, digest: str) -> tuple[int, dict]:
        payload = {"import_id": import_id, "expected_revision": expected_revision, "digest": digest}

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            await self.service.confirm_in(tx, import_id, expected_revision, digest)
            return await self._submit(tx, context, "legacy.import", import_id, f"legacy.import:{import_id}:{digest}", payload)

        return await self.requests.execute(context.actor_key, "legacy.import", key, payload, command)

    async def strm_plan(
        self,
        context: CommandContext,
        key: str,
        import_id: str,
        *,
        expected_revision: int,
        profile_id: str,
        direction: str,
        relative_paths: list[str],
        original_plan_id: str | None = None,
    ) -> tuple[int, dict]:
        if self.adoption is None:
            raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "旧 STRM 接管与回滚不可用")
        if direction not in {"adopt", "rollback"} or (direction == "rollback") != bool(original_plan_id) or not 1 <= len(relative_paths) <= 5000:
            raise MediaWorkflowError("VALIDATION_ERROR", "接管计划需要路径、方向与对应原计划")
        payload = {
            "plan_kind": "strm_adopt",
            "import_id": import_id,
            "expected_revision": expected_revision,
            "profile_id": profile_id,
            "direction": direction,
            "relative_paths": sorted(set(relative_paths)),
            "original_plan_id": original_plan_id,
        }

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            await self.adoption.check_subject_in(tx, import_id, expected_revision, profile_id)
            return await self._submit(tx, context, "plan.build", profile_id, uuid4().hex, payload)

        return await self.requests.execute(context.actor_key, "legacy.strm_preview", key, payload, command)
