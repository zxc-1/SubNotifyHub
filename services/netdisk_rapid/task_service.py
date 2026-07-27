from __future__ import annotations

import hashlib
import posixpath
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import AsyncIterator, Literal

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
    TargetResultView,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.options import RapidBatchOptions, RapidGlobalOptions, build_effective_batch_options
from services.netdisk_rapid.provider_registry import require_dynamic_openlist_provider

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


class NetdiskRapidTaskService:
    def __init__(self, *, store, worker=None, global_options: RapidGlobalOptions | None = None, batch_worker=None) -> None:
        self.store = store
        self.worker = worker
        self.batch_worker = batch_worker
        self.global_options = global_options or RapidGlobalOptions()

    async def submit_share(
        self,
        *,
        raw_url: str,
        password: str | None,
        target_cid: str,
        target_type: TargetType,
    ) -> RapidSubmitReceipt:
        return await self._create_task(
            source_type="share_url",
            provider="unknown",
            source_identity=_identity("share", raw_url),
            source_path=raw_url,
            target_cid=target_cid,
            target_type=target_type,
            source_password=password,
        )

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
        if self.batch_worker is not None and hasattr(self.batch_worker, "enqueue_batch"):
            await self.batch_worker.enqueue_batch(batch_id)
        return RapidBatchSubmitReceipt(batch_id, "batch", "pending", "pending", None, 0, accepted_at)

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
    ) -> RapidBatchSubmitReceipt:
        if not targets:
            raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "multi-target submit needs at least one target")
        seen_targets: set[tuple[str, str]] = set()
        for target_type, target_cid in targets:
            key = (str(target_type), str(target_cid))
            if key in seen_targets:
                raise NetdiskRapidError("RAPID_TARGET_DUPLICATED", f"duplicated target: {target_type}:{target_cid}")
            seen_targets.add(key)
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

    async def list_task_page(self, *, limit: int, cursor: str | None = None, status: str | None = None) -> tuple[tuple[RapidTaskView, ...], str | None]:
        rows, next_cursor = await self.store.list_tasks(limit=limit, cursor=cursor, status=status)
        return tuple(task_view(record) for record in rows), next_cursor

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
        try:
            await self.store.delete_task(task_id)
        except KeyError as exc:
            raise NetdiskRapidError("TASK_NOT_FOUND", f"task not found: {task_id}") from exc
        self._clear_cancel(task_id)
        return task_id

    async def retry_task(self, task_id: str) -> RapidSubmitReceipt:
        record = await self._task_or_raise(task_id)
        if record.status is TaskStatus.SUCCESS:
            raise NetdiskRapidError("TASK_RETRY_NOT_ALLOWED", "successful task cannot be retried")
        if record.status in _RUNNING or record.status is TaskStatus.PENDING:
            raise NetdiskRapidError("TASK_ALREADY_RUNNING", "task is already running")
        if record.status not in _RETRYABLE:
            raise NetdiskRapidError("TASK_RETRY_NOT_ALLOWED", f"task status is not retryable: {record.status.value}")
        cancel_marker = self._cancel_marker_requested(task_id)
        self._clear_cancel(task_id)
        acquired = None
        updated = None
        try:
            acquired = await self._acquire_retry_owner(
                record.source_temp_resource_id,
                task_id,
                record.source_temp_resource_version,
            )
            updated = await self.store.update_task(
                task_id,
                TransferTaskPatch(
                    status=TaskStatus.PENDING,
                    error_code=None,
                    error_message=None,
                    increment_run_no=True,
                    openlist_transfer_retry_requested=record.openlist_transfer_task_id is not None,
                ),
            )
            await self.store.append_attempt(task_id, TransferAttemptRecord(TransferMode.REJECT, phase="retry", run_no=updated.run_no))
            await self._enqueue(task_id)
        except BaseException:
            try:
                if updated is not None:
                    await self._mark_retry_enqueue_failed(task_id, updated.run_no)
            finally:
                if acquired is not None:
                    await self.store.release_temp_resource_owner(acquired[0], task_id, acquired[1])
                self._restore_cancel_marker(task_id, cancel_marker)
            raise
        return RapidSubmitReceipt(task_id, "task", "pending", updated.updated_at)

    async def cancel_task(self, task_id: str) -> RapidTaskView:
        record = await self._task_or_raise(task_id)
        if record.status is TaskStatus.PENDING or record.status is TaskStatus.AWAITING_CONFIRMATION:
            updated = await self.store.update_task(
                task_id,
                TransferTaskPatch(status=TaskStatus.CANCELLED, pending_reason=None, pending_name=None),
            )
            self._request_cancel(task_id)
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

    async def confirm_task(self, task_id: str) -> RapidSubmitReceipt:
        """恢复历史版本遗留的待确认任务。"""
        record = await self._task_or_raise(task_id)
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

    async def retry_batch(self, batch_id: str) -> RapidBatchView:
        batch = await self._batch_or_raise(batch_id)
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
                if current_task is not None and current_task.source_temp_resource_id is not None:
                    owner_bindings.append(
                        (
                            current_task.source_temp_resource_id,
                            item.task_id,
                            _legacy_lifecycle_version(current_task.source_temp_resource_version),
                        )
                    )
            acquired = await self._acquire_batch_retry_owners(owner_bindings)
        except BaseException:
            for task_id, was_requested in cancel_markers.items():
                self._restore_cancel_marker(task_id, was_requested)
            raise
        return _BatchRetryState(retryable_items, current_tasks, acquired, cancel_markers)

    async def _acquire_batch_retry_owners(self, owner_bindings: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
        acquired: list[tuple[str, str, int]] = []
        try:
            for resource_id, owner_id, lifecycle_version in owner_bindings:
                await self._acquire_retry_owner(resource_id, owner_id, lifecycle_version)
                acquired.append((resource_id, owner_id, lifecycle_version))
        except BaseException:
            for resource_id, owner_id, lifecycle_version in acquired:
                await self.store.release_temp_resource_owner(resource_id, owner_id, lifecycle_version)
            raise
        return acquired

    async def _enqueue_batch_retry(self, batch: BatchTaskRecord, state: _BatchRetryState) -> BatchTaskRecord:
        reset_items = await self.store.reset_retryable_batch_children(batch.batch_id)
        for item in reset_items:
            if not item.task_id:
                continue
            current_task = state.current_tasks.get(item.task_id)
            task = await self.store.update_task(
                item.task_id,
                TransferTaskPatch(
                    status=TaskStatus.PENDING,
                    error_code=None,
                    error_message=None,
                    increment_run_no=True,
                    openlist_transfer_retry_requested=bool(current_task and current_task.openlist_transfer_task_id),
                ),
            )
            state.updated_tasks[item.task_id] = task
            await self.store.append_attempt(
                item.task_id,
                TransferAttemptRecord(TransferMode.REJECT, phase="retry_batch", run_no=task.run_no),
            )
            await self._enqueue(item.task_id)
            state.enqueued_task_ids.add(item.task_id)
        updated = await self.store.update_batch(
            batch.batch_id,
            BatchTaskPatch(
                status=BatchStatus.PENDING,
                expansion_status=BatchExpansionStatus.PENDING,
                error_code=None,
                error_message=None,
                increment_run_no=True,
            ),
        )
        state.batch_updated = True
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
        return batch_view(updated)

    async def resume_pending_and_interrupted(self) -> tuple[str, ...]:
        resumed: list[str] = []
        async for record in self._iter_all_tasks():
            if record.status is TaskStatus.CANCEL_REQUESTED:
                updated = await self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.CANCELLED))
                try:
                    await self.store.append_attempt(
                        record.task_id,
                        TransferAttemptRecord(TransferMode.REJECT, phase="resume_cancelled", run_no=updated.run_no),
                    )
                finally:
                    if record.source_temp_resource_id is not None:
                        await self.store.release_temp_resource_owner(
                            record.source_temp_resource_id,
                            record.task_id,
                            _legacy_lifecycle_version(record.source_temp_resource_version),
                        )
                continue
            if record.status not in _RESUME:
                continue
            if record.source_password_required and not record.source_password:
                updated = await self.store.update_task(
                    record.task_id,
                    TransferTaskPatch(
                        status=TaskStatus.FAILED,
                        error_code="TASK_SECRET_UNAVAILABLE_AFTER_RESTART",
                        error_message="task secret is unavailable after restart; resubmit the task",
                    ),
                )
                try:
                    await self.store.append_attempt(
                        record.task_id,
                        TransferAttemptRecord(TransferMode.REJECT, phase="resume_failed", run_no=updated.run_no),
                    )
                finally:
                    if record.source_temp_resource_id is not None:
                        await self.store.release_temp_resource_owner(
                            record.source_temp_resource_id,
                            record.task_id,
                            _legacy_lifecycle_version(record.source_temp_resource_version),
                        )
                continue
            updated = record
            if record.status is not TaskStatus.PENDING:
                updated = await self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.PENDING, increment_run_no=True))
            await self.store.append_attempt(record.task_id, TransferAttemptRecord(TransferMode.REJECT, phase="resume", run_no=updated.run_no))
            await self._enqueue(record.task_id)
            resumed.append(record.task_id)
        return tuple(resumed)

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
    ) -> tuple[str, int] | None:
        if resource_id is None:
            return None
        resource = await self.store.get_temp_resource(resource_id)
        expected_version = _legacy_lifecycle_version(source_temp_resource_version)
        now = _now()
        if resource is None or resource.lifecycle_version != expected_version or resource.cleanup_status != "pending" or resource.expires_at <= now:
            raise NetdiskRapidError(
                "OPENLIST_TRANSFER_SOURCE_NOT_OWNED",
                "managed temporary resource is unavailable for retry",
            )
        await self.store.acquire_temp_resource(resource_id, owner_id, resource.expires_at, expected_version)
        return resource_id, expected_version

    async def _mark_retry_enqueue_failed(self, task_id: str, run_no: int) -> None:
        await self.store.update_task(
            task_id,
            TransferTaskPatch(
                status=TaskStatus.FAILED,
                error_code="TASK_RETRY_ENQUEUE_FAILED",
                error_message="task retry could not be scheduled",
            ),
        )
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
    ) -> RapidSubmitReceipt:
        existing = await self._find_existing_batch_task(batch_id, source_identity, target_type, target_cid)
        if existing is not None:
            if existing.status is TaskStatus.PENDING:
                await self._enqueue(existing.task_id)
            return RapidSubmitReceipt(existing.task_id, "task", "pending", existing.created_at)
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
        async for record in self._iter_all_tasks():
            if (
                record.batch_id == batch_id
                and record.source_identity == source_identity
                and record.target_type == target_type
                and record.target_cid == target_cid
            ):
                return record
        return None

    async def _cancel_batch_children(self, batch_id: str) -> None:
        async for record in self._iter_all_tasks():
            if record.batch_id != batch_id:
                continue
            if record.status is TaskStatus.PENDING:
                updated = await self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.CANCELLED))
                await self.store.append_attempt(record.task_id, TransferAttemptRecord(TransferMode.REJECT, phase="cancel_batch", run_no=updated.run_no))
                self._request_cancel(record.task_id)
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


