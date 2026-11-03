from __future__ import annotations

from datetime import UTC, datetime

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TaskStatus, TransferAttemptRecord, TransferMode, TransferTaskPatch


async def resume_pending_and_interrupted(service, *, started_at: datetime | None = None) -> tuple[str, ...]:
    started_at = started_at or datetime.now(UTC)
    resumed = []
    async for record in service._iter_all_tasks():
        created_at = record.created_at if record.created_at.tzinfo is not None else record.created_at.replace(tzinfo=UTC)
        if created_at > started_at:
            continue
        try:
            if await service._resume_record(record):
                resumed.append(record.task_id)
        except NetdiskRapidError as exc:
            if exc.code == "TASK_RETRY_CONFLICT":
                continue
            try:
                await service.store.compare_and_update_task(record, TransferTaskPatch(status=TaskStatus.FAILED, error_code=exc.code, error_message=exc.message))
            except NetdiskRapidError as conflict:
                if conflict.code == "TASK_RETRY_CONFLICT":
                    continue
                raise
            await service.store.append_attempt(
                record.task_id, TransferAttemptRecord(TransferMode.REJECT, exc.code, exc.message, phase="resume_failed", run_no=record.run_no)
            )
    return tuple(resumed)
