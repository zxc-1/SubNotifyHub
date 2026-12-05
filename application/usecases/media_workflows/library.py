"""Native media library commands and read models."""

import asyncio
from dataclasses import asdict
from uuid import uuid4

from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.db import SqlTransaction
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.library import LibraryStore


def _entry_view(metadata: dict) -> dict:
    return {name: value for name, value in metadata.items() if name != "pickcode"}


class LibraryCommands:
    def __init__(self, library: LibraryStore, drive: MediaDrivePort, jobs: JobStore, requests: IdempotencyStore) -> None:
        self.library = library
        self.drive = drive
        self.jobs = jobs
        self.requests = requests
        self._verify_lock = asyncio.Lock()

    async def list_bindings(self) -> list[dict]:
        return await self.library.list_bindings()

    async def verify_binding(self, context: CommandContext, key: str) -> tuple[int, dict]:
        if not key.strip() or len(key) > 256:
            raise MediaWorkflowError("VALIDATION_ERROR", "命令必须包含有效的 Idempotency-Key")
        async with self._verify_lock:
            verify = getattr(self.drive, "verify_default_binding", None)
            if verify is None:
                raise MediaWorkflowError("ACTION_NOT_SUPPORTED", "默认 115 账号绑定验证不可用")
            existing = await self.library.db.fetchone(
                "SELECT 1 FROM mw_idempotency WHERE actor_key=? AND operation='bindings.verify' AND request_key=?",
                (context.actor_key, key),
            )
            binding = await verify() if existing is None else None

            async def command(tx: SqlTransaction) -> tuple[int, dict]:
                if binding is None:
                    raise MediaWorkflowError("IDEMPOTENCY_IN_PROGRESS", "绑定验证请求等待原始结果")
                return 200, binding.public()

            return await self.requests.execute(context.actor_key, "bindings.verify", key, {}, command)

    async def directories(
        self,
        binding_id: str,
        parent_id: str,
        cursor: str | None,
        limit: int,
        *,
        include_files: bool = True,
    ) -> dict:
        page = await self.drive.list_page(binding_id, parent_id, cursor, limit)
        if not page.complete and page.next_cursor is None:
            raise MediaWorkflowError("SCAN_INCOMPLETE", "115 目录已变化，需重新分页", retryable=True)
        return {
            "items": [_entry_view(asdict(entry)) for entry in page.entries if include_files or entry.is_dir],
            "next_cursor": page.next_cursor,
            "total": None,
        }

    async def subscription_directory(self, *, for_picker: bool = False) -> dict:
        async with self.library.db.transaction() as tx:
            config = await ConfigStore(self.library.db).get(tx=tx)
            target = config["values"]["subscription_defaults"]["target"]
            expected_id = target["binding_id"] if target else None
            if for_picker and expected_id and not await tx.fetchone("SELECT 1 FROM mw_cloud_accounts WHERE binding_id=?", (expected_id,)):
                # A local account can be replaced; the picker must let the user choose its new directory.
                expected_id = None
            binding = await self.library.verified_default_binding(expected_id, tx=tx)
            account = await tx.fetchone("SELECT default_root_id FROM mw_cloud_accounts WHERE binding_id=? AND enabled=1", (binding.binding_id,))
        root = target["root_id"] if target and target["binding_id"] == binding.binding_id else account[0] if account else "0"
        return {"revision": config["revision"], "binding_id": binding.binding_id, "root_id": root}

    async def verify_subscription_directory(self, binding_id: str, root_id: str) -> None:
        await self.library.verified_default_binding(binding_id)
        await self.drive.verify_binding(binding_id)
        root = await self.drive.stat(binding_id, root_id)
        if (root.binding_id, root.file_id, root.is_dir) != (binding_id, root_id, True):
            raise MediaWorkflowError("VALIDATION_ERROR", "请选择该 115 账号中的目录")

    async def set_subscription_directory(self, context: CommandContext, binding_id: str, root_id: str, revision: int, key: str) -> dict:
        operation = "subscription.default_directory"
        target = {"binding_id": binding_id, "root_id": root_id}
        request = {**target, "revision": revision}
        previous = await self.requests.replay(context.actor_key, operation, key, request)
        if previous is not None:
            return previous[1]
        await self.verify_subscription_directory(binding_id, root_id)

        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            await self.library.verified_default_binding(binding_id, tx=tx)
            result = await ConfigStore(self.library.db).update_in(tx, revision, {"subscription_defaults": {"target": target}}, context.actor_key)
            await self.jobs.events.append_in(
                tx, "log.recorded", context=context, owner_key=LIBRARY_OWNER, payload={"message": "已更新新订阅的默认目录", "revision": result["revision"]}
            )
            return 200, {**target, "revision": result["revision"]}

        _, result = await self.requests.execute(context.actor_key, operation, key, request, command)
        return result

    async def scan(self, context: CommandContext, key: str, body: dict) -> tuple[int, dict]:
        async def command(tx: SqlTransaction) -> tuple[int, dict]:
            binding = await self.library.binding(body["binding_id"], tx=tx)
            if binding.state != "verified":
                code = "ACCOUNT_IDENTITY_CHANGED" if binding.state == "identity_changed" else "CREDENTIAL_UNAVAILABLE"
                raise MediaWorkflowError(code, "扫描需要已经验证的 115 账号绑定")
            config = await tx.fetchone("SELECT active_config_revision FROM mw_runtime_control WHERE singleton=1")
            job = await self.jobs.create_in(
                tx,
                JobCommand("library.scan", f"{binding.binding_id}:{body['root_id']}", uuid4().hex, body, config[0], LIBRARY_OWNER, context),
            )
            return 202, asdict(job)

        return await self.requests.execute(context.actor_key, "library.scan", key, body, command)

    async def snapshot(self, snapshot_id: str) -> dict:
        return await self.library.get_snapshot(snapshot_id)

    async def snapshot_files(
        self,
        snapshot_id: str,
        cursor: str | None,
        limit: int,
        *,
        is_dir: bool | None,
        extension: str | None,
    ) -> dict:
        page = await self.library.list_files(snapshot_id, cursor=cursor, limit=limit, is_dir=is_dir, extension=extension)
        return {**page, "items": [_entry_view(item) for item in page["items"]]}
