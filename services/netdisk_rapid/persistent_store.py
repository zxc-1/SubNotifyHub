from __future__ import annotations

import asyncio
import dataclasses
import json
from contextlib import asynccontextmanager
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, AsyncIterator

from core.data_paths import resolve_file_with_data_fallback
from core.db.aiosqlite_lifecycle import close_aiosqlite_connection
from core.logging import get_biz_logger_adapter
from domain.netdisk_connections.enums import RouteMode
from services.netdisk_rapid import persistent_batch_state
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    BatchTaskRecord,
    LinkCacheRecord,
    MaterialCacheKey,
    MaterialCacheRecord,
    OpenListTransferOperation,
    ProofCacheKey,
    SourceDisposition,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TempResourceOwnerRecord,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.sanitization import redact_sensitive_text
from services.netdisk_rapid.store_queries import find_batch_task, initialize_query_indexes, query_page
from services.netdisk_rapid.task_store import (
    AsyncInMemoryNetdiskRapidStore,
    TaskStatusFilter,
    _apply_batch_patch,
    _apply_task_patch,
    _lifecycle_matches,
    _resource_not_owned,
    _status_counts,
    _task_version_matches,
)
from services.netdisk_rapid.temporary_marker import TemporaryMark

try:  # pragma: no cover - exercised in environments with optional dep installed
    import aiosqlite  # type: ignore
except ImportError:  # pragma: no cover
    aiosqlite = None  # type: ignore

biz = get_biz_logger_adapter(__name__)


