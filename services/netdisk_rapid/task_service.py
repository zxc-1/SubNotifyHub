from __future__ import annotations

import hashlib
import posixpath
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import AsyncIterator, Literal

from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
from services.netdisk_rapid.creation_guard import CreationGuardMixin, creation_scope
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchItemRecord,
    BatchStatus,
    BatchTaskPatch,
    BatchTaskRecord,
    MaterialMode,
    RapidAttemptView,
    RapidBatchSubmitReceipt,
    RapidBatchView,
    RapidSubmitReceipt,
    RapidTaskView,
    SourceDisposition,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.native_task_service import NativeTaskServiceMixin, _has_local_delivery_material
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, build_effective_batch_options
from services.netdisk_rapid.provider_detector import ShareProviderDetector
from services.netdisk_rapid.provider_registry import connection_provider_id, require_dynamic_openlist_provider
from services.netdisk_rapid.recovery import resume_pending_and_interrupted
from services.netdisk_rapid.task_store import TaskStatusFilter
from services.netdisk_rapid.task_views import attempt_view, batch_view, batch_view_with_items, task_view

TargetType = Literal["115_normal", "115_open"]

_RUNNING = {
    TaskStatus.DETECTING,
    TaskStatus.PROBING_NATIVE,
    TaskStatus.RECEIVING,
    TaskStatus.RESOLVING_OPENLIST,
    TaskStatus.PREFLIGHTING,
    TaskStatus.HASHING,
    TaskStatus.RAPIDING,
    TaskStatus.UPLOADING,
    TaskStatus.MOVING,
    TaskStatus.CLEANING,
    TaskStatus.CANCEL_REQUESTED,
}
_RETRYABLE = {TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.SKIPPED}
_RESUME = {TaskStatus.PENDING, *_RUNNING}
_BATCH_RUNNING = {BatchStatus.PENDING, BatchStatus.RUNNING, BatchStatus.CANCEL_REQUESTED}
_BATCH_RETRYABLE = {BatchStatus.FAILED, BatchStatus.PARTIAL_SUCCESS, BatchStatus.CANCELLED}


@dataclass
class _BatchRetryState:
    retryable_items: tuple[BatchItemRecord, ...]
    current_tasks: dict[str, TransferTaskRecord | None]
    acquired: list[tuple[str, str, int]]
    cancel_markers: dict[str, bool]
    updated_tasks: dict[str, TransferTaskRecord] = field(default_factory=dict)
    enqueued_task_ids: set[str] = field(default_factory=set)
    batch_updated: bool = False


