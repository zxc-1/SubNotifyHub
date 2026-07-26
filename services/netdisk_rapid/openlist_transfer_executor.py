from __future__ import annotations

import asyncio
import math
import posixpath
from collections.abc import Callable
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.execution import StageProgressSink, TransferUsecaseResult
from services.netdisk_rapid.models import (
    MaterialMode,
    OpenListTransferOperation,
    SourceDisposition,
    SourceStage,
    TaskStatus,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.openlist_transfer_client import OpenListTransferTask
from services.netdisk_rapid.sanitization import redact_sensitive_text

_CANCELLED_STATES = {"canceled", "cancelled"}


class OpenListTransferExecutor:
    def __init__(
        self,
        *,
        store: Any,
        openlist_api: Any,
        target_resolver: Any,
        transfer_client: Any,
        poll_interval: float = 1.0,
    ) -> None:
        self._store = store
        self._openlist_api = openlist_api
        self._target_resolver = target_resolver
        self._transfer_client = transfer_client
        self._poll_interval = max(0.0, float(poll_interval))

    @staticmethod
    def operation_for(disposition: SourceDisposition) -> OpenListTransferOperation:
        if disposition is SourceDisposition.OWNED_TEMPORARY:
            return OpenListTransferOperation.MOVE
        if disposition in {SourceDisposition.TEMPORARY_READONLY_MOUNT, SourceDisposition.PERSISTENT_PATH}:
            return OpenListTransferOperation.COPY
        raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_INVALID", "OpenList source disposition is invalid")

    async def execute(
        self,
        record: TransferTaskRecord,
        resolved: Any,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        source = resolved.source
        if source.is_dir:
            raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_INVALID", "OpenList transfer source must be a file")
        operation = self.operation_for(resolved.disposition)
        if record.openlist_transfer_operation is not None and record.openlist_transfer_operation is not operation:
            raise NetdiskRapidError("OPENLIST_TRANSFER_STATE_INVALID", "persisted OpenList transfer operation conflicts with source disposition")

        task_id = record.openlist_transfer_task_id
        destination = record.openlist_transfer_target_path
        initial_task: OpenListTransferTask | None = None
        synchronous = False
        if task_id is not None:
            if not record.openlist_transfer_source_path or not destination:
                raise NetdiskRapidError("OPENLIST_TRANSFER_STATE_INVALID", "persisted OpenList transfer binding is incomplete")
            if record.openlist_transfer_source_path != source.path:
                raise NetdiskRapidError("OPENLIST_TRANSFER_STATE_INVALID", "persisted OpenList transfer source changed")
            initial_task = await maybe_await(self._transfer_client.info(operation, task_id))
        else:
            destination = destination or await maybe_await(self._target_resolver.resolve(record.target_cid))
            submission = await maybe_await(self._transfer_client.submit(operation, source.path, destination))
            initial_task = submission.task
            task_id = initial_task.task_id if initial_task is not None else None
            synchronous = task_id is None
            await maybe_await(
                self._store.update_task(
                    record.task_id,
                    TransferTaskPatch(
                        transfer_mode=self._mode_for(operation),
                        source_disposition=resolved.disposition,
                        openlist_transfer_operation=operation,
                        openlist_transfer_task_id=task_id,
                        openlist_transfer_source_path=source.path,
                        openlist_transfer_target_path=destination,
                        openlist_transfer_retry_requested=False,
                    ),
                )
            )

        if destination is None:
            raise NetdiskRapidError("OPENLIST_TRANSFER_STATE_INVALID", "OpenList transfer destination is missing")
        if synchronous:
            return await self._verify_success(operation, source.path, destination)
        if task_id is None or initial_task is None:
            raise NetdiskRapidError("OPENLIST_TRANSFER_STATE_INVALID", "OpenList transfer task binding is missing")
        return await self._wait_for_terminal(
            record,
            operation,
            source.path,
            max(0, int(source.size)),
            destination,
            task_id,
            initial_task,
            progress_sink=progress_sink,
            cancel_requested=cancel_requested,
        )

    async def _wait_for_terminal(
        self,
        record: TransferTaskRecord,
        operation: OpenListTransferOperation,
        source_path: str,
        source_size: int,
        destination: str,
        task_id: str,
        task: OpenListTransferTask,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        cancel_sent = False
        retry_requested = record.openlist_transfer_retry_requested
        last_progress: tuple[int, int] | None = None
        while True:
            if task.task_id != task_id:
                raise NetdiskRapidError("OPENLIST_TRANSFER_RESPONSE_INVALID", "OpenList transfer task id changed while polling")
            last_progress = await self._report_progress(task, source_size or record.total_bytes, progress_sink, last_progress)
            state = task.state.strip().lower()
            if task.succeeded:
                if retry_requested:
                    await self._clear_retry_request(record.task_id)
                return await self._verify_success(operation, source_path, destination)
            if task.terminal:
                if retry_requested and state == "failed":
                    await maybe_await(self._transfer_client.retry(operation, task_id))
                    await self._clear_retry_request(record.task_id)
                    retry_requested = False
                    task = await maybe_await(self._transfer_client.info(operation, task_id))
                    continue
                if retry_requested:
                    await self._clear_retry_request(record.task_id)
                if cancel_sent or state in _CANCELLED_STATES:
                    return self._failed(operation, "OPENLIST_TRANSFER_CANCELLED", "OpenList transfer was cancelled")
                return self._failed(operation, "OPENLIST_TRANSFER_TASK_FAILED", task.error or "OpenList transfer task failed")
            if not cancel_sent and cancel_requested() is True:
                await maybe_await(self._transfer_client.cancel(operation, task_id))
                cancel_sent = True
                task = await maybe_await(self._transfer_client.info(operation, task_id))
                continue
            if self._poll_interval:
                await asyncio.sleep(self._poll_interval)
            task = await maybe_await(self._transfer_client.info(operation, task_id))

    async def _verify_success(
        self,
        operation: OpenListTransferOperation,
        source_path: str,
        destination: str,
    ) -> TransferUsecaseResult:
        target_path = posixpath.join(destination, posixpath.basename(source_path))
        try:
            target = await maybe_await(self._openlist_api.get_path_item(target_path))
        except NetdiskRapidError:
            return self._failed(operation, "OPENLIST_TRANSFER_TARGET_MISSING", "transferred file is not visible at the OpenList target")
        if not isinstance(target, dict) or target.get("is_dir") is not False:
            return self._failed(operation, "OPENLIST_TRANSFER_TARGET_MISSING", "transferred file is not visible at the OpenList target")
        if operation is OpenListTransferOperation.MOVE:
            try:
                source_item = await maybe_await(self._openlist_api.get_path_item(source_path))
            except NetdiskRapidError:
                source_item = None
            if source_item is not None:
                return self._failed(operation, "OPENLIST_TRANSFER_SOURCE_STILL_PRESENT", "OpenList move source still exists")
        mode = self._mode_for(operation)
        return TransferUsecaseResult(
            True,
            mode,
            (
                TransferAttemptRecord(
                    mode,
                    material_mode=MaterialMode.REJECT,
                    source_stage=SourceStage.OPENLIST,
                    reason=operation.value,
                    phase="openlist_transfer",
                ),
            ),
        )

    async def _clear_retry_request(self, task_id: str) -> None:
        await maybe_await(self._store.update_task(task_id, TransferTaskPatch(openlist_transfer_retry_requested=False)))

    @staticmethod
    def _mode_for(operation: OpenListTransferOperation) -> TransferMode:
        if operation is OpenListTransferOperation.COPY:
            return TransferMode.OPENLIST_COPY
        return TransferMode.OPENLIST_MOVE

    @staticmethod
    def _progress(task: OpenListTransferTask, fallback_total: int) -> tuple[int, int]:
        total = max(0, int(task.total_bytes or fallback_total or 0))
        progress = float(task.progress)
        if not math.isfinite(progress):
            progress = 0.0
        progress = min(100.0, max(0.0, progress))
        return min(total, max(0, round(total * progress / 100.0))), total

    async def _report_progress(
        self,
        task: OpenListTransferTask,
        fallback_total: int,
        progress_sink: StageProgressSink | None,
        last_progress: tuple[int, int] | None,
    ) -> tuple[int, int]:
        progress = self._progress(task, fallback_total)
        if progress != last_progress and progress_sink is not None:
            await maybe_await(progress_sink(TaskStatus.MOVING, progress[0], progress[1]))
        return progress

    @classmethod
    def _failed(
        cls,
        operation: OpenListTransferOperation,
        code: str,
        message: object,
    ) -> TransferUsecaseResult:
        sanitized = redact_sensitive_text(message)
        mode = cls._mode_for(operation)
        return TransferUsecaseResult(
            success=False,
            transfer_mode=mode,
            attempts=(
                TransferAttemptRecord(
                    mode,
                    code,
                    sanitized,
                    MaterialMode.REJECT,
                    SourceStage.OPENLIST,
                    operation.value,
                    phase="openlist_transfer",
                ),
            ),
            error_code=code,
            error_message=sanitized,
        )