class PersistentNetdiskRapidStore(AsyncInMemoryNetdiskRapidStore):
    """Isolated SQLite-backed netdisk rapid runtime store.

    Uses a small JSON KV schema to keep P0+P1 runtime state independent from
    the production application database. A fresh aiosqlite connection is opened
    per operation to avoid event-loop affinity issues in tests and app reloads.
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        super().__init__()
        if db_path is None:
            resolved, _used_fallback = resolve_file_with_data_fallback(
                "/data/netdisk_rapid/runtime.db",
                fallback_name="netdisk_rapid/runtime.db",
            )
            self._db_path = resolved
        else:
            self._db_path = Path(db_path)
        # 实体级锁：串行化同一 task/batch 的 read-modify-write，避免跨 await 的丢更新竞态（懒创建）。
        self._entity_locks: dict[str, asyncio.Lock] = {}
        self._connection_init_lock = asyncio.Lock()
        self._connection_initialized = False

    def _lock_for(self, key: str) -> asyncio.Lock:
        lock = self._entity_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._entity_locks[key] = lock
        return lock

    async def create_task(self, record: TransferTaskRecord) -> TransferTaskRecord:
        stored = await super().create_task(record)
        await self._put("task", record.task_id, _task_without_plain_secret(stored))
        return stored

    async def record_legacy_creation(self, created_at: datetime) -> None:
        timestamp = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=UTC)
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cursor = await conn.execute(
                "SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?",
                ("migration_metric", "legacy_last_created_at"),
            )
            row = await cursor.fetchone()
            previous: datetime | None = None
            if row is not None:
                try:
                    previous = datetime.fromisoformat(str(json.loads(row["payload"])["created_at"]))
                except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                    previous = None
            if previous is None or timestamp > previous:
                await conn.execute(
                    "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
                    (
                        "migration_metric",
                        "legacy_last_created_at",
                        json.dumps({"created_at": timestamp.isoformat()}, ensure_ascii=False, sort_keys=True),
                    ),
                )
            await conn.commit()
        if self._legacy_last_created_at is None or timestamp > self._legacy_last_created_at:
            self._legacy_last_created_at = timestamp

    async def last_legacy_creation(self) -> datetime | None:
        row = await self._get("migration_metric", "legacy_last_created_at")
        if row is None:
            return None
        try:
            value = datetime.fromisoformat(str(row["created_at"]))
        except (KeyError, TypeError, ValueError):
            return None
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)

    async def get_task(self, task_id: str) -> TransferTaskRecord | None:
        row = await self._get("task", task_id)
        if row is None:
            return None
        decoded = _decode_task(row)
        in_memory = self._tasks.get(task_id)
        if in_memory is not None and in_memory.source_password is not None:
            decoded = replace(
                decoded,
                source_password=in_memory.source_password,
                source_password_required=in_memory.source_password_required or decoded.source_password_required,
            )
        return decoded

    async def delete_task(self, task_id: str) -> None:
        async with self._lock_for(f"task:{task_id}"):
            current = await self.get_task(task_id)
            if current is None:
                raise KeyError(task_id)
            async with self._connection() as conn:
                await conn.execute("BEGIN IMMEDIATE")
                await conn.execute(
                    "DELETE FROM netdisk_rapid_kv WHERE kind = ? AND key = ?",
                    ("task", task_id),
                )
                await conn.execute(
                    "DELETE FROM netdisk_rapid_kv WHERE kind = ?",
                    (f"attempt:{task_id}",),
                )
                await conn.commit()
            self._tasks.pop(task_id, None)
            self._attempts.pop(task_id, None)

    async def update_task(self, task_id: str, patch: TransferTaskPatch) -> TransferTaskRecord:
        async with self._lock_for(f"task:{task_id}"):
            while True:
                row = await self._get("task", task_id)
                if row is None:
                    raise KeyError(task_id)
                updated = _apply_task_patch(self._decode_task_with_local_secret(row), patch)
                key = ("task", task_id)
                if await self._compare_and_update_kv({key: row}, {key: _task_without_plain_secret(updated)}):
                    self._tasks[task_id] = updated
                    self._notify_task_change(updated, "task.updated")
                    return updated

    async def compare_and_update_task(self, expected: TransferTaskRecord, patch: TransferTaskPatch, *, kv_expected=None, kv_updates=None) -> TransferTaskRecord:
        row = await self._get("task", expected.task_id)
        if row is None or not _task_version_matches(_decode_task(row), expected):
            raise NetdiskRapidError("TASK_RETRY_CONFLICT", "task changed during retry")
        updated = _apply_task_patch(_decode_task(row), patch)
        checks = {("task", expected.task_id): row, **(kv_expected or {})}
        updates = {("task", expected.task_id): _task_without_plain_secret(updated), **(kv_updates or {})}
        if not await self._compare_and_update_kv(checks, updates):
            raise NetdiskRapidError("TASK_RETRY_CONFLICT", "task changed during retry")
        self._tasks[expected.task_id] = updated
        self._notify_task_change(updated, "task.updated")
        return updated

    async def release_retry_owner(self, expected: TransferTaskRecord, resource_id: str, lifecycle_version: int) -> None:
        task = await self._get("task", expected.task_id)
        key = _owner_key_text(resource_id, expected.task_id)
        owner = await self._get("temp_owner", key)
        resource = await self._get("temp_resource", resource_id)
        if task is None or owner is None or resource is None or not _task_version_matches(_decode_task(task), expected):
            return
        if owner["lifecycle_version"] != lifecycle_version or resource["lifecycle_version"] != lifecycle_version:
            return
        await self._compare_and_update_kv(
            {("task", expected.task_id): task, ("temp_owner", key): owner, ("temp_resource", resource_id): resource},
            {("temp_owner", key): {**owner, "active": False, "updated_at": datetime.now(UTC).isoformat()}},
        )

    async def list_tasks(
        self,
        *,
        limit: int,
        cursor: str | None,
        status: TaskStatusFilter,
        order: str = "asc",
    ) -> tuple[tuple[TransferTaskRecord, ...], str | None]:
        # 和内存实现一致：任务列表在状态筛选之前定位 cursor（翻页期间 cursor 任务状态变了，下一页仍从它之后接着走）。
        async with self._connection() as conn:
            rows, next_cursor = await query_page(conn, kind="task", limit=limit, cursor=cursor, status=status, order=order, cursor_before_filter=True)
        return tuple(self._decode_task_with_local_secret(row) for row in rows), next_cursor

    async def count_tasks_by_status(self) -> dict[str, int]:
        # 直接在库里聚合，避免为了计数再解码一遍全量任务。
        async with self._connection() as conn:
            cursor = await conn.execute(
                "SELECT json_extract(payload, '$.status') AS status, COUNT(*) AS total FROM netdisk_rapid_kv WHERE kind = ? GROUP BY status",
                ("task",),
            )
            rows = await cursor.fetchall()
        return _status_counts((row["status"], int(row["total"])) for row in rows)

    def _decode_task_with_local_secret(self, payload) -> TransferTaskRecord:
        record = _decode_task(payload)
        local = self._tasks.get(record.task_id)
        if local is not None and local.source_password is not None:
            record = replace(
                record, source_password=local.source_password, source_password_required=local.source_password_required or record.source_password_required
            )
        return record

    async def find_batch_task(self, *, batch_id: str, source_identity: str, target_type: str, target_cid: str) -> TransferTaskRecord | None:
        async with self._connection() as conn:
            row = await find_batch_task(conn, batch_id=batch_id, source_identity=source_identity, target_type=target_type, target_cid=target_cid)
        return self._decode_task_with_local_secret(row) if row is not None else None

    async def _load_all_tasks(self) -> None:
        in_memory = dict(self._tasks)
        tasks: list[TransferTaskRecord] = []
        for _key, payload in await self._list_kind("task"):
            task = _decode_task(payload)
            current = in_memory.get(task.task_id)
            if current is not None and current.source_password is not None:
                task = replace(
                    task,
                    source_password=current.source_password,
                    source_password_required=current.source_password_required or task.source_password_required,
                )
            tasks.append(task)
        self._tasks = {task.task_id: task for task in tasks}

    async def append_attempt(self, task_id: str, attempt: TransferAttemptRecord) -> TransferAttemptRecord:
        async with self._lock_for(f"task:{task_id}"):
            task = await self.get_task(task_id)
            if task is None:
                raise KeyError(task_id)
            self._tasks[task_id] = task
            stored = await super().append_attempt(task_id, attempt)
            await self._append_attempt_payload(task_id, stored)
            return stored

    async def list_attempts(self, task_id: str) -> tuple[TransferAttemptRecord, ...]:
        return tuple(_decode_attempt(payload) for _key, payload in await self._list_kind(f"attempt:{task_id}"))

    async def _append_attempt_payload(self, task_id: str, attempt: TransferAttemptRecord) -> None:
        kind = f"attempt:{task_id}"
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            cursor = await conn.execute("SELECT MAX(key) AS max_key FROM netdisk_rapid_kv WHERE kind = ?", (kind,))
            row = await cursor.fetchone()
            max_key = row["max_key"] if row is not None else None
            next_index = int(max_key) + 1 if max_key is not None else 0
            await conn.execute(
                "INSERT INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
                (kind, f"{next_index:020d}", json.dumps(_encode(attempt), ensure_ascii=False, sort_keys=True)),
            )
            await conn.commit()

    async def create_batch(self, record: BatchTaskRecord) -> BatchTaskRecord:
        stored = await super().create_batch(record)
        await self._put("batch", record.batch_id, stored)
        return stored

    async def get_batch(self, batch_id: str) -> BatchTaskRecord | None:
        row = await self._get("batch", batch_id)
        return _decode_batch(row) if row is not None else None

    async def list_batches(
        self,
        *,
        limit: int,
        cursor: str | None,
        status: str | None,
    ) -> tuple[tuple[BatchTaskRecord, ...], str | None]:
        async with self._connection() as conn:
            rows, next_cursor = await query_page(conn, kind="batch", limit=limit, cursor=cursor, status=status)
        return tuple(_decode_batch(row) for row in rows), next_cursor

    async def update_batch(self, batch_id: str, patch) -> BatchTaskRecord:
        async with self._lock_for(f"batch:{batch_id}"):
            while True:
                row = await self._get("batch", batch_id)
                if row is None:
                    raise KeyError(batch_id)
                updated = _apply_batch_patch(_decode_batch(row), patch)
                key = ("batch", batch_id)
                if await self._compare_and_update_kv({key: row}, {key: updated}):
                    self._batches[batch_id] = updated
                    return updated

    async def compare_and_update_batch(self, expected: BatchTaskRecord, patch: BatchTaskPatch) -> BatchTaskRecord:
        row = await self._get("batch", expected.batch_id)
        if row is None or _decode_batch(row) != expected:
            raise NetdiskRapidError("BATCH_UPDATE_CONFLICT", "batch changed during submission")
        updated = _apply_batch_patch(_decode_batch(row), patch)
        key = ("batch", expected.batch_id)
        if not await self._compare_and_update_kv({key: row}, {key: updated}):
            raise NetdiskRapidError("BATCH_UPDATE_CONFLICT", "batch changed during submission")
        self._batches[expected.batch_id] = updated
        return updated

    async def upsert_batch_item(self, record: BatchItemRecord) -> BatchItemRecord:
        return await persistent_batch_state.upsert_batch_item(self, record)

    async def list_batch_items(self, batch_id: str) -> tuple[BatchItemRecord, ...]:
        async with self._connection() as conn:
            return await persistent_batch_state.list_batch_items(conn, batch_id)

    async def recompute_batch_counters(self, batch_id: str) -> BatchTaskRecord:
        return await persistent_batch_state.recompute_batch(self, batch_id, include_status=False)

    async def recompute_batch_status(self, batch_id: str) -> BatchTaskRecord:
        return await persistent_batch_state.recompute_batch(self, batch_id, include_status=True)

    async def sync_batch_child(self, record: TransferTaskRecord) -> BatchTaskRecord | None:
        return await persistent_batch_state.sync_batch_child(self, record)

    async def reset_retryable_batch_children(self, batch_id: str) -> tuple[BatchItemRecord, ...]:
        return await persistent_batch_state.reset_retryable_batch_children(self, batch_id)

    async def save_material_record(self, record: MaterialCacheRecord) -> MaterialCacheRecord:
        await super().save_material_record(record)
        await self._put("material", _material_key_text(record.key), record)
        return record

    async def get_material_record(self, key: MaterialCacheKey) -> MaterialCacheRecord | None:
        payload = await self._get("material", _material_key_text(key))
        return _decode_material(payload) if payload is not None else None

    async def save_proof_record(self, key: ProofCacheKey, sign_val: str) -> None:
        await super().save_proof_record(key, sign_val)
        await self._put("proof", _proof_key_text(key), {"sign_val": sign_val})

    async def get_proof_record(self, key: ProofCacheKey) -> str | None:
        payload = await self._get("proof", _proof_key_text(key))
        return None if payload is None else str(payload.get("sign_val") or "")

    async def save_link_record(self, record: LinkCacheRecord) -> LinkCacheRecord:
        stored = await super().save_link_record(record)
        await self._put("link", stored.source_identity, stored)
        return stored

    async def get_link_record(self, source_identity: str) -> LinkCacheRecord | None:
        payload = await self._get("link", source_identity)
        return _decode_link(payload) if payload is not None else None

    async def upsert_temp_resource(self, record: TemporaryResourceRecord) -> TemporaryResourceRecord:
        async with self._lock_for(f"temp:{record.resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            current = await self._load_temp_state_for_update(conn, record.resource_id)
            self._guard_temp_upsert(current, record, datetime.now(UTC))
            stored = self._upsert_temp_resource(record)
            await self._put_temp_resource(conn, stored)
            await conn.commit()
            return stored

    async def get_temp_resource(self, resource_id: str) -> TemporaryResourceRecord | None:
        payload = await self._get("temp_resource", resource_id)
        return _decode_temp(payload) if payload is not None else None

    async def list_temp_resources(self, *, provider: str) -> tuple[TemporaryResourceRecord, ...]:
        records = (_decode_temp(payload) for _key, payload in await self._list_kind("temp_resource"))
        return tuple(record for record in records if record.provider == provider)

    async def acquire_temp_resource(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            owner = self._acquire_temp_resource(resource_id, owner_id, lease_expires_at, expected_lifecycle_version)
            await self._put_temp_owner(conn, owner)
            await conn.commit()
            return owner

    async def upsert_temp_resource_and_acquire(
        self,
        record: TemporaryResourceRecord,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> tuple[TemporaryResourceRecord, TempResourceOwnerRecord]:
        async with self._lock_for(f"temp:{record.resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            current = await self._load_temp_state_for_update(conn, record.resource_id)
            if current is None or not _lifecycle_matches(current.lifecycle_version, expected_lifecycle_version):
                raise _resource_not_owned()
            self._guard_temp_upsert(current, record, datetime.now(UTC))
            stored = self._upsert_temp_resource(record)
            owner = self._acquire_temp_resource(record.resource_id, owner_id, lease_expires_at, stored.lifecycle_version)
            await self._put_temp_resource(conn, stored)
            await self._put_temp_owner(conn, owner)
            await conn.commit()
            return stored, owner

    async def reserve_temp_resource_creation(
        self,
        record: TemporaryResourceRecord,
        now: datetime,
        claim_expires_at: datetime,
        claim_token: str,
    ) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{record.resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            current = await self._load_temp_state_for_update(conn, record.resource_id)
            if current is not None:
                active_creation = (
                    current.cleanup_status == "creating" and current.creation_claim_expires_at is not None and current.creation_claim_expires_at > now
                )
                if active_creation or current.cleanup_status not in {"creating", "done"}:
                    await conn.commit()
                    return None
            version = (current.lifecycle_version if current is not None else 0) + 1
            reserved = replace(
                record,
                cleanup_status="creating",
                cleanup_claim_expires_at=None,
                cleanup_claim_token=None,
                creation_claim_expires_at=claim_expires_at,
                creation_claim_token=claim_token,
                lifecycle_version=version,
                updated_at=now,
            )
            self._temp_resources[record.resource_id] = deepcopy(reserved)
            await self._put_temp_resource(conn, reserved)
            await conn.commit()
            return reserved

    async def commit_temp_resource_creation(
        self,
        record: TemporaryResourceRecord,
        owner_id: str,
        lease_expires_at: datetime,
        claim_token: str,
    ) -> tuple[TemporaryResourceRecord, TempResourceOwnerRecord] | None:
        async with self._lock_for(f"temp:{record.resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            current = await self._load_temp_state_for_update(conn, record.resource_id)
            if current is None or current.cleanup_status != "creating" or current.creation_claim_token != claim_token:
                await conn.commit()
                return None
            committed = replace(
                record,
                cleanup_status="pending",
                creation_claim_expires_at=None,
                creation_claim_token=None,
                lifecycle_version=current.lifecycle_version,
                created_at=current.created_at,
                updated_at=datetime.now(UTC),
            )
            self._temp_resources[record.resource_id] = deepcopy(committed)
            owner = self._acquire_temp_resource(record.resource_id, owner_id, lease_expires_at, committed.lifecycle_version)
            await self._put_temp_resource(conn, committed)
            await self._put_temp_owner(conn, owner)
            await conn.commit()
            return committed, owner

    async def checkpoint_temp_resource(
        self,
        resource_id: str,
        owner_id: str,
        expected_lifecycle_version: int,
        *,
        expected_provider_state: dict[str, object],
        provider_state: dict[str, object],
        file_id: str | None,
        initialization_pending: bool,
    ) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            changed = self._checkpoint_temp_resource(
                resource_id,
                owner_id,
                expected_lifecycle_version,
                expected_provider_state=expected_provider_state,
                provider_state=provider_state,
                file_id=file_id,
                initialization_pending=initialization_pending,
            )
            if changed is not None:
                await self._put_temp_resource(conn, changed)
            await conn.commit()
            return changed

    async def checkpoint_temp_resource_cleanup(
        self,
        resource_id: str,
        claim_token: str,
        expected_lifecycle_version: int,
        *,
        expected_provider_state: dict[str, object],
        provider_state: dict[str, object],
        file_id: str,
    ) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            changed = self._checkpoint_temp_resource_cleanup(
                resource_id,
                claim_token,
                expected_lifecycle_version,
                expected_provider_state=expected_provider_state,
                provider_state=provider_state,
                file_id=file_id,
            )
            if changed is not None:
                await self._put_temp_resource(conn, changed)
            await conn.commit()
            return changed

    async def abandon_temp_resource_creation(self, resource_id: str, claim_token: str) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            current = await self._load_temp_state_for_update(conn, resource_id)
            if current is None or current.cleanup_status != "creating" or current.creation_claim_token != claim_token:
                await conn.commit()
                return None
            abandoned = replace(
                current,
                cleanup_status="done",
                creation_claim_expires_at=None,
                creation_claim_token=None,
                initialization_pending=False,
                updated_at=datetime.now(UTC),
            )
            self._temp_resources[resource_id] = abandoned
            await self._put_temp_resource(conn, abandoned)
            await conn.commit()
            return deepcopy(abandoned)

    async def mark_temp_resource_initialized(
        self,
        resource_id: str,
        expected_lifecycle_version: int,
    ) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            record = self._require_temp(resource_id)
            if not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version):
                await conn.commit()
                return None
            updated = replace(record, initialization_pending=False, updated_at=datetime.now(UTC))
            self._temp_resources[resource_id] = updated
            await self._put_temp_resource(conn, updated)
            await conn.commit()
            return deepcopy(updated)

    async def claim_temp_resource_cleanup(
        self,
        resource_id: str,
        now: datetime,
        claim_expires_at: datetime,
        *,
        require_initialization_pending: bool = False,
    ) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            claimed = self._claim_temp_resource_cleanup(
                resource_id,
                now,
                claim_expires_at,
                require_initialization_pending=require_initialization_pending,
            )
            if claimed is not None:
                await self._put_temp_resource(conn, claimed)
            await conn.commit()
            return claimed

    async def release_and_claim_temp_resource_cleanup(
        self,
        resource_id: str,
        owner_id: str,
        now: datetime,
        claim_expires_at: datetime,
        expected_lifecycle_version: int,
        *,
        require_initialization_pending: bool = False,
    ) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            record = self._require_temp(resource_id)
            existing_owner = self._temp_owners.get((resource_id, owner_id))
            if not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version) or (
                existing_owner is not None and not _lifecycle_matches(existing_owner.lifecycle_version, expected_lifecycle_version)
            ):
                await conn.commit()
                return None
            owner = self._release_temp_resource_owner(resource_id, owner_id, expected_lifecycle_version)
            claimed = self._claim_temp_resource_cleanup(
                resource_id,
                now,
                claim_expires_at,
                require_initialization_pending=require_initialization_pending,
            )
            if owner is not None:
                await self._put_temp_owner(conn, owner)
            if claimed is not None:
                await self._put_temp_resource(conn, claimed)
            await conn.commit()
            return claimed

    async def renew_temp_resource_owner(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            record = self._require_available_temp(resource_id)
            current = self._temp_owners.get((resource_id, owner_id))
            if (
                not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version)
                or current is None
                or not _lifecycle_matches(current.lifecycle_version, expected_lifecycle_version)
            ):
                await conn.commit()
                return None
            owner = replace(current, lease_expires_at=lease_expires_at, active=True, updated_at=datetime.now(UTC))
            self._temp_owners[(resource_id, owner_id)] = owner
            await self._put_temp_owner(conn, owner)
            await conn.commit()
            return owner

    async def release_temp_resource_owner(
        self,
        resource_id: str,
        owner_id: str,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            owner = self._release_temp_resource_owner(resource_id, owner_id, expected_lifecycle_version)
            if owner is not None:
                await self._put_temp_owner(conn, owner)
            await conn.commit()
            return owner

    async def has_active_temp_resource_owner(self, resource_id: str, owner_id: str, now: datetime) -> bool:
        resource = await self.get_temp_resource(resource_id)
        if resource is not None:
            self._temp_resources[resource_id] = resource
        await self._load_temp_owners(resource_id)
        return await super().has_active_temp_resource_owner(resource_id, owner_id, now)

    async def has_active_temp_resource_owners(self, resource_id: str, now: datetime) -> bool:
        resource = await self.get_temp_resource(resource_id)
        if resource is not None:
            self._temp_resources[resource_id] = resource
        await self._load_temp_owners(resource_id)
        return await super().has_active_temp_resource_owners(resource_id, now)

    async def list_due_temp_resources(self, now: datetime, *, limit: int) -> tuple[TemporaryResourceRecord, ...]:
        await self._load_all_tasks()
        resources = [_decode_temp(payload) for _key, payload in await self._list_kind("temp_resource")]
        self._temp_resources = {item.resource_id: item for item in resources}
        await self._load_temp_owners()
        return await super().list_due_temp_resources(now, limit=limit)

    async def mark_temp_cleanup_done(self, resource_id: str, claim_token: str) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            record = self._require_temp(resource_id)
            if record.cleanup_status != "cleaning" or record.cleanup_claim_token != claim_token:
                await conn.commit()
                return None
            updated = replace(
                record,
                cleanup_status="done",
                cleanup_claim_expires_at=None,
                cleanup_claim_token=None,
                initialization_pending=False,
                updated_at=datetime.now(UTC),
            )
            self._temp_resources[resource_id] = updated
            await self._put_temp_resource(conn, updated)
            await conn.commit()
            return deepcopy(updated)

    async def mark_temp_cleanup_failed(self, resource_id: str, claim_token: str, error_message: str) -> TemporaryResourceRecord | None:
        async with self._lock_for(f"temp:{resource_id}"), self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            await self._load_temp_state_for_update(conn, resource_id)
            record = self._require_temp(resource_id)
            if record.cleanup_status != "cleaning" or record.cleanup_claim_token != claim_token:
                await conn.commit()
                return None
            updated = replace(
                record,
                cleanup_status="failed",
                cleanup_attempt_count=record.cleanup_attempt_count + 1,
                last_error=redact_sensitive_text(error_message),
                cleanup_claim_expires_at=None,
                cleanup_claim_token=None,
                initialization_pending=False,
                updated_at=datetime.now(UTC),
            )
            self._temp_resources[resource_id] = updated
            await self._put_temp_resource(conn, updated)
            await conn.commit()
            return deepcopy(updated)

    async def _load_temp_state_for_update(self, conn: Any, resource_id: str) -> TemporaryResourceRecord | None:
        cursor = await conn.execute(
            "SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?",
            ("temp_resource", resource_id),
        )
        row = await cursor.fetchone()
        resource = _decode_temp(json.loads(row["payload"])) if row is not None else None
        if resource is None:
            self._temp_resources.pop(resource_id, None)
        else:
            self._temp_resources[resource_id] = resource
        self._temp_owners = {key: owner for key, owner in self._temp_owners.items() if key[0] != resource_id}
        cursor = await conn.execute("SELECT payload FROM netdisk_rapid_kv WHERE kind = ?", ("temp_owner",))
        for owner_row in await cursor.fetchall():
            owner = _decode_owner(json.loads(owner_row["payload"]))
            if owner.resource_id == resource_id:
                self._temp_owners[(owner.resource_id, owner.owner_id)] = owner
        return resource

    async def _put_temp_resource(self, conn: Any, record: TemporaryResourceRecord) -> None:
        await conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            ("temp_resource", record.resource_id, json.dumps(_encode(record), ensure_ascii=False, sort_keys=True)),
        )

    async def _put_temp_owner(self, conn: Any, owner: TempResourceOwnerRecord) -> None:
        await conn.execute(
            "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
            (
                "temp_owner",
                _owner_key_text(owner.resource_id, owner.owner_id),
                json.dumps(_encode(owner), ensure_ascii=False, sort_keys=True),
            ),
        )

    async def save_temporary_mark(self, record: TemporaryMark) -> TemporaryMark:
        await self._put("temporary_mark", _temporary_mark_key_text(record.kind, record.provider, record.file_id), record)
        return record

    async def get_temporary_mark(self, kind: str, provider: str, file_id: str) -> TemporaryMark | None:
        payload = await self._get("temporary_mark", _temporary_mark_key_text(kind, provider, file_id))
        return _decode_temporary_mark(payload) if payload is not None else None

    async def mark(self, kind: str, provider: str, file_id: str, expires_at: datetime) -> TemporaryMark:
        return await self.save_temporary_mark(TemporaryMark(kind, provider, file_id, expires_at))

    async def is_marked(self, kind: str, provider: str, file_id: str, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        record = await self.get_temporary_mark(kind, provider, file_id)
        if record is None:
            return False
        if record.expires_at <= now:
            await self._delete("temporary_mark", _temporary_mark_key_text(kind, provider, file_id))
            return False
        return True

    async def _load_temp_owners(self, resource_id: str | None = None) -> None:
        for _key, payload in await self._list_kind("temp_owner"):
            owner = _decode_owner(payload)
            if resource_id is None or owner.resource_id == resource_id:
                self._temp_owners[(owner.resource_id, owner.owner_id)] = owner

    async def _put(self, kind: str, key: str, value: Any) -> None:
        async with self._connection() as conn:
            await conn.execute(
                "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
                (kind, key, json.dumps(_encode(value), ensure_ascii=False, sort_keys=True)),
            )
            await conn.commit()

    async def _compare_and_update_kv(self, expected, updates) -> bool:
        async with self._connection() as conn:
            await conn.execute("BEGIN IMMEDIATE")
            for (kind, key), value in expected.items():
                cursor = await conn.execute("SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?", (kind, key))
                row = await cursor.fetchone()
                actual = json.loads(row["payload"]) if row is not None else None
                if actual != value:
                    await conn.rollback()
                    return False
            for (kind, key), value in updates.items():
                if value is None:
                    await conn.execute("DELETE FROM netdisk_rapid_kv WHERE kind = ? AND key = ?", (kind, key))
                else:
                    await conn.execute(
                        "INSERT OR REPLACE INTO netdisk_rapid_kv(kind, key, payload) VALUES (?, ?, ?)",
                        (kind, key, json.dumps(_encode(value), ensure_ascii=False, sort_keys=True)),
                    )
            await conn.commit()
            return True

    async def _get(self, kind: str, key: str) -> dict[str, Any] | None:
        async with self._connection() as conn:
            cursor = await conn.execute("SELECT payload FROM netdisk_rapid_kv WHERE kind = ? AND key = ?", (kind, key))
            row = await cursor.fetchone()
            if row is None:
                return None
            return json.loads(row["payload"])

    async def _delete(self, kind: str, key: str) -> None:
        async with self._connection() as conn:
            await conn.execute("DELETE FROM netdisk_rapid_kv WHERE kind = ? AND key = ?", (kind, key))
            await conn.commit()

    async def _list_kind(self, kind: str) -> tuple[tuple[str, dict[str, Any]], ...]:
        async with self._connection() as conn:
            cursor = await conn.execute("SELECT key, payload FROM netdisk_rapid_kv WHERE kind = ? ORDER BY key", (kind,))
            rows = await cursor.fetchall()
            return tuple((str(row["key"]), json.loads(row["payload"])) for row in rows)

    @asynccontextmanager
    async def _connection(self) -> AsyncIterator[Any]:
        if aiosqlite is None:  # pragma: no cover
            raise RuntimeError("aiosqlite is required for PersistentNetdiskRapidStore")
        await self._ensure_connection_initialized()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await self._open_connection()
        try:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA busy_timeout=5000")
            yield conn
        finally:
            await self._close_connection(conn)

    async def _open_connection(self):
        opening = asyncio.ensure_future(aiosqlite.connect(self._db_path))
        try:
            return await asyncio.shield(opening)
        except asyncio.CancelledError:
            # Opening owns a thread before its await completes. Repeated caller
            # cancellation must not detach that thread from connection cleanup.
            while not opening.done():
                try:
                    await asyncio.shield(opening)
                except asyncio.CancelledError:
                    continue
            conn = opening.result()
            await self._close_connection(conn)
            raise

    @staticmethod
    async def _close_connection(conn):
        closing = asyncio.create_task(close_aiosqlite_connection(conn))
        cancelled = False
        while not closing.done():
            try:
                await asyncio.shield(closing)
            except asyncio.CancelledError:
                cancelled = True
        closing.result()
        if cancelled:
            raise asyncio.CancelledError

    async def _ensure_connection_initialized(self) -> None:
        if self._connection_initialized:
            return
        async with self._connection_init_lock:
            if self._connection_initialized:
                return
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = await self._open_connection()
            try:
                conn.row_factory = aiosqlite.Row
                # 先设置 busy_timeout，确保并发首次连接在切换 WAL/建表期间等待而非立即抛 database is locked。
                await conn.execute("PRAGMA busy_timeout=5000")
                # WAL 允许读写并发、减少写锁争用；只在初始化阶段切换，避免后续并发连接重复抢独占锁。
                await conn.execute("PRAGMA journal_mode=WAL")
                await conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS netdisk_rapid_kv (
                        kind TEXT NOT NULL,
                        key TEXT NOT NULL,
                        payload TEXT NOT NULL,
                        PRIMARY KEY(kind, key)
                    )
                    """
                )
                await conn.execute("CREATE INDEX IF NOT EXISTS idx_netdisk_rapid_kv_kind ON netdisk_rapid_kv(kind)")
                await initialize_query_indexes(conn)
                await conn.commit()
                self._connection_initialized = True
            finally:
                await self._close_connection(conn)