def task_view(record: TransferTaskRecord) -> RapidTaskView:
    return RapidTaskView(
        task_id=record.task_id,
        batch_id=record.batch_id,
        parent_task_id=record.parent_task_id,
        source_type=record.source_type,
        provider=record.provider,
        source_identity=record.source_identity,
        source_path=record.source_path,
        target_type=record.target_type,
        target_cid=record.target_cid,
        status=record.status.value,
        transfer_mode=None if record.transfer_mode is TransferMode.REJECT and record.status is TaskStatus.PENDING else record.transfer_mode.value,
        material_mode=None if record.material_mode is MaterialMode.REJECT and record.status is TaskStatus.PENDING else record.material_mode.value,
        source_stage=None if record.source_stage is SourceStage.NONE else record.source_stage.value,
        progress_bytes=record.progress_bytes,
        total_bytes=record.total_bytes,
        error_code=record.error_code,
        error_message=record.error_message,
        created_at=record.created_at,
        updated_at=record.updated_at,
        pending_reason=record.pending_reason,
        pending_name=record.pending_name,
    )


def attempt_view(record: TransferAttemptRecord) -> RapidAttemptView:
    return RapidAttemptView(
        transfer_mode=record.transfer_mode.value,
        phase=record.phase,
        material_mode=record.material_mode.value,
        source_stage=record.source_stage.value,
        reason=record.reason,
        error_code=record.error_code,
        error_message=record.error_message,
        run_no=record.run_no,
        created_at=record.created_at,
    )


