"""Traverse one directory page at a time, persisting the scan breadth in SQLite."""

import asyncio

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import JobClaim
from ports.media_workflows.drive import MediaDrivePort
from services.media_workflows.jobs.recovery import read_error_outcome
from services.media_workflows.jobs.registry import JobExecution, JobOutcome
from services.media_workflows.library.scan_scope import ScanFilter
from services.media_workflows.stores.library import LibraryStore, scan_snapshot_id

_ABORT_SCAN_CODES = {"ACCOUNT_IDENTITY_CHANGED", "CREDENTIAL_UNAVAILABLE", "PROVIDER_RATE_LIMITED"}


class Scanner:
    def __init__(self, store: LibraryStore, drive: MediaDrivePort, *, page_size: int = 500) -> None:
        self.store = store
        self.drive = drive
        self.page_size = page_size

    async def run(self, claim: JobClaim, binding_id: str, root_id: str, recursive: bool, filters: dict | None = None) -> str:
        selection = ScanFilter.parse(filters)
        snapshot_id = await self.store.begin_scan(claim, binding_id, root_id, recursive, selection)
        try:
            await self._scan(claim, snapshot_id, binding_id, root_id, recursive, selection)
        except (asyncio.CancelledError, MediaWorkflowError):
            await self.store.record_interrupted(claim, snapshot_id)
            raise
        return snapshot_id

    async def _scan(self, claim: JobClaim, snapshot_id: str, binding_id: str, root_id: str, recursive: bool, selection: ScanFilter | None) -> None:
        while directory := await self.store.next_directory(claim, snapshot_id):
            try:
                if directory.parent_id == root_id and directory.revision == 1:
                    root = await self.drive.stat(binding_id, root_id)
                    if not root.is_dir or (root.binding_id, root.file_id) != (binding_id, root_id):
                        raise MediaWorkflowError("VALIDATION_ERROR", "扫描根必须是绑定账号内的目录")
                page = await self.drive.list_page(binding_id, directory.parent_id, directory.cursor, self.page_size)
            except MediaWorkflowError as exc:
                if exc.retryable:
                    retry_at = (exc.details or {}).get("retry_at_ms")
                    await self.store.jobs.checkpoint(
                        claim,
                        f"scan_read_error:{claim.attempt_no}",
                        {
                            "state": "failed",
                            "error_code": exc.code,
                            "retry_at_ms": retry_at if type(retry_at) is int else None,
                        },
                    )
                await self.store.fail_directory(claim, snapshot_id, directory, exc.code, abort=exc.retryable or exc.code in _ABORT_SCAN_CODES)
            else:
                await self.store.record_page(claim, snapshot_id, binding_id, directory, page, recursive, selection)
        await self.store.finish_scan(claim, snapshot_id)

    async def handle(self, execution: JobExecution) -> JobOutcome:
        args = execution.job["input"]
        snapshot_id = await self.run(execution.claim, args["binding_id"], args["root_id"], args["recursive"], args.get("filters"))
        snapshot = await self.store.get_snapshot(snapshot_id)
        result = {"snapshot_id": snapshot_id, "counts": {"files": snapshot["discovered_files"], "dirs": snapshot["discovered_dirs"]}}
        if snapshot["complete"]:
            return JobOutcome("succeeded", result=result)
        code = snapshot["failed_directories"][0]["code"] if snapshot["failed_directories"] else "SCAN_INCOMPLETE"
        job = await execution.store.execution_details(execution.claim)
        retry = next((step["checkpoint"] for step in job["steps"] if step["key"] == f"scan_read_error:{execution.claim.attempt_no}"), None)
        if retry:
            error = MediaWorkflowError(retry["error_code"], "读取媒体库目录暂时失败", retryable=True, details={"retry_at_ms": retry["retry_at_ms"]})
            return read_error_outcome(execution, error, result)
        return JobOutcome("failed", result=result, code=code)

    async def control(self, execution: JobExecution) -> JobOutcome:
        await self.store.record_interrupted(execution.claim, scan_snapshot_id(execution.claim))
        return JobOutcome("cancelled")
