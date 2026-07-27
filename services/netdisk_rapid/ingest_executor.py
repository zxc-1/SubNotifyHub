from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

from core.logging import get_biz_logger_adapter
from services.netdisk_rapid.execution import StageProgressSink, TransferUsecaseResult
from services.netdisk_rapid.provider_execution_gate import ProviderExecutionGate
from services.netdisk_rapid.sanitization import redact_sensitive_text

biz = get_biz_logger_adapter(__name__)


class OpenListIngestExecutor:
    """Run the single production path from OpenList source to verified 115 delivery."""

    def __init__(
        self,
        *,
        source_resolver: Any,
        rapid_executor: Any,
        transfer_executor: Any,
        cleaner: Any,
        execution_gate: ProviderExecutionGate | None = None,
    ) -> None:
        self.source_resolver = source_resolver
        self.rapid_executor = rapid_executor
        self.transfer_executor = transfer_executor
        self.cleaner = cleaner
        self.execution_gate = execution_gate or ProviderExecutionGate()

    async def execute(
        self,
        record: Any,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        provider = self.source_resolver.provider_for(record)
        async with self.execution_gate.hold(provider):
            return await self._execute_held(
                record,
                progress_sink=progress_sink,
                cancel_requested=cancel_requested,
            )

    async def _execute_held(
        self,
        record: Any,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
        resolved = None
        succeeded = False
        try:
            resolved = await self.source_resolver.resolve(record)
            rapid_result: TransferUsecaseResult | None = None
            if record.openlist_transfer_task_id is None:
                rapid_result = await self.rapid_executor.attempt(
                    resolved,
                    target_cid=record.target_cid,
                    target_type=record.target_type,
                    progress_sink=progress_sink,
                )
                if rapid_result.success:
                    await self._cleanup_after_success(resolved, record.task_id)
                    succeeded = True
                    return rapid_result
                if cancel_requested():
                    return rapid_result

            transfer_result = await self.transfer_executor.execute(
                record,
                resolved,
                progress_sink=progress_sink,
                cancel_requested=cancel_requested,
            )
            attempts = (() if rapid_result is None else rapid_result.attempts) + transfer_result.attempts
            result = replace(transfer_result, attempts=attempts)
            if result.success:
                await self._cleanup_after_success(resolved, record.task_id)
                succeeded = True
            return result
        finally:
            if not succeeded:
                if resolved is None:
                    await self._release_unresolved(record)
                else:
                    await self._release_after_failure(resolved, record.task_id)

    async def release_task(self, record: Any) -> None:
        resource_id = getattr(record, "source_temp_resource_id", None)
        if not isinstance(resource_id, str) or not resource_id.strip():
            return
        version = getattr(record, "source_temp_resource_version", None)
        if version is not None and (not isinstance(version, int) or isinstance(version, bool) or version < 0):
            raise ValueError("managed resource lifecycle version is invalid")
        await self.cleaner.release_resource(
            resource_id.strip(),
            record.task_id,
            version if version is not None else 0,
        )

    async def _cleanup_after_success(self, resolved: Any, task_id: str) -> None:
        try:
            await self.cleaner.cleanup(resolved, task_id)
        except Exception as exc:
            biz.warn(
                "115 入库已完成，但受管中转清理遇到异常：不影响已入库文件，后台清理将继续重试。",
                task_id=task_id,
                error=redact_sensitive_text(exc),
            )

    async def _release_after_failure(self, resolved: Any, task_id: str) -> None:
        try:
            await self.cleaner.release(resolved, task_id)
        except Exception as exc:
            biz.warn(
                "受管中转 owner 释放失败：后台清理将继续按租约回收。",
                task_id=task_id,
                error=redact_sensitive_text(exc),
            )

    async def _release_unresolved(self, record: Any) -> None:
        try:
            await self.release_task(record)
        except Exception as exc:
            biz.warn(
                "受管中转 owner 释放失败：后台清理将继续按租约回收。",
                task_id=record.task_id,
                error=redact_sensitive_text(exc),
            )