def _encode(value: Any) -> Any:
    if hasattr(value, "__dataclass_fields__"):
        return _encode(asdict(value))
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _encode(item) for key, item in value.items() if not (key == "source_temp_resource_version" and item is None)}
    if isinstance(value, list | tuple):
        return [_encode(item) for item in value]
    return value


def _known_fields(data: dict[str, Any], record_cls: type, *, kind: str) -> dict[str, Any]:
    """仅保留 dataclass 已定义的字段，丢弃 schema 漂移遗留的未知键。

    旧 runtime.db 里的记录可能带有当前版本已删除的字段。
    dataclass 用 `**data` 展开时未知键会抛 TypeError，导致 resume 阶段崩溃、整个 app
    启动失败。此处按当前 dataclass 字段过滤，并对丢弃的键名（仅键名，不含值，避免泄漏
    机密）打一条可操作的告警，让 schema 漂移优雅降级而不是硬崩。
    """
    allowed = {f.name for f in dataclasses.fields(record_cls)}
    unknown = [key for key in data if key not in allowed]
    if unknown:
        biz.warn(
            "⚠️ 秒传持久化记录含未知字段，已忽略以兼容旧数据。建议：确认存储版本与代码版本匹配。",
            kind=kind,
            unknown_fields=",".join(sorted(unknown)),
        )
    return {key: value for key, value in data.items() if key in allowed}


