from __future__ import annotations

from services.netdisk_rapid.models import (
    BatchTaskRecord,
    MaterialMode,
    RapidAttemptView,
    RapidBatchView,
    RapidTaskView,
    SourceStage,
    TargetResultView,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskRecord,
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


__all__ = ["attempt_view", "batch_view", "batch_view_with_items", "task_view"]
