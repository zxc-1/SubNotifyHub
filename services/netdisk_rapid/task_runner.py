from __future__ import annotations

from dataclasses import replace
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import TransferUsecaseResult
from services.netdisk_rapid.models import (
    BatchItemRecord,
    MaterialMode,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.sanitization import redact_sensitive_text

_RUNNING_START_STATUS = {
    "provider_share_entry": TaskStatus.PROBING_NATIVE,
    "share_url": TaskStatus.DETECTING,
    "openlist_path": TaskStatus.RESOLVING_OPENLIST,
    "openlist_share": TaskStatus.RESOLVING_OPENLIST,
    "dynamic_share": TaskStatus.RESOLVING_OPENLIST,
}
_RUNNABLE_STATUS = {TaskStatus.PENDING}
_PROGRESS_BLOCKED_STATUS = {
    TaskStatus.AWAITING_CONFIRMATION,
    TaskStatus.CANCEL_REQUESTED,
    TaskStatus.SUCCESS,
    TaskStatus.FAILED,
    TaskStatus.SKIPPED,
    TaskStatus.CANCELLED,
    TaskStatus.CLEANED,
}


class NetdiskRapidTaskRunner:
    """Execute one persisted task through the unified OpenList ingest graph."""

    def __init__(self, *, store, ingest_executor: Any) -> None:
        self.store = store
        self.ingest_executor = ingest_executor

    async def run_task(self, task_id: str, context: Any) -> None:
        record = await maybe_await(self.store.get_task(task_id))
        if record is None:
            return
        if record.status is TaskStatus.CANCEL_REQUESTED or self._cancel_requested(context):
            await self._cancel(record)
            return
        if record.status not in _RUNNABLE_STATUS:
            return
        current = await maybe_await(
            self.store.update_task(
                task_id,
                TransferTaskPatch(
                    status=_RUNNING_START_STATUS.get(record.source_type, TaskStatus.RESOLVING_OPENLIST),
                    error_code=None,
                    error_message=None,
                ),
            )
        )
        try:
            result = await self._execute(current, context)
            for attempt in result.attempts:
                await maybe_await(self.store.append_attempt(task_id, replace(attempt, run_no=current.run_no)))
            if self._cancel_requested(context):
                await self._cancel(current, result=result)
                return
            updated = await maybe_await(self.store.update_task(task_id, self._patch_from_result(result)))
            await self._sync_batch_child(updated)
        except NetdiskRapidError as exc:
            await self._fail(current, exc.code, exc.message)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            await self._fail(current, "NETDISK_RAPID_TASK_FAILED", redact_sensitive_text(exc))
        except Exception as exc:
            await self._fail(current, "NETDISK_RAPID_TASK_FAILED", redact_sensitive_text(exc))

    async def _execute(self, record: TransferTaskRecord, context: Any) -> TransferUsecaseResult:
        progress_sink = self._task_progress_sink(record.task_id)
        return await maybe_await(
            self.ingest_executor.execute(
                record,
                progress_sink=progress_sink,
                cancel_requested=lambda: self._cancel_requested(context),
            )
        )

    def _task_progress_sink(self, task_id: str):
        async def _report(status: TaskStatus, done: int, total: int) -> None:
            latest = await maybe_await(self.store.get_task(task_id))
            if latest is None or latest.status in _PROGRESS_BLOCKED_STATUS:
                return
            normalized_total = _non_negative_int(total)
            normalized_done = _non_negative_int(done)
            if latest.status is status:
                normalized_total = max(normalized_total, _non_negative_int(latest.total_bytes))
                normalized_done = max(normalized_done, _non_negative_int(latest.progress_bytes))
            if normalized_total > 0:
                normalized_done = min(normalized_done, normalized_total)
            if latest.status is status and latest.progress_bytes == normalized_done and latest.total_bytes == normalized_total:
                return
            await maybe_await(
                self.store.update_task(
                    task_id,
                    TransferTaskPatch(
                        status=status,
                        progress_bytes=normalized_done,
                        total_bytes=normalized_total,
                    ),
                )
            )

        return _report

    def _patch_from_result(self, result: TransferUsecaseResult) -> TransferTaskPatch:
        material_mode, source_stage = self._result_modes(result)
        return TransferTaskPatch(
            status=TaskStatus.SUCCESS if result.success else TaskStatus.FAILED,
            transfer_mode=result.transfer_mode,
            material_mode=material_mode,
            source_stage=source_stage,
            error_code=None if result.success else result.error_code,
            error_message=None if result.success else result.error_message,
        )

    def _result_modes(self, result: TransferUsecaseResult) -> tuple[MaterialMode, SourceStage]:
        for attempt in reversed(result.attempts):
            if attempt.material_mode is not MaterialMode.REJECT or attempt.source_stage is not SourceStage.NONE:
                return attempt.material_mode, attempt.source_stage
        return MaterialMode.REJECT, SourceStage.NONE

    async def _fail(self, record: TransferTaskRecord, code: str, message: str) -> None:
        sanitized = redact_sensitive_text(message)
        await maybe_await(
            self.store.append_attempt(
                record.task_id,
                TransferAttemptRecord(TransferMode.REJECT, code, sanitized, phase="target_rapid_init", run_no=record.run_no),
            )
        )
        updated = await maybe_await(
            self.store.update_task(
                record.task_id,
                TransferTaskPatch(
                    status=TaskStatus.FAILED,
                    transfer_mode=TransferMode.REJECT,
                    material_mode=MaterialMode.REJECT,
                    source_stage=SourceStage.NONE,
                    error_code=code,
                    error_message=sanitized,
                ),
            )
        )
        await self._sync_batch_child(updated)
        await self._release_task(record)

    async def _cancel(self, record: TransferTaskRecord, *, result: TransferUsecaseResult | None = None) -> None:
        # When a task physically succeeded on 115 just as cancellation arrived, keep the
        # externally visible status CANCELLED but preserve the real transfer_mode plus a marker,
        # so the discarded success stays observable in the attempt log (L2).
        if result is not None and result.success:
            cancel_attempt = TransferAttemptRecord(result.transfer_mode, phase="cancel", reason="cancelled_after_success", run_no=record.run_no)
        else:
            cancel_attempt = TransferAttemptRecord(TransferMode.REJECT, phase="cancel", run_no=record.run_no)
        await maybe_await(self.store.append_attempt(record.task_id, cancel_attempt))
        updated = await maybe_await(self.store.update_task(record.task_id, TransferTaskPatch(status=TaskStatus.CANCELLED)))
        await self._sync_batch_child(updated)
        await self._release_task(record)

    async def _release_task(self, record: TransferTaskRecord) -> None:
        release_task = getattr(self.ingest_executor, "release_task", None)
        if release_task is not None:
            await maybe_await(release_task(record))

    async def _sync_batch_child(self, record: TransferTaskRecord) -> None:
        if not record.batch_id or not hasattr(self.store, "list_batch_items") or not hasattr(self.store, "upsert_batch_item"):
            return
        for item in await maybe_await(self.store.list_batch_items(record.batch_id)):
            if item.task_id != record.task_id:
                continue
            await maybe_await(
                self.store.upsert_batch_item(
                    BatchItemRecord(
                        item.batch_id,
                        item.source_identity,
                        item.target_type,
                        item.target_cid,
                        item.source_path,
                        record.status,
                        item.created_at,
                        record.updated_at,
                        task_id=item.task_id,
                        size=item.size,
                        error_code=record.error_code,
                        error_message=record.error_message,
                    )
                )
            )
            break
        if hasattr(self.store, "recompute_batch_counters"):
            await maybe_await(self.store.recompute_batch_counters(record.batch_id))
        await self._recompute_batch_status(record.batch_id)

    async def _recompute_batch_status(self, batch_id: str) -> None:
        if not hasattr(self.store, "list_batch_items") or not hasattr(self.store, "update_batch"):
            return
        items = await maybe_await(self.store.list_batch_items(batch_id))
        if not items:
            return
        statuses = {item.status for item in items}
        nonterminal = {
            TaskStatus.PENDING,
            TaskStatus.DETECTING,
            TaskStatus.PROBING_NATIVE,
            TaskStatus.RECEIVING,
            TaskStatus.RESOLVING_OPENLIST,
            TaskStatus.PREFLIGHTING,
            TaskStatus.HASHING,
            TaskStatus.RAPIDING,
            TaskStatus.UPLOADING,
            TaskStatus.MOVING,
            TaskStatus.CANCEL_REQUESTED,
            TaskStatus.CLEANING,
            # 待确认子任务视为未终结：批量保持 RUNNING，等用户确认后再继续。
            TaskStatus.AWAITING_CONFIRMATION,
        }
        from services.netdisk_rapid.models import BatchStatus, BatchTaskPatch

        if statuses & nonterminal:
            status = BatchStatus.RUNNING
        elif statuses <= {TaskStatus.SUCCESS}:
            status = BatchStatus.SUCCESS
        elif statuses <= {TaskStatus.CANCELLED}:
            status = BatchStatus.CANCELLED
        elif TaskStatus.SUCCESS in statuses:
            status = BatchStatus.PARTIAL_SUCCESS
        else:
            status = BatchStatus.FAILED
        await maybe_await(self.store.update_batch(batch_id, BatchTaskPatch(status=status)))

    def _cancel_requested(self, context: Any) -> bool:
        checker = getattr(context, "cancel_requested", None)
        return callable(checker) and checker() is True


def _non_negative_int(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
