from __future__ import annotations

import asyncio
import hashlib
import json
import string
import uuid
from collections.abc import Callable, Collection, Iterable
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from urllib.parse import urlparse

from services.netdisk_rapid.batch_state import RUNNING_TASK_STATUSES as _RUNNING_TASK_STATUSES
from services.netdisk_rapid.batch_state import batch_item_key, prepare_batch_item, summarize_batch, sync_batch_item
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    UNSET_PATCH_VALUE,
    BatchItemRecord,
    BatchTaskPatch,
    BatchTaskRecord,
    LinkCacheRecord,
    MaterialCacheKey,
    MaterialCacheRecord,
    ProofCacheKey,
    SourceDisposition,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TempResourceOwnerRecord,
    TransferAttemptRecord,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.sanitization import redact_sensitive_text

# 任务列表排序：asc = created_at 升序（历史默认），desc = 最新在前；两者都按 (created_at, task_id) 排。
TASK_LIST_ORDERS = frozenset({"asc", "desc"})
# 任务列表 status 筛选：单值或多值（任一匹配即命中），None 表示不筛选。
TaskStatusFilter = str | Collection[str] | None


class InMemoryNetdiskRapidStore:
    def __init__(self) -> None:
        self._tasks: dict[str, TransferTaskRecord] = {}
        self._materials: dict[tuple[str, int, str], dict[str, object]] = {}
        self._probe_failures: dict[tuple[str, str], str] = {}
        self._proofs: dict[tuple[str, int, str], str] = {}
        self._links: dict[str, dict[str, object]] = {}

    def save_task(self, record: TransferTaskRecord) -> None:
        self._tasks[record.task_id] = record

    def get_task(self, task_id: str) -> TransferTaskRecord | None:
        return self._tasks.get(task_id)

    def list_tasks(self) -> tuple[TransferTaskRecord, ...]:
        return tuple(self._tasks.values())

    def save_material(
        self,
        source_identity: str,
        size: int,
        marker: str,
        *,
        full_sha1: str,
        preid: str,
        source_stage: SourceStage,
    ) -> None:
        self._materials[(source_identity, size, marker)] = {
            "full_sha1": full_sha1,
            "preid": preid,
            "source_stage": source_stage,
        }

    def get_material(self, source_identity: str, size: int, marker: str) -> dict[str, object] | None:
        return self._materials.get((source_identity, size, marker))

    def save_probe_failure(self, provider: str, share_id: str, error_code: str) -> None:
        self._probe_failures[(provider, share_id)] = error_code

    def get_probe_failure(self, provider: str, share_id: str) -> str | None:
        return self._probe_failures.get((provider, share_id))

    def save_proof(self, full_sha1: str, size: int, sign_check: str, sign_val: str) -> None:
        self._proofs[(full_sha1.upper(), size, sign_check)] = sign_val

    def get_proof(self, full_sha1: str, size: int, sign_check: str) -> str | None:
        return self._proofs.get((full_sha1.upper(), size, sign_check))

    def save_link(self, source_identity: str, url: str, headers: dict[str, str]) -> None:
        record = _sanitize_link_record(LinkCacheRecord(source_identity, url, dict(headers)))
        self._links[source_identity] = {
            "url": record.url,
            "headers": dict(record.headers),
            "url_hash": record.url_hash,
            "headers_hash": record.headers_hash,
            "host": record.host,
        }

    def get_link(self, source_identity: str) -> dict[str, object] | None:
        return self._links.get(source_identity)


