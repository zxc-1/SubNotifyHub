from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime

from services.netdisk_rapid.models import BatchExpansionStatus, BatchItemRecord, BatchStatus, BatchTaskRecord, TaskStatus, TransferTaskRecord

RUNNING_TASK_STATUSES = {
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
TERMINAL_TASK_STATUSES = {TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.SKIPPED, TaskStatus.CANCELLED, TaskStatus.CLEANED}
_NONTERMINAL_TASK_STATUSES = {TaskStatus.PENDING, TaskStatus.AWAITING_CONFIRMATION, *RUNNING_TASK_STATUSES}


def batch_item_key(item: BatchItemRecord) -> tuple[str, str, str, str]:
    return item.batch_id, item.source_identity, item.target_type, item.target_cid


def sync_batch_item(item: BatchItemRecord, task: TransferTaskRecord) -> BatchItemRecord:
    return replace(item, status=task.status, error_code=task.error_code, error_message=task.error_message, updated_at=task.updated_at)


def prepare_batch_item(record: BatchItemRecord, current: BatchItemRecord | None, task: TransferTaskRecord | None) -> BatchItemRecord:
    if current is not None:
        return replace(record, created_at=current.created_at)
    # A queued child can finish before its first batch item is registered.
    if record.status is TaskStatus.PENDING and task is not None and task.batch_id == record.batch_id:
        return sync_batch_item(record, task)
    return record


def summarize_batch(batch: BatchTaskRecord, items: Sequence[BatchItemRecord], *, include_status: bool = True) -> BatchTaskRecord:
    skipped = sum(item.status is TaskStatus.SKIPPED for item in items)
    return replace(
        batch,
        status=_batch_status(batch, items) if include_status else batch.status,
        discovered_count=len(items),
        runnable_count=len(items) - skipped,
        success_count=sum(item.status is TaskStatus.SUCCESS for item in items),
        failed_count=sum(item.status is TaskStatus.FAILED for item in items),
        skipped_count=skipped,
        running_count=sum(item.status in RUNNING_TASK_STATUSES for item in items),
        cancelled_count=sum(item.status is TaskStatus.CANCELLED for item in items),
        total_bytes=sum(_size(item.size) for item in items),
        processed_bytes=sum(_size(item.size) for item in items if item.status in TERMINAL_TASK_STATUSES),
        updated_at=datetime.now(UTC),
    )


def _batch_status(batch: BatchTaskRecord, items: Sequence[BatchItemRecord]) -> BatchStatus:
    statuses = {item.status for item in items}
    if batch.status is BatchStatus.CANCELLED:
        return BatchStatus.CANCELLED
    if batch.status is BatchStatus.CANCEL_REQUESTED:
        return BatchStatus.CANCEL_REQUESTED if statuses & _NONTERMINAL_TASK_STATUSES else BatchStatus.CANCELLED
    if batch.expansion_status is BatchExpansionStatus.FAILED:
        return BatchStatus.FAILED
    if batch.expansion_status is BatchExpansionStatus.PENDING:
        return batch.status
    if batch.expansion_status is BatchExpansionStatus.RUNNING or (batch.total_count is not None and len(items) < batch.total_count):
        return BatchStatus.RUNNING
    if not statuses:
        return BatchStatus.FAILED
    if statuses & _NONTERMINAL_TASK_STATUSES:
        return BatchStatus.RUNNING
    if statuses == {TaskStatus.SUCCESS}:
        return BatchStatus.SUCCESS
    if statuses == {TaskStatus.CANCELLED}:
        return BatchStatus.CANCELLED
    if TaskStatus.SUCCESS in statuses or statuses == {TaskStatus.SKIPPED}:
        return BatchStatus.PARTIAL_SUCCESS
    return BatchStatus.FAILED


def _size(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