async def batch_view_with_items(record: BatchTaskRecord, store) -> RapidBatchView:
    target_results: dict[str, TargetResultView] = {}
    if hasattr(store, "list_batch_items"):
        for item in await store.list_batch_items(record.batch_id):
            target_results[f"{item.target_type}:{item.target_cid}"] = TargetResultView(
                target_type=item.target_type,
                target_cid=item.target_cid,
                status=item.status.value,
                task_id=item.task_id,
                error_code=item.error_code,
                error_message=item.error_message,
            )
    return batch_view(record, target_results=target_results or None)


def batch_view(record: BatchTaskRecord, *, target_results: dict[str, TargetResultView] | None = None) -> RapidBatchView:
    return RapidBatchView(
        batch_id=record.batch_id,
        status=record.status.value,
        expansion_status=record.expansion_status.value,  # type: ignore[arg-type]
        total_count=record.total_count,
        discovered_count=record.discovered_count,
        runnable_count=record.runnable_count,
        success_count=record.success_count,
        failed_count=record.failed_count,
        skipped_count=record.skipped_count,
        running_count=record.running_count,
        cancelled_count=record.cancelled_count,
        total_bytes=record.total_bytes,
        processed_bytes=record.processed_bytes,
        created_at=record.created_at,
        updated_at=record.updated_at,
        target_results=target_results,
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _legacy_lifecycle_version(value: int | None) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_NOT_OWNED", "managed resource lifecycle version is invalid")
    return value


def _identity(prefix: str, raw: str) -> str:
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}:{digest}"
