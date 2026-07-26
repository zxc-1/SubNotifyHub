from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable

from core.logging import get_biz_logger_adapter
from services.netdisk_rapid.execution import StageProgressSink, TransferUsecaseResult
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
    ) -> None:
        self.source_resolver = source_resolver
        self.rapid_executor = rapid_executor
        self.transfer_executor = transfer_executor
        self.cleaner = cleaner

    async def execute(
        self,
        record: Any,
        *,
        progress_sink: StageProgressSink | None,
        cancel_requested: Callable[[], bool],
    ) -> TransferUsecaseResult:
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
        return result

    async def _cleanup_after_success(self, resolved: Any, task_id: str) -> None:
        try:
            await self.cleaner.cleanup(resolved, task_id)
        except Exception as exc:
            biz.warn(
                "115 入库已完成，但受管中转清理遇到异常：不影响已入库文件，后台清理将继续重试。",
                task_id=task_id,
                error=redact_sensitive_text(exc),
            )