class NetdiskRapidTaskService(NativeTaskServiceMixin, CreationGuardMixin):
    def __init__(
        self,
        *,
        store,
        worker=None,
        global_options: RapidGlobalOptions | None = None,
        batch_worker=None,
        route_resolver=None,
        source_tree_registry: NativeProviderRegistry | None = None,
        detector: ShareProviderDetector | None = None,
        task_secret_service: TaskSecretService | None = None,
        legacy_creation_guard=None,
    ) -> None:
        self.store = store
        self.worker = worker
        self.batch_worker = batch_worker
        self.global_options = global_options or RapidGlobalOptions()
        self.route_resolver = route_resolver
        self.source_tree_registry = source_tree_registry or NativeProviderRegistry()
        self.detector = detector
        self.task_secret_service = task_secret_service
        self.legacy_creation_guard = legacy_creation_guard
        self._initialize_creation_guard()

    async def submit_openlist_path(self, *, path: str, target_cid: str, target_type: TargetType) -> RapidSubmitReceipt:
        return await self._create_task(
            source_type="openlist_path",
            provider="openlist",
            source_identity=_identity("openlist:path", path),
            source_path=path,
            target_cid=target_cid,
            target_type=target_type,
        )

    async def submit_owned_openlist_path(
        self,
        *,
        path: str,
        target_cid: str,
        target_type: TargetType,
        owned_temp_resource_id: str,
        source_temp_resource_version: int,
    ) -> RapidSubmitReceipt:
        resource_id = str(owned_temp_resource_id or "").strip()
        if not resource_id:
            raise NetdiskRapidError("OPENLIST_MOVE_SOURCE_NOT_OWNED", "owned temporary resource identity is required")
        return await self._create_task(
            source_type="openlist_path",
            provider="openlist",
            source_identity=_identity("openlist:path", path),
            source_path=path,
            target_cid=target_cid,
            target_type=target_type,
            owned_temp_resource_id=resource_id,
            source_temp_resource_id=resource_id,
            source_temp_resource_version=source_temp_resource_version,
            source_disposition=SourceDisposition.OWNED_TEMPORARY,
        )

    async def submit_managed_openlist_path(
        self,
        *,
        path: str,
        target_cid: str,
        target_type: TargetType,
        source_temp_resource_id: str,
        source_temp_resource_version: int,
        provider: str,
        source_share_id: str | None = None,
        source_password: str | None = None,
    ) -> RapidSubmitReceipt:
        spec = require_dynamic_openlist_provider(provider)
        resource_id = str(source_temp_resource_id or "").strip()
        if not resource_id:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource identity is required",
            )
        return await self._create_task(
            source_type="openlist_path",
            provider=spec.name,
            source_identity=_identity("openlist:path", path),
            source_path=path,
            target_cid=target_cid,
            target_type=target_type,
            source_share_id=source_share_id,
            source_password=source_password,
            source_temp_resource_id=resource_id,
            source_temp_resource_version=source_temp_resource_version,
            source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        )

    async def submit_openlist_share(
        self,
        *,
        share_id: str,
        password: str | None,
        entry_path: str | None,
        target_cid: str,
        target_type: TargetType,
    ) -> RapidSubmitReceipt:
        path = entry_path or share_id
        return await self._create_task(
            source_type="openlist_share",
            provider="openlist",
            source_identity=_identity("openlist:share", f"{share_id}:{path}"),
            source_path=path,
            target_cid=target_cid,
            target_type=target_type,
            source_share_id=share_id,
            source_password=password,
        )

    @creation_scope(require_legacy=True)
    async def submit_openlist_directory(
        self,
        *,
        path: str,
        target_cid: str,
        target_type: TargetType,
        options: RapidBatchOptions,
    ) -> RapidBatchSubmitReceipt:
        effective = build_effective_batch_options(self.global_options, options)
        accepted_at = _now()
        batch_id = f"netdisk-rapid-batch-{uuid.uuid4().hex}"
        await self.store.create_batch(
            BatchTaskRecord(
                batch_id=batch_id,
                status=BatchStatus.PENDING,
                expansion_status=BatchExpansionStatus.PENDING,
                target_type=target_type,
                target_cid=target_cid,
                source_path=path,
                created_at=accepted_at,
                updated_at=accepted_at,
                total_count=None,
                discovered_count=0,
                recursive=effective.recursive,
                concurrency=effective.concurrency,
            )
        )
        await self._record_legacy_creation(accepted_at)
        if self.batch_worker is not None and hasattr(self.batch_worker, "enqueue_batch"):
            await self.batch_worker.enqueue_batch(batch_id)
        return RapidBatchSubmitReceipt(batch_id, "batch", "pending", "pending", None, 0, accepted_at)

    @creation_scope(require_legacy=True)
    async def submit_managed_openlist_directory(
        self,
        *,
        path: str,
        target_cid: str,
        target_type: TargetType,
        options: RapidBatchOptions,
        provider: str,
        source_temp_resource_id: str,
        source_temp_resource_version: int,
    ) -> RapidBatchSubmitReceipt:
        spec = require_dynamic_openlist_provider(provider)
        resource_id = str(source_temp_resource_id or "").strip()
        if not resource_id:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource identity is required",
            )
        accepted_at = _now()
        resource = await self.store.get_temp_resource(resource_id)
        if resource is None or resource.resource_type != "openlist_storage":
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource was not found",
            )
        if resource.provider != spec.name:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource provider does not match",
            )
        if resource.lifecycle_version != _legacy_lifecycle_version(source_temp_resource_version):
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource lifecycle does not match",
            )
        if resource.expires_at <= accepted_at:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource lease has expired",
            )
        source_path = str(path or "")
        segments = source_path.split("/")[1:]
        mount_path = str(resource.mount_path or "").rstrip("/")
        invalid_path = (
            not source_path.startswith("/")
            or source_path.endswith("/")
            or "\\" in source_path
            or any(segment in {"", ".", ".."} for segment in segments)
            or posixpath.normpath(source_path) != source_path
        )
        outside_mount = source_path != mount_path and not source_path.startswith(f"{mount_path}/")
        if not mount_path or invalid_path or outside_mount:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "source path is outside its managed temporary resource",
            )
        effective = build_effective_batch_options(self.global_options, options)
        batch_id = f"netdisk-rapid-batch-{uuid.uuid4().hex}"
        batch = BatchTaskRecord(
            batch_id=batch_id,
            status=BatchStatus.PENDING,
            expansion_status=BatchExpansionStatus.PENDING,
            target_type=target_type,
            target_cid=target_cid,
            source_path=source_path,
            created_at=accepted_at,
            updated_at=accepted_at,
            provider=spec.name,
            source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
            source_temp_resource_id=resource_id,
            source_temp_resource_version=resource.lifecycle_version,
            total_count=None,
            discovered_count=0,
            recursive=effective.recursive,
            concurrency=effective.concurrency,
        )
        await self.store.acquire_temp_resource(resource_id, batch_id, resource.expires_at, resource.lifecycle_version)
        batch_created = False
        try:
            await self.store.create_batch(batch)
            batch_created = True
            await self._record_legacy_creation(accepted_at)
            if self.batch_worker is not None and hasattr(self.batch_worker, "enqueue_batch"):
                await self.batch_worker.enqueue_batch(batch_id)
        except BaseException:
            try:
                if batch_created:
                    await self.store.update_batch(
                        batch_id,
                        BatchTaskPatch(
                            status=BatchStatus.FAILED,
                            expansion_status=BatchExpansionStatus.FAILED,
                            error_code="BATCH_ENQUEUE_FAILED",
                            error_message="batch expansion could not be scheduled",
                        ),
                    )
            finally:
                await self.store.release_temp_resource_owner(resource_id, batch_id, resource.lifecycle_version)
            raise
        return RapidBatchSubmitReceipt(batch_id, "batch", "pending", "pending", None, 0, accepted_at)

    @creation_scope(require_legacy=False)
    async def submit_multi_target(
        self,
        *,
        source_type: str,
        source_path: str,
        provider: str,
        source_identity: str,
        targets: list[tuple[TargetType, str]],
        source_share_id: str | None = None,
        source_password: str | None = None,
        source_entry_ref: str | None = None,
        source_entry_path: str | None = None,
        requested_source_account_id: str | None = None,
        requested_target_account_id: str | None = None,
    ) -> RapidBatchSubmitReceipt:
        if not targets:
            raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "multi-target submit needs at least one target")
        seen_targets: set[tuple[str, str]] = set()
        for target_type, target_cid in targets:
            key = (str(target_type), str(target_cid))
            if key in seen_targets:
                raise NetdiskRapidError("RAPID_TARGET_DUPLICATED", f"duplicated target: {target_type}:{target_cid}")
            seen_targets.add(key)
        if source_type == "provider_share_entry":
            return await self._create_native_multi_target_batch(
                provider=provider,
                source_identity=source_identity,
                source_path=source_path,
                source_share_id=source_share_id,
                source_entry_ref=source_entry_ref,
                source_entry_path=source_entry_path or source_path,
                source_password=source_password,
                targets=targets,
                requested_source_account_id=requested_source_account_id,
                requested_target_account_id=requested_target_account_id,
            )
        self._require_legacy_creation(self._current_creation_allows_legacy())
        effective = build_effective_batch_options(self.global_options, None)
        accepted_at = _now()
        batch_id = f"netdisk-rapid-batch-{uuid.uuid4().hex}"
        await self.store.create_batch(
            BatchTaskRecord(
                batch_id=batch_id,
                status=BatchStatus.PENDING,
                expansion_status=BatchExpansionStatus.COMPLETED,
                target_type=targets[0][0],
                target_cid=targets[0][1],
                source_path=source_path,
                created_at=accepted_at,
                updated_at=accepted_at,
                total_count=len(targets),
                discovered_count=len(targets),
                recursive=False,
                concurrency=min(len(targets), effective.concurrency),
            )
        )
        await self._record_legacy_creation(accepted_at)
        for target_type, target_cid in targets:
            receipt = await self._create_task(
                source_type=source_type,
                provider=provider,
                source_identity=source_identity,
                source_path=source_path,
                target_cid=target_cid,
                target_type=target_type,
                batch_id=batch_id,
                source_share_id=source_share_id,
                source_password=source_password,
            )
            await self.store.upsert_batch_item(
                BatchItemRecord(
                    batch_id=batch_id,
                    source_identity=source_identity,
                    target_type=target_type,
                    target_cid=target_cid,
                    source_path=source_path,
                    status=TaskStatus.PENDING,
                    created_at=accepted_at,
                    updated_at=accepted_at,
                    task_id=receipt.task_id,
                )
            )
        await self.store.recompute_batch_counters(batch_id)
        return RapidBatchSubmitReceipt(batch_id, "batch", "pending", "pending", len(targets), len(targets), accepted_at)

    async def get_task(self, task_id: str) -> RapidTaskView:
        record = await self.store.get_task(task_id)
        if record is None:
            raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")
        return task_view(record)

    async def list_attempts(self, task_id: str) -> tuple[RapidAttemptView, ...]:
        record = await self.store.get_task(task_id)
        if record is None:
            raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")
        attempts = await self.store.list_attempts(task_id)
        return tuple(attempt_view(attempt) for attempt in attempts)

    async def list_tasks(self, *, limit: int, cursor: str | None = None, status: str | None = None) -> tuple[RapidTaskView, ...]:
        rows, _next = await self.store.list_tasks(limit=limit, cursor=cursor, status=status)
        return tuple(task_view(record) for record in rows)

    async def list_task_page(
        self, *, limit: int, cursor: str | None = None, status: TaskStatusFilter = None, order: str = "asc", q: str | None = None
    ) -> tuple[tuple[RapidTaskView, ...], str | None]:
        # q 为空时不传：保持对只认旧参数的 store 实现兼容
        search = {"q": q} if q else {}
        rows, next_cursor = await self.store.list_tasks(limit=limit, cursor=cursor, status=status, order=order, **search)
        return tuple(task_view(record) for record in rows), next_cursor

    async def count_tasks_by_status(self, *, q: str | None = None) -> dict[str, int]:
        return await self.store.count_tasks_by_status(**({"q": q} if q else {}))

    async def delete_task(self, task_id: str) -> str:
        record = await self._task_or_raise(task_id)
        if record.status is not TaskStatus.FAILED:
            raise NetdiskRapidError(
                "TASK_DELETE_NOT_ALLOWED",
                f"task status is not deletable: {record.status.value}",
            )
        if record.batch_id is not None or record.parent_task_id is not None:
            raise NetdiskRapidError(
                "TASK_DELETE_NOT_ALLOWED",
                "batch-linked task cannot be deleted independently",
            )
        if record.source_type == "provider_share_entry" and getattr(self, "native_only", False):
            await self.native_executor.discard_task(record)
        try:
            await self.store.delete_task(task_id)
        except KeyError as exc:
            raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}") from exc
        await self._delete_secret_ref(record.source_secret_ref)
        self._clear_cancel(task_id)
        return task_id

    @creation_scope(require_legacy=False)
    async def retry_task(self, task_id: str, *, password: str | None = None) -> RapidSubmitReceipt:
        record = await self._task_or_raise(task_id)
        self._require_record_creation_allowed(record)
        self._validate_retry_status(record)
        replacement = None
        normalized_password: str | None = None
        secret_service = self.task_secret_service
        normalized_password = await self._retry_password(record, password)
        cancel_marker = self._cancel_marker_requested(task_id)
        self._clear_cancel(task_id)
        acquired = None
        updated = None
        try:
            acquired = await self._acquire_retry_owner(
                record.source_temp_resource_id,
                task_id,
                record.source_temp_resource_version,
                native_task=record,
            )
            # A rejected source must not invalidate the secret still referenced by the task.
            if normalized_password is not None and secret_service is not None:
                replacement = await secret_service.prepare_replacement_for_task(
                    task_id=record.task_id,
                    provider_id=connection_provider_id(record.provider),
                    secret=ShareAccessSecret(password=normalized_password),
                    expires_at=_task_secret_expiry(),
                )
                if not getattr(self, "native_only", False):
                    await secret_service.apply_replacement(replacement)
            restage_source = record.source_temp_resource_id is not None and acquired is None
            updated = await self._commit_retry_patch(
                record,
                TransferTaskPatch(
                    status=TaskStatus.PENDING,
                    error_code=None,
                    error_message=None,
                    increment_run_no=True,
                    openlist_transfer_retry_requested=record.openlist_transfer_task_id is not None,
                    source_password=None,
                    source_secret_ref=replacement.secret_ref if replacement is not None else record.source_secret_ref,
                    source_temp_resource_id=None if restage_source else record.source_temp_resource_id,
                    source_temp_resource_version=None if restage_source else record.source_temp_resource_version,
                ),
                replacement,
            )
            await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="retry", run_no=updated.run_no))
            if replacement is not None and secret_service is not None:
                await secret_service.finalize_replacement(replacement)
            await self._enqueue(task_id)
        except BaseException:
            try:
                if replacement is not None and secret_service is not None:
                    # A cancelled await may have committed: inspect the durable reference first.
                    persisted = await self.store.get_task(task_id)
                    if persisted is not None and persisted.source_secret_ref == replacement.secret_ref:
                        updated = persisted
                    elif not getattr(self, "native_only", False):
                        await secret_service.rollback_replacement(replacement)
                if updated is not None:
                    await self._mark_retry_enqueue_failed(task_id, updated.run_no)
            finally:
                await self._compensate_retry_state(record, updated, acquired, cancel_marker)
            raise
        return RapidSubmitReceipt(task_id, "task", "pending", updated.updated_at)

    async def _retry_password(self, record, password):
        normalized_password = None
        secret_service = self.task_secret_service
        if record.source_type == "provider_share_entry" and record.source_password_required and not _has_local_delivery_material(record):
            normalized_password = str(password or "").strip()
            if not normalized_password:
                await self._require_native_retry_secret(record)
            if secret_service is None:
                raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        return normalized_password or None

    async def cancel_task(self, task_id: str) -> RapidTaskView:
        record = await self._task_or_raise(task_id)
        if record.status is TaskStatus.PENDING or record.status is TaskStatus.AWAITING_CONFIRMATION:
            updated = await self.store.update_task(
                task_id,
                TransferTaskPatch(status=TaskStatus.CANCELLED, pending_reason=None, pending_name=None),
            )
            self._request_cancel(task_id)
            await self._delete_secret_ref(record.source_secret_ref)
            if record.source_temp_resource_id is not None:
                await self.store.release_temp_resource_owner(
                    record.source_temp_resource_id,
                    task_id,
                    _legacy_lifecycle_version(record.source_temp_resource_version),
                )
        elif record.status in _RUNNING:
            updated = await self.store.update_task(task_id, TransferTaskPatch(status=TaskStatus.CANCEL_REQUESTED))
            self._request_cancel(task_id)
        else:
            return task_view(record)
        await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="cancel", run_no=updated.run_no))
        return task_view(updated)

    @creation_scope(require_legacy=False)
    async def confirm_task(self, task_id: str) -> RapidSubmitReceipt:
        """恢复历史版本遗留的待确认任务。"""
        record = await self._task_or_raise(task_id)
        self._require_record_creation_allowed(record)
        if record.status is not TaskStatus.AWAITING_CONFIRMATION:
            raise NetdiskRapidError("TASK_NOT_AWAITING_CONFIRMATION", f"task is not awaiting confirmation: {record.status.value}")
        updated = await self.store.update_task(
            task_id,
            TransferTaskPatch(
                status=TaskStatus.PENDING,
                pending_reason=None,
                pending_name=None,
                error_code=None,
                error_message=None,
                increment_run_no=True,
            ),
        )
        await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="confirm", run_no=updated.run_no))
        self._clear_cancel(task_id)
        await self._enqueue(task_id)
        return RapidSubmitReceipt(task_id, "task", "pending", updated.updated_at)

    async def get_batch(self, batch_id: str) -> RapidBatchView:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            raise NetdiskRapidError("BATCH_NOT_FOUND", f"batch not found: {batch_id}")
        return await batch_view_with_items(batch, self.store)

    @creation_scope(require_legacy=False)
    async def retry_batch(self, batch_id: str) -> RapidBatchView:
        batch = await self._batch_or_raise(batch_id)
        self._require_record_creation_allowed(batch)
        if batch.status is BatchStatus.SUCCESS:
            raise NetdiskRapidError("BATCH_RETRY_NOT_ALLOWED", "successful batch cannot be retried")
        if batch.status in _BATCH_RUNNING:
            raise NetdiskRapidError("BATCH_ALREADY_RUNNING", "batch is already running")
        if batch.status not in _BATCH_RETRYABLE:
            raise NetdiskRapidError("BATCH_RETRY_NOT_ALLOWED", f"batch status is not retryable: {batch.status.value}")
        state = await self._prepare_batch_retry(batch)
        try:
            updated = await self._enqueue_batch_retry(batch, state)
        except BaseException:
            await self._reconcile_failed_batch_retry(batch, state)
            raise
        return batch_view(updated)

    async def _prepare_batch_retry(self, batch: BatchTaskRecord) -> _BatchRetryState:
        retryable_items = tuple(item for item in await self.store.list_batch_items(batch.batch_id) if item.status in {TaskStatus.FAILED, TaskStatus.CANCELLED})
        cancel_markers = {item.task_id: self._cancel_marker_requested(item.task_id) for item in retryable_items if item.task_id}
        for task_id in cancel_markers:
            self._clear_cancel(task_id)
        owner_bindings: list[tuple[str, str, int]] = []
        if batch.source_temp_resource_id is not None:
            owner_bindings.append(
                (
                    batch.source_temp_resource_id,
                    batch.batch_id,
                    _legacy_lifecycle_version(batch.source_temp_resource_version),
                )
            )
        current_tasks: dict[str, TransferTaskRecord | None] = {}
        try:
            for item in retryable_items:
                if not item.task_id:
                    continue
                current_task = await self.store.get_task(item.task_id)
                current_tasks[item.task_id] = current_task
                if current_task is not None:
                    await self._require_native_retry_secret(current_task)
                if current_task is not None and current_task.source_temp_resource_id is not None:
                    owner_bindings.append(
                        (
                            current_task.source_temp_resource_id,
                            item.task_id,
                            _legacy_lifecycle_version(current_task.source_temp_resource_version),
                        )
                    )
            acquired = await self._acquire_batch_retry_owners(owner_bindings, current_tasks)
        except BaseException:
            for task_id, was_requested in cancel_markers.items():
                self._restore_cancel_marker(task_id, was_requested)
            raise
        return _BatchRetryState(retryable_items, current_tasks, acquired, cancel_markers)

    async def _require_native_retry_secret(self, task: TransferTaskRecord) -> None:
        if task.source_type != "provider_share_entry" or not task.source_password_required or _has_local_delivery_material(task):
            return
        if not task.source_secret_ref:
            raise NetdiskRapidError("TASK_SECRET_REQUIRED", "share password must be entered again")
        if self.task_secret_service is None:
            raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        async with self.task_secret_service.lease(
            secret_ref=task.source_secret_ref,
            owner_type="task",
            owner_id=task.task_id,
            provider_id=connection_provider_id(task.provider),
        ) as secret:
            if not secret.password:
                raise NetdiskRapidError("TASK_SECRET_REQUIRED", "share password must be entered again")

    async def _acquire_batch_retry_owners(
        self,
        owner_bindings: list[tuple[str, str, int]],
        current_tasks: dict[str, TransferTaskRecord | None],
    ) -> list[tuple[str, str, int]]:
        acquired: list[tuple[str, str, int]] = []
        try:
            for resource_id, owner_id, lifecycle_version in owner_bindings:
                owner = await self._acquire_retry_owner(resource_id, owner_id, lifecycle_version, native_task=current_tasks.get(owner_id))
                if owner is not None:
                    acquired.append((resource_id, owner_id, lifecycle_version))
        except BaseException:
            for resource_id, owner_id, lifecycle_version in acquired:
                await self.store.release_temp_resource_owner(resource_id, owner_id, lifecycle_version)
            raise
        return acquired

    async def _enqueue_batch_retry(self, batch: BatchTaskRecord, state: _BatchRetryState) -> BatchTaskRecord:
        acquired_task_ids = {owner_id for _, owner_id, _ in state.acquired}
        reset_items = await self.store.reset_retryable_batch_children(batch.batch_id)
        for item in reset_items:
            if not item.task_id:
                continue
            current_task = state.current_tasks.get(item.task_id)
            restage_source = current_task is not None and current_task.source_temp_resource_id is not None and item.task_id not in acquired_task_ids
            task = await self.store.update_task(
                item.task_id,
                TransferTaskPatch(
                    status=TaskStatus.PENDING,
                    error_code=None,
                    error_message=None,
                    increment_run_no=True,
                    openlist_transfer_retry_requested=bool(current_task and current_task.openlist_transfer_task_id),
                    source_temp_resource_id=None if restage_source or current_task is None else current_task.source_temp_resource_id,
                    source_temp_resource_version=None if restage_source or current_task is None else current_task.source_temp_resource_version,
                ),
            )
            state.updated_tasks[item.task_id] = task
            await self.store.append_attempt(
                item.task_id,
                TransferAttemptRecord(TransferMode.REJECT, phase="retry_batch", run_no=task.run_no),
            )
            await self.store.sync_batch_child(task)
        # Publish the new batch only after every retry child has its new run.
        # A delayed old-run sync then reads the prepared child, never an old
        # cancellation capable of terminating the newly published batch.
        updated = await self.store.update_batch(
            batch.batch_id,
            BatchTaskPatch(
                status=BatchStatus.PENDING,
                expansion_status=(
                    BatchExpansionStatus.COMPLETED
                    if batch.source_type == "provider_share_directory" and batch.expansion_status is BatchExpansionStatus.COMPLETED
                    else BatchExpansionStatus.PENDING
                ),
                error_code=None,
                error_message=None,
                increment_run_no=True,
            ),
        )
        state.batch_updated = True
        for item in reset_items:
            if not item.task_id:
                continue
            await self._enqueue(item.task_id)
            state.enqueued_task_ids.add(item.task_id)
        if updated.expansion_status is BatchExpansionStatus.COMPLETED:
            updated = await self.store.recompute_batch_status(batch.batch_id)
        if self.batch_worker is not None and hasattr(self.batch_worker, "enqueue_batch"):
            await self.batch_worker.enqueue_batch(batch.batch_id)
        return updated

    async def _reconcile_failed_batch_retry(self, batch: BatchTaskRecord, state: _BatchRetryState) -> None:
        try:
            for item in state.retryable_items:
                task_id = item.task_id
                if task_id is not None and task_id in state.enqueued_task_ids:
                    continue
                if task_id is not None and task_id in state.updated_tasks:
                    await self._mark_retry_enqueue_failed(task_id, state.updated_tasks[task_id].run_no)
                    await self.store.upsert_batch_item(
                        replace(
                            item,
                            status=TaskStatus.FAILED,
                            error_code="TASK_RETRY_ENQUEUE_FAILED",
                            error_message="task retry could not be scheduled",
                            updated_at=_now(),
                        )
                    )
                else:
                    await self.store.upsert_batch_item(item)
            await self.store.recompute_batch_counters(batch.batch_id)
            await self.store.update_batch(
                batch.batch_id,
                BatchTaskPatch(
                    status=BatchStatus.FAILED,
                    expansion_status=batch.expansion_status,
                    error_code="BATCH_RETRY_ENQUEUE_FAILED",
                    error_message="batch retry could not be scheduled",
                    increment_run_no=not state.batch_updated,
                ),
            )
        finally:
            for resource_id, owner_id, lifecycle_version in state.acquired:
                if owner_id == batch.batch_id or owner_id not in state.enqueued_task_ids:
                    await self.store.release_temp_resource_owner(resource_id, owner_id, lifecycle_version)
            for task_id, was_requested in state.cancel_markers.items():
                if task_id not in state.enqueued_task_ids:
                    self._restore_cancel_marker(task_id, was_requested)

    async def cancel_batch(self, batch_id: str) -> RapidBatchView:
        batch = await self._batch_or_raise(batch_id)
        if batch.status is BatchStatus.PENDING:
            status = BatchStatus.CANCELLED
        elif batch.status is BatchStatus.RUNNING:
            status = BatchStatus.CANCEL_REQUESTED
        else:
            return batch_view(batch)
        await self._cancel_batch_children(batch_id)
        updated = await self.store.update_batch(batch_id, BatchTaskPatch(status=status))
        if status is BatchStatus.CANCELLED and batch.source_temp_resource_id is not None:
            await self.store.release_temp_resource_owner(
                batch.source_temp_resource_id,
                batch_id,
                _legacy_lifecycle_version(batch.source_temp_resource_version),
            )
        if status is BatchStatus.CANCELLED:
            await self._delete_secret_ref(batch.source_secret_ref)
        return batch_view(updated)

    async def resume_pending_and_interrupted(self, *, started_at: datetime | None = None) -> tuple[str, ...]:
        return await resume_pending_and_interrupted(self, started_at=started_at)

    async def _resume_record(self, record) -> bool:
        owns_run = getattr(self.worker, "owns_run", None)
        if callable(owns_run) and owns_run(record.task_id, record.run_no):
            return False
        latest = await self.store.get_task(record.task_id)
        if latest != record:
            return False
        if getattr(self, "native_only", False) and (
            record.source_type != "provider_share_entry"
            or record.target_type != "115_normal"
            or str(getattr(record.route_mode, "value", record.route_mode)) != "native_only"
        ):
            return False
        if getattr(self, "native_only", False) and record.status is TaskStatus.CANCELLED and (record.upload_checkpoint_json or record.spool_path):
            await self.native_executor.release_task(record)
            return False
        if record.status is TaskStatus.CANCEL_REQUESTED:
            if getattr(self, "native_only", False):
                await self.native_executor.release_task(record)
            updated = await self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.CANCELLED))
            try:
                await self.store.append_attempt(
                    record.task_id,
                    TransferAttemptRecord(TransferMode.REJECT, phase="resume_cancelled", run_no=updated.run_no),
                )
            finally:
                await self._delete_secret_ref(record.source_secret_ref)
                if record.source_temp_resource_id is not None:
                    await self.store.release_temp_resource_owner(
                        record.source_temp_resource_id,
                        record.task_id,
                        _legacy_lifecycle_version(record.source_temp_resource_version),
                    )
            return False
        if record.status not in _RESUME:
            return False
        record = await self._restore_record_secret(record)
        if record is None:
            return False
        updated = record
        if record.status is not TaskStatus.PENDING:
            key = ("task_automatic_resume", f"{record.task_id}:{record.run_no + 1}")
            updated = await self.store.compare_and_update_task(
                record,
                TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True),
                kv_expected={key: None},
                kv_updates={key: {"previous_run": record.run_no, "run_no": record.run_no + 1}},
            )
        await self.store.append_attempt(record.task_id, TransferAttemptRecord(TransferMode.REJECT, phase="resume", run_no=updated.run_no))
        await self._enqueue(record.task_id)
        return True

    @creation_scope(require_legacy=True)
    async def _create_task(
        self,
        *,
        source_type: str,
        provider: str,
        source_identity: str,
        source_path: str,
        target_cid: str,
        target_type: TargetType,
        batch_id: str | None = None,
        source_share_id: str | None = None,
        source_password: str | None = None,
        owned_temp_resource_id: str | None = None,
        source_temp_resource_id: str | None = None,
        source_temp_resource_version: int | None = None,
        source_disposition: SourceDisposition | None = None,
        source_secret_ref: str | None = None,
        source_entry_ref: str | None = None,
        source_entry_path: str | None = None,
        route_snapshot: object | None = None,
    ) -> RapidSubmitReceipt:
        accepted_at = _now()
        task_id = f"netdisk-rapid-{uuid.uuid4().hex}"
        resource_id = source_temp_resource_id or owned_temp_resource_id
        if owned_temp_resource_id and source_temp_resource_id and owned_temp_resource_id != source_temp_resource_id:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource identity is inconsistent",
            )
        managed_resource = None
        if resource_id is not None:
            ownership_code = (
                "OPENLIST_MOVE_SOURCE_NOT_OWNED" if source_disposition is SourceDisposition.OWNED_TEMPORARY else "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
            )
            expected_type = "provider_saved_share" if source_disposition is SourceDisposition.OWNED_TEMPORARY else "openlist_storage"
            managed_resource = await self.store.get_temp_resource(resource_id)
            if managed_resource is None or managed_resource.resource_type != expected_type:
                raise NetdiskRapidError(ownership_code, "managed temporary resource was not found")
            if managed_resource.lifecycle_version != _legacy_lifecycle_version(source_temp_resource_version):
                raise NetdiskRapidError(ownership_code, "managed temporary resource lifecycle does not match")
            if managed_resource.expires_at <= accepted_at:
                raise NetdiskRapidError(ownership_code, "managed temporary resource lease has expired")
            mount_path = str(managed_resource.mount_path or "").rstrip("/")
            if not mount_path or not source_path.startswith(f"{mount_path}/"):
                raise NetdiskRapidError(ownership_code, "source path is outside its managed temporary resource")
        record = TransferTaskRecord(
            task_id=task_id,
            source_type=source_type,  # type: ignore[arg-type]
            provider=provider,
            source_identity=source_identity,
            source_path=source_path,
            target_type=target_type,
            target_cid=target_cid,
            transfer_mode=TransferMode.REJECT,
            material_mode=MaterialMode.REJECT,
            source_stage=SourceStage.NONE,
            status=TaskStatus.PENDING,
            created_at=accepted_at,
            updated_at=accepted_at,
            batch_id=batch_id,
            source_share_id=source_share_id,
            source_password=source_password,
            source_password_required=bool(str(source_password or "").strip()),
            owned_temp_resource_id=owned_temp_resource_id,
            source_disposition=source_disposition,
            source_temp_resource_id=resource_id,
            source_temp_resource_version=(managed_resource.lifecycle_version if managed_resource is not None else None),
            source_secret_ref=source_secret_ref,
            source_entry_ref=source_entry_ref,
            source_entry_path=source_entry_path,
            source_account_id=getattr(route_snapshot, "source_account_id", None),
            target_account_id=getattr(route_snapshot, "target_account_id", None),
            route_mode=getattr(route_snapshot, "route_mode", None),
            route_revision=getattr(route_snapshot, "route_revision", None),
            source_credential_revision=getattr(route_snapshot, "source_credential_revision", None),
            target_credential_revision=getattr(route_snapshot, "target_credential_revision", None),
        )
        try:
            if managed_resource is not None:
                await self.store.acquire_temp_resource(
                    managed_resource.resource_id,
                    task_id,
                    managed_resource.expires_at,
                    managed_resource.lifecycle_version,
                )
            await self.store.create_task(record)
            await self._record_legacy_creation(accepted_at)
            await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="submit", run_no=record.run_no))
            await self._enqueue(task_id)
        except BaseException as original_error:
            await self._compensate_failed_task_submission(record, original_error)
            raise
        return RapidSubmitReceipt(task_id, "task", "pending", accepted_at)

    async def _task_or_raise(self, task_id: str) -> TransferTaskRecord:
        record = await self.store.get_task(task_id)
        if record is None:
            raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}")
        return record

    async def _batch_or_raise(self, batch_id: str) -> BatchTaskRecord:
        record = await self.store.get_batch(batch_id)
        if record is None:
            raise NetdiskRapidError("BATCH_NOT_FOUND", f"batch not found: {batch_id}")
        return record

    async def _acquire_retry_owner(
        self,
        resource_id: str | None,
        owner_id: str,
        source_temp_resource_version: int | None,
        *,
        native_task: TransferTaskRecord | None = None,
    ) -> tuple[str, int] | None:
        if resource_id is None:
            return None
        resource = await self.store.get_temp_resource(resource_id)
        expected_version = _legacy_lifecycle_version(source_temp_resource_version)
        if (
            native_task is not None
            and native_task.source_type == "provider_share_entry"
            and native_task.task_id == owner_id
            and native_task.source_temp_resource_id == resource_id
            and bool(native_task.source_account_id)
            and expected_version > 0
            and resource is not None
            and resource.lifecycle_version == expected_version
            and resource.cleanup_status == "done"
            and resource.resource_type == "provider_saved_share"
            and resource.provider == connection_provider_id(native_task.provider)
            and resource.account_id == native_task.source_account_id
            and resource.credential_revision == native_task.source_credential_revision
        ):
            # An explicit retry can restage an owned, deleted native source;
            # never reclaim its old file or bypass an outstanding cleanup.
            return None
        now = _now()
        if resource is None or resource.lifecycle_version != expected_version or resource.cleanup_status != "pending" or resource.expires_at <= now:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource is unavailable for retry",
            )
        await self.store.acquire_temp_resource(resource_id, owner_id, resource.expires_at, expected_version)
        return resource_id, expected_version

    async def _mark_retry_enqueue_failed(self, task_id: str, run_no: int) -> None:
        if not await self._commit_retry_failure(task_id, run_no):
            return
        await self.store.append_attempt(
            task_id,
            TransferAttemptRecord(
                TransferMode.REJECT,
                "TASK_RETRY_ENQUEUE_FAILED",
                "task retry could not be scheduled",
                phase="retry_enqueue_failed",
                run_no=run_no,
            ),
        )

    async def _compensate_failed_task_submission(
        self,
        record: TransferTaskRecord,
        original_error: BaseException,
    ) -> None:
        try:
            persisted = await self.store.get_task(record.task_id)
            if persisted is not None:
                if record.batch_id is not None:
                    await self.store.delete_task(record.task_id)
                else:
                    await self.store.update_task(
                        record.task_id,
                        TransferTaskPatch(
                            status=TaskStatus.FAILED,
                            error_code="TASK_SUBMIT_FAILED",
                            error_message="task could not be scheduled",
                        ),
                    )
        except BaseException as compensation_error:
            original_error.add_note(f"task registration compensation also failed: {type(compensation_error).__name__}")
        if record.source_temp_resource_id is None:
            return
        try:
            await self.store.release_temp_resource_owner(
                record.source_temp_resource_id,
                record.task_id,
                _legacy_lifecycle_version(record.source_temp_resource_version),
            )
        except BaseException as compensation_error:
            original_error.add_note(f"task registration compensation also failed: {type(compensation_error).__name__}")

    async def _enqueue(self, task_id: str) -> None:
        if self.worker is not None and hasattr(self.worker, "enqueue_task"):
            await self.worker.enqueue_task(task_id)

    async def _delete_secret_ref(self, secret_ref: str | None) -> None:
        if secret_ref is None:
            return
        if self.task_secret_service is None:
            raise NetdiskRapidError("TASK_SECRET_UNAVAILABLE", "task secret service is unavailable")
        await self.task_secret_service.delete(secret_ref)

    async def _iter_all_tasks(self, *, status: str | None = None, page_size: int = 500) -> AsyncIterator[TransferTaskRecord]:
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            rows, next_cursor = await self.store.list_tasks(limit=page_size, cursor=cursor, status=status)
            for record in rows:
                yield record
            if not next_cursor or next_cursor in seen_cursors:
                return
            seen_cursors.add(next_cursor)
            cursor = next_cursor

    def _request_cancel(self, task_id: str) -> None:
        if self.worker is not None and hasattr(self.worker, "request_cancel"):
            self.worker.request_cancel(task_id)

    def _clear_cancel(self, task_id: str) -> None:
        if self.worker is not None and hasattr(self.worker, "clear_cancel"):
            self.worker.clear_cancel(task_id)

    def _cancel_marker_requested(self, task_id: str) -> bool:
        return self.worker is not None and hasattr(self.worker, "is_cancel_requested") and self.worker.is_cancel_requested(task_id) is True

    def _restore_cancel_marker(self, task_id: str, was_requested: bool) -> None:
        if was_requested:
            self._request_cancel(task_id)

    @creation_scope(require_legacy=False)
    async def create_batch_child_task(
        self,
        *,
        batch_id: str,
        source_identity: str,
        source_path: str,
        target_cid: str,
        target_type: TargetType,
        provider: str = "openlist",
        source_disposition: SourceDisposition | None = None,
        source_temp_resource_id: str | None = None,
        source_temp_resource_version: int | None = None,
        source_share_id: str | None = None,
        source_entry_ref: str | None = None,
        source_entry_path: str | None = None,
    ) -> RapidSubmitReceipt:
        batch = await self.store.get_batch(batch_id)
        if batch is None:
            if any(value is not None for value in (source_share_id, source_entry_ref, source_entry_path)):
                raise KeyError(batch_id)
            self._require_legacy_creation(self._current_creation_allows_legacy())
            return await self._create_legacy_batch_child(locals())
        existing = await self._find_existing_batch_task(batch_id, source_identity, target_type, target_cid)
        if existing is not None:
            if existing.status is TaskStatus.PENDING:
                await self._enqueue(existing.task_id)
            return RapidSubmitReceipt(existing.task_id, "task", "pending", existing.created_at)
        if batch.source_type == "provider_share_directory":
            return await self._create_native_batch_child(
                batch=batch,
                source_identity=source_identity,
                source_path=source_path,
                target_cid=target_cid,
                target_type=target_type,
                source_share_id=source_share_id,
                source_entry_ref=source_entry_ref,
                source_entry_path=source_entry_path,
            )
        self._require_legacy_creation(self._current_creation_allows_legacy())
        return await self._create_task(
            source_type="openlist_path",
            provider=provider,
            source_identity=source_identity,
            source_path=source_path,
            target_cid=target_cid,
            target_type=target_type,
            batch_id=batch_id,
            source_disposition=source_disposition,
            source_temp_resource_id=source_temp_resource_id,
            source_temp_resource_version=source_temp_resource_version,
        )

    async def _find_existing_batch_task(
        self,
        batch_id: str,
        source_identity: str,
        target_type: TargetType,
        target_cid: str,
    ) -> TransferTaskRecord | None:
        return await self.store.find_batch_task(batch_id=batch_id, source_identity=source_identity, target_type=target_type, target_cid=target_cid)

    async def _cancel_batch_children(self, batch_id: str) -> None:
        async for record in self._iter_all_tasks():
            if record.batch_id != batch_id:
                continue
            if record.status is TaskStatus.PENDING:
                updated = await self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.CANCELLED))
                await self.store.append_attempt(record.task_id, TransferAttemptRecord(TransferMode.REJECT, phase="cancel_batch", run_no=updated.run_no))
                self._request_cancel(record.task_id)
                await self._delete_secret_ref(record.source_secret_ref)
                if record.source_temp_resource_id is not None:
                    await self.store.release_temp_resource_owner(
                        record.source_temp_resource_id,
                        record.task_id,
                        _legacy_lifecycle_version(record.source_temp_resource_version),
                    )
            elif record.status in _RUNNING:
                updated = await self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.CANCEL_REQUESTED))
                await self.store.append_attempt(record.task_id, TransferAttemptRecord(TransferMode.REJECT, phase="cancel_batch", run_no=updated.run_no))
                self._request_cancel(record.task_id)
        if hasattr(self.store, "list_batch_items"):
            for item in await self.store.list_batch_items(batch_id):
                if item.status is TaskStatus.PENDING:
                    status = TaskStatus.CANCELLED
                elif item.status in _RUNNING:
                    status = TaskStatus.CANCEL_REQUESTED
                else:
                    continue
                await self.store.upsert_batch_item(
                    BatchItemRecord(
                        item.batch_id,
                        item.source_identity,
                        item.target_type,
                        item.target_cid,
                        item.source_path,
                        status,
                        item.created_at,
                        _now(),
                        task_id=item.task_id,
                        size=item.size,
                        error_code=item.error_code,
                        error_message=item.error_message,
                    )
                )


def _now() -> datetime:
    return datetime.now(UTC)


def _task_secret_expiry() -> datetime:
    return _now().replace(microsecond=0) + timedelta(minutes=30)


def _legacy_lifecycle_version(value: int | None) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_NOT_OWNED", "managed resource lifecycle version is invalid")
    return value


def _identity(prefix: str, raw: str) -> str:
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"