def _dt(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise NetdiskRapidError("PERSISTENT_STATE_INVALID", "persistent datetime field is invalid") from exc
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


def _decode_task(payload: dict[str, Any]) -> TransferTaskRecord:
    data = dict(payload)
    if not data.get("openlist_transfer_task_id") and data.get("openlist_move_task_id"):
        data["openlist_transfer_operation"] = OpenListTransferOperation.MOVE.value
        data["openlist_transfer_task_id"] = data["openlist_move_task_id"]
        data["openlist_transfer_source_path"] = data.get("openlist_move_source_path")
        data["openlist_transfer_target_path"] = data.get("openlist_move_target_path")
        data["openlist_transfer_retry_requested"] = bool(data.get("openlist_move_retry_requested"))
    if data.get("owned_temp_resource_id"):
        if not data.get("source_temp_resource_id"):
            data["source_temp_resource_id"] = data["owned_temp_resource_id"]
        if not data.get("source_disposition"):
            data["source_disposition"] = SourceDisposition.OWNED_TEMPORARY.value
    for key in (
        "transfer_mode",
        "material_mode",
        "source_stage",
        "status",
        "source_disposition",
        "openlist_transfer_operation",
        "route_mode",
    ):
        if key in data:
            enum_cls = {
                "transfer_mode": TransferMode,
                "material_mode": __import__("services.netdisk_rapid.models", fromlist=["MaterialMode"]).MaterialMode,
                "source_stage": SourceStage,
                "status": TaskStatus,
                "source_disposition": SourceDisposition,
                "openlist_transfer_operation": OpenListTransferOperation,
                "route_mode": RouteMode,
            }[key]
            if data[key] is not None:
                data[key] = enum_cls(data[key])
    data["created_at"] = _dt(data["created_at"])
    data["updated_at"] = _dt(data["updated_at"])
    if "progress_bytes" in data:
        data["progress_bytes"] = _non_negative_int(data["progress_bytes"])
    if "total_bytes" in data:
        data["total_bytes"] = _non_negative_int(data["total_bytes"])
    if "source_temp_resource_version" in data and data["source_temp_resource_version"] is not None:
        data["source_temp_resource_version"] = _strict_lifecycle_version(data["source_temp_resource_version"])
    return TransferTaskRecord(**_known_fields(data, TransferTaskRecord, kind="task"))


def _decode_attempt(payload: dict[str, Any]) -> TransferAttemptRecord:
    data = dict(payload)
    data["transfer_mode"] = TransferMode(data["transfer_mode"])
    data["material_mode"] = __import__("services.netdisk_rapid.models", fromlist=["MaterialMode"]).MaterialMode(data["material_mode"])
    data["source_stage"] = SourceStage(data["source_stage"])
    data["created_at"] = _dt(data["created_at"])
    return TransferAttemptRecord(**_known_fields(data, TransferAttemptRecord, kind="attempt"))


def _decode_batch(payload: dict[str, Any]) -> BatchTaskRecord:
    data = dict(payload)
    data["status"] = BatchStatus(data["status"])
    data["expansion_status"] = BatchExpansionStatus(data["expansion_status"])
    data["created_at"] = _dt(data["created_at"])
    data["updated_at"] = _dt(data["updated_at"])
    if data.get("source_disposition") is not None:
        data["source_disposition"] = SourceDisposition(data["source_disposition"])
    if data.get("route_mode") is not None:
        data["route_mode"] = RouteMode(data["route_mode"])
    if data.get("total_count") is not None:
        data["total_count"] = _non_negative_int(data["total_count"])
    for field_name in (
        "discovered_count",
        "runnable_count",
        "success_count",
        "failed_count",
        "skipped_count",
        "running_count",
        "cancelled_count",
        "total_bytes",
        "processed_bytes",
    ):
        if field_name in data:
            data[field_name] = _non_negative_int(data[field_name])
    if "source_temp_resource_version" in data and data["source_temp_resource_version"] is not None:
        data["source_temp_resource_version"] = _strict_lifecycle_version(data["source_temp_resource_version"])
    return BatchTaskRecord(**_known_fields(data, BatchTaskRecord, kind="batch"))


def _decode_batch_item(payload: dict[str, Any]) -> BatchItemRecord:
    data = dict(payload)
    data["status"] = TaskStatus(data["status"])
    data["created_at"] = _dt(data["created_at"])
    data["updated_at"] = _dt(data["updated_at"])
    data["size"] = _non_negative_int(data.get("size", 0))
    return BatchItemRecord(**_known_fields(data, BatchItemRecord, kind="batch_item"))


def _decode_material(payload: dict[str, Any]) -> MaterialCacheRecord:
    key_payload = payload["key"]
    key = MaterialCacheKey(key_payload["source_identity"], _non_negative_int(key_payload["size"]), key_payload["marker"])
    return MaterialCacheRecord(key, payload["full_sha1"], payload["preid"], SourceStage(payload["source_stage"]), _dt(payload["created_at"]))


def _decode_link(payload: dict[str, Any]) -> LinkCacheRecord:
    expires_at = payload.get("expires_at")
    headers = payload.get("headers")
    record = LinkCacheRecord(
        payload["source_identity"],
        str(payload.get("url") or ""),
        dict(headers) if isinstance(headers, dict) else {},
        _dt(expires_at) if expires_at else None,
        _dt(payload["created_at"]),
        payload.get("url_hash"),
        payload.get("headers_hash"),
        payload.get("host"),
    )
    return __import__("services.netdisk_rapid.task_store", fromlist=["_sanitize_link_record"])._sanitize_link_record(record)


def _decode_temp(payload: dict[str, Any]) -> TemporaryResourceRecord:
    data = dict(payload)
    for key in ("expires_at", "created_at", "updated_at"):
        data[key] = _dt(data[key])
    if data.get("cleanup_claim_expires_at") is not None:
        data["cleanup_claim_expires_at"] = _dt(data["cleanup_claim_expires_at"])
    if data.get("creation_claim_expires_at") is not None:
        data["creation_claim_expires_at"] = _dt(data["creation_claim_expires_at"])
    if "cleanup_attempt_count" in data:
        data["cleanup_attempt_count"] = _non_negative_int(data["cleanup_attempt_count"])
    if "initialization_pending" in data:
        data["initialization_pending"] = _bool_value(data["initialization_pending"])
    if "lifecycle_version" in data:
        data["lifecycle_version"] = _strict_lifecycle_version(data["lifecycle_version"])
    return TemporaryResourceRecord(**_known_fields(data, TemporaryResourceRecord, kind="temp_resource"))


def _decode_owner(payload: dict[str, Any]) -> TempResourceOwnerRecord:
    data = dict(payload)
    for key in ("lease_expires_at", "created_at", "updated_at"):
        data[key] = _dt(data[key])
    if "active" in data:
        data["active"] = _bool_value(data["active"])
    if "lifecycle_version" in data:
        data["lifecycle_version"] = _strict_lifecycle_version(data["lifecycle_version"])
    return TempResourceOwnerRecord(**_known_fields(data, TempResourceOwnerRecord, kind="temp_owner"))


def _bool_value(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _non_negative_int(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return 0
    return max(0, value)


def _strict_lifecycle_version(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise NetdiskRapidError("PERSISTENT_STATE_INVALID", "persistent lifecycle version is invalid")
    return value


def _task_without_plain_secret(record: TransferTaskRecord) -> dict[str, Any]:
    sanitized = record
    if record.source_password is not None:
        sanitized = replace(
            record,
            source_password=None,
            source_password_required=record.source_password_required or bool(str(record.source_password).strip()),
        )
    return asdict(sanitized)


def _material_key_text(key: MaterialCacheKey) -> str:
    return json.dumps([key.source_identity, key.size, key.marker], ensure_ascii=False)


def _proof_key_text(key: ProofCacheKey) -> str:
    return json.dumps([key.full_sha1.upper(), key.size, key.sign_check], ensure_ascii=False)


def _batch_item_key_text(batch_id: str, source_identity: str, target_type: str, target_cid: str) -> str:
    return json.dumps([batch_id, source_identity, target_type, target_cid], ensure_ascii=False)


def _owner_key_text(resource_id: str, owner_id: str) -> str:
    return json.dumps([resource_id, owner_id], ensure_ascii=False)


def _temporary_mark_key_text(kind: str, provider: str, file_id: str) -> str:
    return json.dumps([kind, provider, file_id], ensure_ascii=False)


def _decode_temporary_mark(payload: dict[str, Any]) -> TemporaryMark:
    return TemporaryMark(
        str(payload["kind"]),
        str(payload["provider"]),
        str(payload["file_id"]),
        _dt(payload["expires_at"]),
    )