class AsyncInMemoryNetdiskRapidStore:
    def __init__(self) -> None:
        self._tasks: dict[str, TransferTaskRecord] = {}
        self._attempts: dict[str, list[TransferAttemptRecord]] = {}
        self._batches: dict[str, BatchTaskRecord] = {}
        self._batch_items: dict[tuple[str, str, str, str], BatchItemRecord] = {}
        self._materials: dict[MaterialCacheKey, MaterialCacheRecord] = {}
        self._proofs: dict[ProofCacheKey, str] = {}
        self._links: dict[str, LinkCacheRecord] = {}
        self._temp_resources: dict[str, TemporaryResourceRecord] = {}
        self._temp_owners: dict[tuple[str, str], TempResourceOwnerRecord] = {}
        self._temp_resource_locks: dict[str, asyncio.Lock] = {}
        self._legacy_last_created_at: datetime | None = None
        # 原生探测失败的诊断缓存（进程内，非持久化）：仅用于观测/测试，不参与流程决策。
        self._probe_failures: dict[tuple[str, str], str] = {}
        # 任务状态变更回调（实时推送注入点）。由工厂层注入，签名 (record, event_type)。
        # event_type ∈ {"task.created", "task.updated"}。默认 None：不推送（纯内存/测试场景）。
        self.on_task_change: Callable[[TransferTaskRecord, str], None] | None = None

    async def record_legacy_creation(self, created_at: datetime) -> None:
        timestamp = created_at if created_at.tzinfo is not None else created_at.replace(tzinfo=UTC)
        if self._legacy_last_created_at is None or timestamp > self._legacy_last_created_at:
            self._legacy_last_created_at = timestamp

    async def last_legacy_creation(self) -> datetime | None:
        return self._legacy_last_created_at

    def _notify_task_change(self, record: TransferTaskRecord, event_type: str) -> None:
        """触发任务变更回调。回调内部异常由回调自行吞掉，这里不做兜底以保持收口单一。"""
        cb = self.on_task_change
        if cb is not None:
            cb(record, event_type)

    async def create_task(self, record: TransferTaskRecord) -> TransferTaskRecord:
        self._tasks[record.task_id] = _sanitize_task(record)
        stored = self._tasks[record.task_id]
        self._notify_task_change(stored, "task.created")
        return stored

    async def get_task(self, task_id: str) -> TransferTaskRecord | None:
        return self._tasks.get(task_id)

    async def delete_task(self, task_id: str) -> None:
        self._require_task(task_id)
        self._tasks.pop(task_id, None)
        self._attempts.pop(task_id, None)

    async def update_task(self, task_id: str, patch: TransferTaskPatch) -> TransferTaskRecord:
        record = self._require_task(task_id)
        updated = _apply_task_patch(record, patch)
        self._tasks[task_id] = updated
        self._notify_task_change(updated, "task.updated")
        return updated

    async def compare_and_update_task(self, expected: TransferTaskRecord, patch: TransferTaskPatch, *, kv_expected=None, kv_updates=None) -> TransferTaskRecord:
        current = self._require_task(expected.task_id)
        memory = getattr(self, "_credential_memory", {})
        if not _task_version_matches(current, expected) or any(memory.get(key) != value for key, value in (kv_expected or {}).items()):
            raise NetdiskRapidError("TASK_RETRY_CONFLICT", "task changed during retry")
        updated = _apply_task_patch(current, patch)
        for key, value in (kv_updates or {}).items():
            if value is None:
                memory.pop(key, None)
            else:
                memory[key] = deepcopy(value)
        self._tasks[expected.task_id] = updated
        self._notify_task_change(updated, "task.updated")
        return updated

    async def release_retry_owner(self, expected: TransferTaskRecord, resource_id: str, lifecycle_version: int) -> None:
        async with self._temp_lock_for(resource_id):
            current = self._tasks.get(expected.task_id)
            if current is not None and _task_version_matches(current, expected):
                self._release_temp_resource_owner(resource_id, expected.task_id, lifecycle_version)

    async def list_tasks(
        self,
        *,
        limit: int,
        cursor: str | None,
        status: TaskStatusFilter,
        order: str = "asc",
        q: str | None = None,
    ) -> tuple[tuple[TransferTaskRecord, ...], str | None]:
        ordered = _page_order(self._tasks.values(), order)
        # cursor 在筛选前定位：翻页期间 cursor 任务状态变了、不再命中筛选时，下一页仍从它之后继续，不会回到第一页。
        if cursor is not None:
            cursor_index = next((idx for idx, record in enumerate(ordered) if record.task_id == cursor), -1)
            ordered = ordered[cursor_index + 1 :] if cursor_index >= 0 else ordered
        wanted = _status_filter(status)
        if wanted is not None:
            ordered = [record for record in ordered if record.status.value in wanted]
        needle = task_search_needle(q)
        if needle is not None:
            ordered = [record for record in ordered if needle in _search_key(record.source_path)]
        page = ordered[: _positive_int(limit)]
        next_cursor = page[-1].task_id if len(ordered) > len(page) else None
        return tuple(page), next_cursor

    async def count_tasks_by_status(self, *, q: str | None = None) -> dict[str, int]:
        needle = task_search_needle(q)
        records = self._tasks.values() if needle is None else [r for r in self._tasks.values() if needle in _search_key(r.source_path)]
        return _status_counts((record.status.value, 1) for record in records)

    async def find_batch_task(self, *, batch_id: str, source_identity: str, target_type: str, target_cid: str) -> TransferTaskRecord | None:
        matches = (
            record
            for record in self._tasks.values()
            if (record.batch_id, record.source_identity, record.target_type, record.target_cid) == (batch_id, source_identity, target_type, target_cid)
        )
        return min(matches, key=lambda record: (record.created_at, record.task_id), default=None)

    async def append_attempt(self, task_id: str, attempt: TransferAttemptRecord) -> TransferAttemptRecord:
        self._require_task(task_id)
        sanitized = _sanitize_attempt(attempt)
        self._attempts.setdefault(task_id, []).append(sanitized)
        return sanitized

    async def list_attempts(self, task_id: str) -> tuple[TransferAttemptRecord, ...]:
        return tuple(self._attempts.get(task_id, ()))

    async def create_batch(self, record: BatchTaskRecord) -> BatchTaskRecord:
        sanitized = _sanitize_batch(record)
        self._batches[record.batch_id] = sanitized
        return sanitized

    async def get_batch(self, batch_id: str) -> BatchTaskRecord | None:
        return self._batches.get(batch_id)

    async def list_batches(
        self,
        *,
        limit: int,
        cursor: str | None,
        status: str | None,
    ) -> tuple[tuple[BatchTaskRecord, ...], str | None]:
        ordered = sorted(self._batches.values(), key=lambda record: (record.created_at, record.batch_id))
        if status is not None:
            ordered = [record for record in ordered if record.status.value == status]
        if cursor is not None:
            cursor_index = next((idx for idx, record in enumerate(ordered) if record.batch_id == cursor), -1)
            ordered = ordered[cursor_index + 1 :] if cursor_index >= 0 else ordered
        page = ordered[: _positive_int(limit)]
        next_cursor = page[-1].batch_id if len(ordered) > len(page) else None
        return tuple(page), next_cursor

    async def update_batch(self, batch_id: str, patch: BatchTaskPatch) -> BatchTaskRecord:
        record = self._require_batch(batch_id)
        updated = _apply_batch_patch(record, patch)
        self._batches[batch_id] = updated
        return updated

    async def compare_and_update_batch(self, expected: BatchTaskRecord, patch: BatchTaskPatch) -> BatchTaskRecord:
        current = self._batches.get(expected.batch_id)
        if current != expected:
            raise NetdiskRapidError("BATCH_UPDATE_CONFLICT", "batch changed during submission")
        updated = _apply_batch_patch(current, patch)
        self._batches[expected.batch_id] = updated
        return updated

    async def upsert_batch_item(self, record: BatchItemRecord) -> BatchItemRecord:
        key = batch_item_key(record)
        current = self._batch_items.get(key)
        task = self._tasks.get(record.task_id) if record.task_id else None
        stored = prepare_batch_item(record, current, task)
        self._batch_items[key] = _sanitize_batch_item(stored)
        if record.batch_id in self._batches:
            self._summarize_batch(record.batch_id)
        return self._batch_items[key]

    async def list_batch_items(self, batch_id: str) -> tuple[BatchItemRecord, ...]:
        return tuple(
            sorted(
                (item for key, item in self._batch_items.items() if key[0] == batch_id),
                key=lambda item: (item.created_at, item.source_identity),
            )
        )

    async def recompute_batch_counters(self, batch_id: str) -> BatchTaskRecord:
        return self._summarize_batch(batch_id, include_status=False)

    async def recompute_batch_status(self, batch_id: str) -> BatchTaskRecord:
        return self._summarize_batch(batch_id)

    async def sync_batch_child(self, record: TransferTaskRecord) -> BatchTaskRecord | None:
        latest = self._tasks.get(record.task_id)
        if latest is None or not latest.batch_id or latest.batch_id != record.batch_id:
            return None
        for key, item in tuple(self._batch_items.items()):
            if item.batch_id == latest.batch_id and item.task_id == latest.task_id:
                self._batch_items[key] = sync_batch_item(item, latest)
        if latest.batch_id in self._batches:
            return self._summarize_batch(latest.batch_id)
        return None

    def _summarize_batch(self, batch_id: str, *, include_status: bool = True) -> BatchTaskRecord:
        batch = self._require_batch(batch_id)
        items = tuple(item for key, item in self._batch_items.items() if key[0] == batch_id)
        updated = summarize_batch(batch, items, include_status=include_status)
        self._batches[batch_id] = updated
        return updated

    async def reset_retryable_batch_children(self, batch_id: str) -> tuple[BatchItemRecord, ...]:
        changed: list[BatchItemRecord] = []
        for key, item in list(self._batch_items.items()):
            if key[0] != batch_id or item.status not in {TaskStatus.FAILED, TaskStatus.CANCELLED}:
                continue
            updated = replace(item, status=TaskStatus.PENDING, error_code=None, error_message=None, updated_at=_now())
            self._batch_items[key] = updated
            changed.append(updated)
        self._summarize_batch(batch_id, include_status=False)
        return tuple(changed)

    def save_probe_failure(self, provider: str, share_id: str, error_code: str) -> None:
        self._probe_failures[(provider, share_id)] = error_code

    def get_probe_failure(self, provider: str, share_id: str) -> str | None:
        return self._probe_failures.get((provider, share_id))

    async def save_material_record(self, record: MaterialCacheRecord) -> MaterialCacheRecord:
        self._materials[record.key] = record
        return record

    async def get_material_record(self, key: MaterialCacheKey) -> MaterialCacheRecord | None:
        return self._materials.get(key)

    async def save_proof_record(self, key: ProofCacheKey, sign_val: str) -> None:
        self._proofs[_normalize_proof_key(key)] = sign_val

    async def get_proof_record(self, key: ProofCacheKey) -> str | None:
        return self._proofs.get(_normalize_proof_key(key))

    async def save_link_record(self, record: LinkCacheRecord) -> LinkCacheRecord:
        sanitized = _sanitize_link_record(record)
        self._links[record.source_identity] = sanitized
        return sanitized

    async def get_link_record(self, source_identity: str) -> LinkCacheRecord | None:
        return self._links.get(source_identity)

    async def upsert_temp_resource(self, record: TemporaryResourceRecord) -> TemporaryResourceRecord:
        async with self._temp_lock_for(record.resource_id):
            current = self._temp_resources.get(record.resource_id)
            self._guard_temp_upsert(current, record, _now())
            return self._upsert_temp_resource(record)

    async def get_temp_resource(self, resource_id: str) -> TemporaryResourceRecord | None:
        return deepcopy(self._temp_resources.get(resource_id))

    async def list_temp_resources(self, *, provider: str) -> tuple[TemporaryResourceRecord, ...]:
        return deepcopy(tuple(record for record in self._temp_resources.values() if record.provider == provider))

    async def acquire_temp_resource(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord:
        async with self._temp_lock_for(resource_id):
            return self._acquire_temp_resource(resource_id, owner_id, lease_expires_at, expected_lifecycle_version)

    async def upsert_temp_resource_and_acquire(
        self,
        record: TemporaryResourceRecord,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> tuple[TemporaryResourceRecord, TempResourceOwnerRecord]:
        async with self._temp_lock_for(record.resource_id):
            current = self._temp_resources.get(record.resource_id)
            if current is None or not _lifecycle_matches(current.lifecycle_version, expected_lifecycle_version):
                raise _resource_not_owned()
            self._guard_temp_upsert(current, record, _now())
            stored = self._upsert_temp_resource(record)
            owner = self._acquire_temp_resource(record.resource_id, owner_id, lease_expires_at, stored.lifecycle_version)
            return stored, owner

    async def reserve_temp_resource_creation(
        self,
        record: TemporaryResourceRecord,
        now: datetime,
        claim_expires_at: datetime,
        claim_token: str,
    ) -> TemporaryResourceRecord | None:
        async with self._temp_lock_for(record.resource_id):
            current = self._temp_resources.get(record.resource_id)
            if current is not None:
                active_creation = current.cleanup_status == "creating" and _creation_claim_is_active(current, now)
                if active_creation or current.cleanup_status not in {"creating", "done"}:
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
            self._temp_resources[record.resource_id] = _sanitize_temp(reserved)
            return deepcopy(self._temp_resources[record.resource_id])

    async def commit_temp_resource_creation(
        self,
        record: TemporaryResourceRecord,
        owner_id: str,
        lease_expires_at: datetime,
        claim_token: str,
    ) -> tuple[TemporaryResourceRecord, TempResourceOwnerRecord] | None:
        async with self._temp_lock_for(record.resource_id):
            current = self._temp_resources.get(record.resource_id)
            if current is None or current.cleanup_status != "creating" or current.creation_claim_token != claim_token:
                return None
            committed = replace(
                record,
                cleanup_status="pending",
                creation_claim_expires_at=None,
                creation_claim_token=None,
                lifecycle_version=current.lifecycle_version,
                created_at=current.created_at,
                updated_at=_now(),
            )
            self._temp_resources[record.resource_id] = _sanitize_temp(committed)
            owner = self._acquire_temp_resource(record.resource_id, owner_id, lease_expires_at, committed.lifecycle_version)
            return deepcopy(self._temp_resources[record.resource_id]), owner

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
        async with self._temp_lock_for(resource_id):
            return self._checkpoint_temp_resource(
                resource_id,
                owner_id,
                expected_lifecycle_version,
                expected_provider_state=expected_provider_state,
                provider_state=provider_state,
                file_id=file_id,
                initialization_pending=initialization_pending,
            )

    def _checkpoint_temp_resource(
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
        record = self._temp_resources.get(resource_id)
        owner = self._temp_owners.get((resource_id, owner_id))
        now = _now()
        if (
            record is None
            or record.cleanup_status != "pending"
            or not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version)
            or record.provider_state != expected_provider_state
            or owner is None
            or owner.lifecycle_version != record.lifecycle_version
            or not owner.active
            or owner.lease_expires_at <= now
        ):
            return None
        updated = replace(
            record,
            provider_state=deepcopy(provider_state),
            file_id=file_id,
            initialization_pending=initialization_pending,
            updated_at=now,
        )
        self._temp_resources[resource_id] = updated
        return deepcopy(updated)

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
        async with self._temp_lock_for(resource_id):
            return self._checkpoint_temp_resource_cleanup(
                resource_id,
                claim_token,
                expected_lifecycle_version,
                expected_provider_state=expected_provider_state,
                provider_state=provider_state,
                file_id=file_id,
            )

    def _checkpoint_temp_resource_cleanup(
        self,
        resource_id: str,
        claim_token: str,
        expected_lifecycle_version: int,
        *,
        expected_provider_state: dict[str, object],
        provider_state: dict[str, object],
        file_id: str,
    ) -> TemporaryResourceRecord | None:
        record = self._temp_resources.get(resource_id)
        if (
            record is None
            or record.cleanup_status != "cleaning"
            or record.cleanup_claim_token != claim_token
            or not claim_token
            or not _claim_is_active(record, _now())
            or not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version)
            or record.provider_state != expected_provider_state
        ):
            return None
        updated = replace(record, provider_state=deepcopy(provider_state), file_id=file_id, initialization_pending=False, updated_at=_now())
        self._temp_resources[resource_id] = updated
        return deepcopy(updated)

    async def abandon_temp_resource_creation(self, resource_id: str, claim_token: str) -> TemporaryResourceRecord | None:
        async with self._temp_lock_for(resource_id):
            current = self._temp_resources.get(resource_id)
            if current is None or current.cleanup_status != "creating" or current.creation_claim_token != claim_token:
                return None
            abandoned = replace(
                current,
                cleanup_status="done",
                creation_claim_expires_at=None,
                creation_claim_token=None,
                initialization_pending=False,
                updated_at=_now(),
            )
            self._temp_resources[resource_id] = abandoned
            return deepcopy(abandoned)

    async def mark_temp_resource_initialized(
        self,
        resource_id: str,
        expected_lifecycle_version: int,
    ) -> TemporaryResourceRecord | None:
        async with self._temp_lock_for(resource_id):
            record = self._require_temp(resource_id)
            if not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version):
                return None
            updated = replace(record, initialization_pending=False, updated_at=_now())
            self._temp_resources[resource_id] = updated
            return deepcopy(updated)

    async def claim_temp_resource_cleanup(
        self,
        resource_id: str,
        now: datetime,
        claim_expires_at: datetime,
        *,
        require_initialization_pending: bool = False,
    ) -> TemporaryResourceRecord | None:
        async with self._temp_lock_for(resource_id):
            return self._claim_temp_resource_cleanup(
                resource_id,
                now,
                claim_expires_at,
                require_initialization_pending=require_initialization_pending,
            )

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
        async with self._temp_lock_for(resource_id):
            record = self._require_temp(resource_id)
            owner = self._temp_owners.get((resource_id, owner_id))
            if not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version) or (
                owner is not None and not _lifecycle_matches(owner.lifecycle_version, expected_lifecycle_version)
            ):
                return None
            self._release_temp_resource_owner(resource_id, owner_id, expected_lifecycle_version)
            return self._claim_temp_resource_cleanup(
                resource_id,
                now,
                claim_expires_at,
                require_initialization_pending=require_initialization_pending,
            )

    async def renew_temp_resource_owner(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord | None:
        async with self._temp_lock_for(resource_id):
            record = self._require_available_temp(resource_id)
            owner = self._temp_owners.get((resource_id, owner_id))
            if (
                not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version)
                or owner is None
                or not _lifecycle_matches(owner.lifecycle_version, expected_lifecycle_version)
            ):
                return None
            updated = replace(owner, lease_expires_at=lease_expires_at, active=True, updated_at=_now())
            self._temp_owners[(resource_id, owner_id)] = updated
            return updated

    async def release_temp_resource_owner(
        self,
        resource_id: str,
        owner_id: str,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord | None:
        async with self._temp_lock_for(resource_id):
            return self._release_temp_resource_owner(resource_id, owner_id, expected_lifecycle_version)

    async def has_active_temp_resource_owner(self, resource_id: str, owner_id: str, now: datetime) -> bool:
        owner = self._temp_owners.get((resource_id, owner_id))
        resource = self._temp_resources.get(resource_id)
        return (
            resource is not None
            and owner is not None
            and owner.lifecycle_version == resource.lifecycle_version
            and owner.active
            and owner.lease_expires_at > now
        )

    async def has_active_temp_resource_owners(self, resource_id: str, now: datetime) -> bool:
        return self._has_active_owner(resource_id, now)

    async def list_due_temp_resources(self, now: datetime, *, limit: int) -> tuple[TemporaryResourceRecord, ...]:
        due: list[TemporaryResourceRecord] = []
        for record in self._temp_resources.values():
            claim_recoverable = record.cleanup_status == "cleaning" and not _claim_is_active(record, now)
            if not claim_recoverable and (record.cleanup_status not in {"pending", "failed"} or record.expires_at > now):
                continue
            if self._has_active_owner(record.resource_id, now) or self._has_active_task_for_resource(record):
                continue
            due.append(record)
        due.sort(key=lambda item: (item.expires_at, item.resource_id))
        return deepcopy(tuple(due[: _positive_int(limit)]))

    async def mark_temp_cleanup_done(self, resource_id: str, claim_token: str) -> TemporaryResourceRecord | None:
        async with self._temp_lock_for(resource_id):
            record = self._require_temp(resource_id)
            if record.cleanup_status != "cleaning" or record.cleanup_claim_token != claim_token:
                return None
            updated = replace(
                record,
                cleanup_status="done",
                cleanup_claim_expires_at=None,
                cleanup_claim_token=None,
                initialization_pending=False,
                updated_at=_now(),
            )
            self._temp_resources[resource_id] = updated
            return deepcopy(updated)

    async def mark_temp_cleanup_failed(self, resource_id: str, claim_token: str, error_message: str) -> TemporaryResourceRecord | None:
        async with self._temp_lock_for(resource_id):
            record = self._require_temp(resource_id)
            if record.cleanup_status != "cleaning" or record.cleanup_claim_token != claim_token:
                return None
            updated = replace(
                record,
                cleanup_status="failed",
                cleanup_attempt_count=record.cleanup_attempt_count + 1,
                last_error=redact_sensitive_text(error_message),
                cleanup_claim_expires_at=None,
                cleanup_claim_token=None,
                initialization_pending=False,
                updated_at=_now(),
            )
            self._temp_resources[resource_id] = updated
            return deepcopy(updated)

    def _temp_lock_for(self, resource_id: str) -> asyncio.Lock:
        lock = self._temp_resource_locks.get(resource_id)
        if lock is None:
            lock = asyncio.Lock()
            self._temp_resource_locks[resource_id] = lock
        return lock

    def _upsert_temp_resource(self, record: TemporaryResourceRecord) -> TemporaryResourceRecord:
        current = self._temp_resources.get(record.resource_id)
        if current is None:
            version = max(1, record.lifecycle_version)
        elif current.cleanup_status == "pending":
            version = max(1, current.lifecycle_version)
        else:
            version = max(current.lifecycle_version + 1, record.lifecycle_version)
        stored = replace(record, lifecycle_version=version)
        if current is not None:
            stored = replace(stored, created_at=current.created_at)
        self._temp_resources[record.resource_id] = _sanitize_temp(stored)
        return deepcopy(self._temp_resources[record.resource_id])

    def _require_available_temp(self, resource_id: str) -> TemporaryResourceRecord:
        record = self._require_temp(resource_id)
        if record.cleanup_status != "pending":
            raise _resource_not_owned()
        return record

    def _acquire_temp_resource(
        self,
        resource_id: str,
        owner_id: str,
        lease_expires_at: datetime,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord:
        record = self._require_available_temp(resource_id)
        if not _lifecycle_matches(record.lifecycle_version, expected_lifecycle_version):
            raise _resource_not_owned()
        owner = TempResourceOwnerRecord(
            resource_id=resource_id,
            owner_id=owner_id,
            lease_expires_at=lease_expires_at,
            lifecycle_version=expected_lifecycle_version,
        )
        self._temp_owners[(resource_id, owner_id)] = owner
        return owner

    def _release_temp_resource_owner(
        self,
        resource_id: str,
        owner_id: str,
        expected_lifecycle_version: int,
    ) -> TempResourceOwnerRecord | None:
        resource = self._temp_resources.get(resource_id)
        owner = self._temp_owners.get((resource_id, owner_id))
        if (
            resource is None
            or not _lifecycle_matches(resource.lifecycle_version, expected_lifecycle_version)
            or owner is None
            or not _lifecycle_matches(owner.lifecycle_version, expected_lifecycle_version)
        ):
            return None
        updated = replace(owner, active=False, updated_at=_now())
        self._temp_owners[(resource_id, owner_id)] = updated
        return updated

    def _claim_temp_resource_cleanup(
        self,
        resource_id: str,
        now: datetime,
        claim_expires_at: datetime,
        *,
        require_initialization_pending: bool,
    ) -> TemporaryResourceRecord | None:
        record = self._require_temp(resource_id)
        if record.cleanup_status in {"done", "skipped"}:
            return None
        if record.cleanup_status == "cleaning" and _claim_is_active(record, now):
            return None
        if require_initialization_pending and not record.initialization_pending:
            return None
        if self._has_active_owner(resource_id, now):
            return None
        updated = replace(record, cleanup_status="cleaning", cleanup_claim_expires_at=claim_expires_at, updated_at=now)
        updated = replace(updated, cleanup_claim_token=uuid.uuid4().hex)
        self._temp_resources[resource_id] = updated
        return deepcopy(updated)

    def _guard_temp_upsert(
        self,
        current: TemporaryResourceRecord | None,
        incoming: TemporaryResourceRecord,
        now: datetime,
    ) -> None:
        if current is None or current.cleanup_status in {"done", "skipped"}:
            return
        if current.cleanup_status == "cleaning" and not _claim_is_active(current, now):
            return
        if current.cleanup_status == "creating" and not _creation_claim_is_active(current, now):
            return
        same_resource = current.file_id == incoming.file_id and current.source_identity == incoming.source_identity
        if current.cleanup_status == "pending" and same_resource:
            return
        raise _resource_not_owned()

    def _require_task(self, task_id: str) -> TransferTaskRecord:
        record = self._tasks.get(task_id)
        if record is None:
            raise KeyError(task_id)
        return record

    def _require_batch(self, batch_id: str) -> BatchTaskRecord:
        record = self._batches.get(batch_id)
        if record is None:
            raise KeyError(batch_id)
        return record

    def _require_temp(self, resource_id: str) -> TemporaryResourceRecord:
        record = self._temp_resources.get(resource_id)
        if record is None:
            raise KeyError(resource_id)
        return record

    def _has_active_owner(self, resource_id: str, now: datetime) -> bool:
        resource = self._temp_resources.get(resource_id)
        if resource is None:
            return False
        return any(
            owner.lifecycle_version == resource.lifecycle_version and owner.active and owner.lease_expires_at > now
            for (owner_resource_id, _), owner in self._temp_owners.items()
            if owner_resource_id == resource_id
        )

    def _has_active_task_for_resource(self, resource: TemporaryResourceRecord) -> bool:
        state = resource.provider_state
        if resource.provider in {"baidu", "cloud189", "thunder"} and resource.resource_type == "provider_saved_share" and isinstance(state, dict):
            task = self._tasks.get(str(state.get("owner_id") or ""))
            if (
                task is not None
                and task.status in _TEMP_RESOURCE_HOLDING_TASK_STATUSES
                and task.source_type == "provider_share_entry"
                and task.provider in {resource.provider, {"baidu": "baidu_share", "cloud189": "189_share", "thunder": "thunder_share"}[resource.provider]}
                and task.source_account_id == resource.account_id
                and task.source_credential_revision == resource.credential_revision
                and task.source_share_id == state.get("share_id")
                and task.source_entry_ref == state.get("source_file_id")
            ):
                key = hashlib.sha256(f"{task.task_id}\0{task.source_share_id}\0{task.source_entry_ref}".encode()).hexdigest()[:32]
                if resource.resource_id == f"native-{resource.provider}-saved:{key}":
                    return True
        if resource.provider == "guangya" and resource.resource_type == "provider_saved_share" and isinstance(state, dict):
            task = self._tasks.get(str(state.get("owner_id") or ""))
            if (
                task is not None
                and task.status in _TEMP_RESOURCE_HOLDING_TASK_STATUSES
                and task.source_type == "provider_share_entry"
                and task.provider in {"guangya", "guangya_share"}
                and not task.source_temp_resource_id
                and not task.owned_temp_resource_id
                and task.source_temp_resource_version is None
                and task.source_account_id == resource.account_id
                and task.source_credential_revision == resource.credential_revision
                and task.source_share_id == state.get("share_id")
                and task.source_entry_ref == state.get("source_file_id")
                and type(state.get("size")) is int
                and state["size"] >= 0
            ):
                identity = f"guangya:{task.source_share_id}:{task.source_entry_ref}:{state['size']}"
                stable_key = hashlib.sha256(f"{task.task_id}\0{task.source_share_id}\0{task.source_entry_ref}".encode()).hexdigest()[:32]
                legacy_key = hashlib.sha256(f"{task.task_id}:{identity}".encode()).hexdigest()[:32]
                if resource.source_identity == identity and resource.resource_id in {
                    f"native-guangya-saved:{stable_key}",
                    f"native-guangya-saved:{legacy_key}",
                }:
                    return True
        if resource.provider == "aliyun" and resource.resource_type == "provider_saved_share" and isinstance(state, dict):
            task = self._tasks.get(str(state.get("owner_id") or ""))
            if (
                task is not None
                and task.status in _TEMP_RESOURCE_HOLDING_TASK_STATUSES
                and task.source_type == "provider_share_entry"
                and task.provider in {"aliyun", "aliyun_share"}
                and not task.source_temp_resource_id
                and not task.owned_temp_resource_id
                and task.source_temp_resource_version is None
                and task.source_account_id == resource.account_id
                and task.source_credential_revision == resource.credential_revision
                and task.source_share_id == state.get("share_id")
                and task.source_entry_ref == state.get("source_file_id")
            ):
                key = hashlib.sha256(f"{task.task_id}\0{task.source_share_id}\0{task.source_entry_ref}".encode()).hexdigest()[:32]
                if resource.resource_id == f"native-aliyun-saved:{key}":
                    # Aliyun commits the owner before HTTP, while the executor
                    # can only attach its snapshot after resolve returns.
                    return True
        mount_path = _normalized_path(resource.mount_path)
        return any(
            task.status in _TEMP_RESOURCE_HOLDING_TASK_STATUSES
            and (task.source_temp_resource_id or task.owned_temp_resource_id) == resource.resource_id
            and _legacy_lifecycle_version(task.source_temp_resource_version) == resource.lifecycle_version
            and (not mount_path or _path_is_within(task.source_path, mount_path))
            for task in self._tasks.values()
        )


_TEMP_RESOURCE_HOLDING_TASK_STATUSES = {TaskStatus.PENDING, TaskStatus.AWAITING_CONFIRMATION, *_RUNNING_TASK_STATUSES}


def _normalized_path(value: object) -> str:
    text = str(value or "").strip().replace("\\", "/")
    if text != "/":
        text = text.rstrip("/")
    return text


def _path_is_within(path: object, parent: str) -> bool:
    normalized = _normalized_path(path)
    return bool(normalized and parent) and (normalized == parent or normalized.startswith(f"{parent}/"))


def _now() -> datetime:
    return datetime.now(UTC)


def _claim_is_active(record: TemporaryResourceRecord, now: datetime) -> bool:
    return record.cleanup_claim_expires_at is not None and record.cleanup_claim_expires_at > now


def _creation_claim_is_active(record: TemporaryResourceRecord, now: datetime) -> bool:
    return record.creation_claim_expires_at is not None and record.creation_claim_expires_at > now


def _resource_not_owned() -> NetdiskRapidError:
    return NetdiskRapidError(
        "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
        "managed temporary resource is unavailable",
    )


def _legacy_lifecycle_version(value: int | None) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise _resource_not_owned()
    return value


def _lifecycle_matches(actual: int, expected: object) -> bool:
    return isinstance(expected, int) and not isinstance(expected, bool) and expected >= 0 and actual == expected


def _page_order(records, order: str = "asc") -> list[TransferTaskRecord]:
    if order not in TASK_LIST_ORDERS:
        raise NetdiskRapidError("VALIDATION_ERROR", f"unknown task list order: {order}")
    return sorted(records, key=lambda record: (record.created_at, record.task_id), reverse=order == "desc")


# 任务列表按名字搜索（q）：在 source_path 里找子串，只忽略 ASCII 大小写。
# SQLite 的 lower() 只转 ASCII，内存实现跟它保持一致，两边结果才能逐页相同。
_ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)


def _search_key(text: str | None) -> str:
    return (text or "").translate(_ASCII_LOWER)


def task_search_needle(q: str | None) -> str | None:
    """规范化搜索词：去掉首尾空白、ASCII 转小写；空串视为不搜索。"""
    text = (q or "").strip()
    return _search_key(text) if text else None


def _status_filter(status: TaskStatusFilter) -> frozenset[str] | None:
    if status is None:
        return None
    return frozenset((status,) if isinstance(status, str) else status)


def _status_counts(pairs: Iterable[tuple[str, int]]) -> dict[str, int]:
    """按 TaskStatus 定义顺序给出每个状态的数量（没有的为 0）；未知状态值与 _decode_task 一样直接报错。"""
    counts = {status.value: 0 for status in TaskStatus}
    for value, count in pairs:
        counts[TaskStatus(value).value] += count
    return counts


def _positive_int(value: object, default: int = 1) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def _non_negative_int(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        return 0
    return max(0, value)


def _sanitize_attempt(record: TransferAttemptRecord) -> TransferAttemptRecord:
    if record.error_message is None:
        return record
    return replace(record, error_message=redact_sensitive_text(record.error_message))


def _sanitize_task(record: TransferTaskRecord) -> TransferTaskRecord:
    if record.error_message is None:
        return record
    return replace(record, error_message=redact_sensitive_text(record.error_message))


def _sanitize_batch(record: BatchTaskRecord) -> BatchTaskRecord:
    if record.error_message is None:
        return record
    return replace(record, error_message=redact_sensitive_text(record.error_message))


def _sanitize_batch_item(record: BatchItemRecord) -> BatchItemRecord:
    if record.error_message is None:
        return record
    return replace(record, error_message=redact_sensitive_text(record.error_message))


def _sanitize_temp(record: TemporaryResourceRecord) -> TemporaryResourceRecord:
    return replace(
        record,
        provider_state=deepcopy(record.provider_state),
        last_error=redact_sensitive_text(record.last_error) if record.last_error is not None else None,
    )


def _task_version_matches(current: TransferTaskRecord, expected: TransferTaskRecord) -> bool:
    return (current.status, current.run_no, current.source_secret_ref, current.updated_at) == (
        expected.status,
        expected.run_no,
        expected.source_secret_ref,
        expected.updated_at,
    )


def _apply_task_patch(record: TransferTaskRecord, patch: TransferTaskPatch) -> TransferTaskRecord:
    generic_disposition = patch.source_disposition
    generic_resource_id = patch.source_temp_resource_id
    if patch.owned_temp_resource_id is not UNSET_PATCH_VALUE and patch.owned_temp_resource_id:
        if generic_disposition is UNSET_PATCH_VALUE:
            generic_disposition = SourceDisposition.OWNED_TEMPORARY
        if generic_resource_id is UNSET_PATCH_VALUE:
            generic_resource_id = patch.owned_temp_resource_id
    generic_operation = patch.openlist_transfer_operation
    generic_task_id = patch.openlist_transfer_task_id
    generic_source_path = patch.openlist_transfer_source_path
    generic_target_path = patch.openlist_transfer_target_path
    generic_retry_requested = patch.openlist_transfer_retry_requested
    updated = replace(
        record,
        status=patch.status if patch.status is not None else record.status,
        provider=patch.provider if patch.provider is not None else record.provider,
        transfer_mode=patch.transfer_mode if patch.transfer_mode is not None else record.transfer_mode,
        material_mode=patch.material_mode if patch.material_mode is not None else record.material_mode,
        source_stage=patch.source_stage if patch.source_stage is not None else record.source_stage,
        progress_bytes=_non_negative_int(patch.progress_bytes) if patch.progress_bytes is not None else record.progress_bytes,
        total_bytes=_non_negative_int(patch.total_bytes) if patch.total_bytes is not None else record.total_bytes,
        error_code=patch.error_code if patch.error_code is not UNSET_PATCH_VALUE else record.error_code,
        error_message=(
            redact_sensitive_text(patch.error_message)
            if isinstance(patch.error_message, str)
            else (None if patch.error_message is None else record.error_message)
        ),
        run_no=record.run_no + 1 if patch.increment_run_no else record.run_no,
        updated_at=patch.updated_at or _now(),
        pending_reason=patch.pending_reason if patch.pending_reason is not UNSET_PATCH_VALUE else record.pending_reason,
        pending_name=patch.pending_name if patch.pending_name is not UNSET_PATCH_VALUE else record.pending_name,
        owned_temp_resource_id=(patch.owned_temp_resource_id if patch.owned_temp_resource_id is not UNSET_PATCH_VALUE else record.owned_temp_resource_id),
        source_disposition=(generic_disposition if generic_disposition is not UNSET_PATCH_VALUE else record.source_disposition),
        source_temp_resource_id=(generic_resource_id if generic_resource_id is not UNSET_PATCH_VALUE else record.source_temp_resource_id),
        source_temp_resource_version=(
            patch.source_temp_resource_version if patch.source_temp_resource_version is not UNSET_PATCH_VALUE else record.source_temp_resource_version
        ),
        openlist_transfer_operation=(generic_operation if generic_operation is not UNSET_PATCH_VALUE else record.openlist_transfer_operation),
        openlist_transfer_task_id=(generic_task_id if generic_task_id is not UNSET_PATCH_VALUE else record.openlist_transfer_task_id),
        openlist_transfer_source_path=(generic_source_path if generic_source_path is not UNSET_PATCH_VALUE else record.openlist_transfer_source_path),
        openlist_transfer_target_path=(generic_target_path if generic_target_path is not UNSET_PATCH_VALUE else record.openlist_transfer_target_path),
        openlist_transfer_retry_requested=(generic_retry_requested if generic_retry_requested is not None else record.openlist_transfer_retry_requested),
        source_password=(patch.source_password if patch.source_password is not UNSET_PATCH_VALUE else record.source_password),
        source_password_required=(patch.source_password_required if patch.source_password_required is not None else record.source_password_required),
        source_secret_ref=(patch.source_secret_ref if patch.source_secret_ref is not UNSET_PATCH_VALUE else record.source_secret_ref),
        source_share_id=(patch.source_share_id if patch.source_share_id is not UNSET_PATCH_VALUE else record.source_share_id),
        source_entry_ref=(patch.source_entry_ref if patch.source_entry_ref is not UNSET_PATCH_VALUE else record.source_entry_ref),
        source_entry_path=(patch.source_entry_path if patch.source_entry_path is not UNSET_PATCH_VALUE else record.source_entry_path),
        source_account_id=(patch.source_account_id if patch.source_account_id is not UNSET_PATCH_VALUE else record.source_account_id),
        target_account_id=(patch.target_account_id if patch.target_account_id is not UNSET_PATCH_VALUE else record.target_account_id),
        route_mode=(patch.route_mode if patch.route_mode is not UNSET_PATCH_VALUE else record.route_mode),
        route_revision=(patch.route_revision if patch.route_revision is not UNSET_PATCH_VALUE else record.route_revision),
        source_credential_revision=(
            patch.source_credential_revision if patch.source_credential_revision is not UNSET_PATCH_VALUE else record.source_credential_revision
        ),
        target_credential_revision=(
            patch.target_credential_revision if patch.target_credential_revision is not UNSET_PATCH_VALUE else record.target_credential_revision
        ),
        upload_checkpoint_json=(patch.upload_checkpoint_json if patch.upload_checkpoint_json is not UNSET_PATCH_VALUE else record.upload_checkpoint_json),
        spool_path=(patch.spool_path if patch.spool_path is not UNSET_PATCH_VALUE else record.spool_path),
        spool_sha1=(patch.spool_sha1 if patch.spool_sha1 is not UNSET_PATCH_VALUE else record.spool_sha1),
    )
    return updated


def _apply_batch_patch(record: BatchTaskRecord, patch: BatchTaskPatch) -> BatchTaskRecord:
    return replace(
        record,
        status=patch.status if patch.status is not None else record.status,
        expansion_status=patch.expansion_status if patch.expansion_status is not None else record.expansion_status,
        total_count=_non_negative_int(patch.total_count) if patch.total_count is not None else record.total_count,
        discovered_count=_non_negative_int(patch.discovered_count) if patch.discovered_count is not None else record.discovered_count,
        runnable_count=_non_negative_int(patch.runnable_count) if patch.runnable_count is not None else record.runnable_count,
        success_count=_non_negative_int(patch.success_count) if patch.success_count is not None else record.success_count,
        failed_count=_non_negative_int(patch.failed_count) if patch.failed_count is not None else record.failed_count,
        skipped_count=_non_negative_int(patch.skipped_count) if patch.skipped_count is not None else record.skipped_count,
        running_count=_non_negative_int(patch.running_count) if patch.running_count is not None else record.running_count,
        cancelled_count=_non_negative_int(patch.cancelled_count) if patch.cancelled_count is not None else record.cancelled_count,
        total_bytes=_non_negative_int(patch.total_bytes) if patch.total_bytes is not None else record.total_bytes,
        processed_bytes=_non_negative_int(patch.processed_bytes) if patch.processed_bytes is not None else record.processed_bytes,
        cursor=patch.cursor if patch.cursor is not None else record.cursor,
        source_secret_ref=(patch.source_secret_ref if patch.source_secret_ref is not UNSET_PATCH_VALUE else record.source_secret_ref),
        error_code=patch.error_code if patch.error_code is not UNSET_PATCH_VALUE else record.error_code,
        error_message=(
            redact_sensitive_text(patch.error_message)
            if isinstance(patch.error_message, str)
            else (None if patch.error_message is None else record.error_message)
        ),
        run_no=record.run_no + 1 if patch.increment_run_no else record.run_no,
        updated_at=patch.updated_at or _now(),
    )


def _batch_item_key(batch_id: str, source_identity: str, target_type: str, target_cid: str) -> tuple[str, str, str, str]:
    return batch_id, source_identity, target_type, target_cid


def _normalize_proof_key(key: ProofCacheKey) -> ProofCacheKey:
    return ProofCacheKey(key.full_sha1.upper(), key.size, key.sign_check)


def _sanitize_link_record(record: LinkCacheRecord) -> LinkCacheRecord:
    raw_headers = dict(record.headers or {})
    return replace(
        record,
        url="[REDACTED_URL]" if record.url else "",
        headers={},
        url_hash=record.url_hash or _sha256_text(record.url),
        headers_hash=record.headers_hash or _sha256_text(json.dumps(raw_headers, ensure_ascii=False, sort_keys=True)),
        host=record.host or _safe_host(record.url),
    )


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_host(url: str) -> str | None:
    try:
        return urlparse(url).hostname
    except ValueError:
        return None
