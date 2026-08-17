"""Execute persisted clean plans with remote-first/local-quarantine ordering."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from services.dedup.models.clean_plan import CleanExecutionResult, CleanPlan, CleanPlanItem
from services.dedup.services.local_quarantine import LocalQuarantine
from services.dedup.stores.clean_plan_store import CleanPlanRunning, CleanPlanStore

_TERMINAL_STATUSES = {"completed", "partial", "remote_failed", "local_failed", "remote_unknown", "expired"}
_RETRYABLE_STATUSES = {"partial", "remote_failed", "local_failed", "remote_unknown"}


class CleanExecutor:
    """Run a frozen clean plan without recomputing provenance or paths."""

    def __init__(self, *, store: CleanPlanStore, remote: Any, local: LocalQuarantine, index: Any) -> None:
        self._store = store
        self._remote = remote
        self._local = local
        self._index = index

    async def execute(self, plan_id: str) -> CleanExecutionResult:
        now = _now_iso()
        plan = await self._store.claim(plan_id, now=now)
        if plan.status in _TERMINAL_STATUSES:
            result = await self._store.execution_result(plan_id)
            if result is not None:
                return result
        return await self._run_plan(plan, retry_only=False)

    async def retry(self, plan_id: str) -> CleanExecutionResult:
        plan = await self._store.claim(plan_id, now=_now_iso())
        if plan.status not in _RETRYABLE_STATUSES:
            result = await self._store.execution_result(plan_id)
            if result is not None:
                return result
        return await self._run_plan(plan, retry_only=True)

    async def _run_plan(self, plan: CleanPlan, *, retry_only: bool) -> CleanExecutionResult:
        for item in plan.items:
            await self._run_item(plan, item, retry_only=retry_only)
        result = await self._store.execution_result(plan.plan_id)
        status = _status_from_result(result)
        await self._store.finish(plan.plan_id, status, now=_now_iso())
        finished = await self._store.execution_result(plan.plan_id)
        if finished is None:
            raise KeyError(plan.plan_id)
        return finished

    async def _run_item(self, plan: CleanPlan, item: CleanPlanItem, *, retry_only: bool) -> None:
        if not item.allowed:
            return
        current = await self._store.execution_result(plan.plan_id)
        current_item = next((row for row in current.items if row.file_id == item.file_id), None) if current else None

        remote_state = current_item.remote_state if current_item is not None else "none"
        local_state = current_item.local_state if current_item is not None else "none"

        if item.local_action == "quarantine" and local_state != "succeeded" and not _local_quarantine_metadata_ready(item):
            await self._mark_local_metadata_failed(plan, item, expected_state=local_state)
            return

        remote_ok = remote_state in {"none", "blocked", "succeeded"}
        if item.remote_action in {"move", "trash"} and remote_state != "succeeded":
            if retry_only and remote_state != "failed":
                return
            remote_ok = await self._run_remote_step(plan, item, expected_state=remote_state)
            if not remote_ok:
                return

        if item.local_action == "quarantine" and local_state != "succeeded":
            if retry_only and local_state not in {"failed", "pending"}:
                return
            if item.remote_action in {"move", "trash"} and not remote_ok:
                return
            local_ok = await self._run_local_step(plan, item, expected_state=local_state)
            if not local_ok:
                return

        latest = await self._store.execution_result(plan.plan_id)
        latest_item = next((row for row in latest.items if row.file_id == item.file_id), None) if latest else None
        if latest_item and _item_all_required_phases_complete(latest_item.remote_state, latest_item.local_state):
            await self._mark_index_cleaned(plan, item)

    async def _run_remote_step(self, plan: CleanPlan, item: CleanPlanItem, *, expected_state: str) -> bool:
        if expected_state not in {"pending", "failed"}:
            return expected_state == "succeeded"
        await self._store.mark_phase_started(plan.plan_id, item.file_id, "remote", expected_state=expected_state, now=_now_iso())
        cloud_file_id = item.provenance.cloud115_file_id
        if not cloud_file_id:
            await self._store.mark_phase_failed(plan.plan_id, item.file_id, "remote", error_code="REMOTE_FILE_ID_MISSING", now=_now_iso())
            return False
        if self._remote is None:
            await self._store.mark_phase_failed(
                plan.plan_id,
                item.file_id,
                "remote",
                error_code="REMOTE_CLIENT_UNAVAILABLE",
                now=_now_iso(),
            )
            return False
        try:
            if item.remote_action == "trash":
                result = await self._remote.delete_files_batch([cloud_file_id], to_recycle=True)
            elif item.remote_action == "move":
                result = await self._remote.move_files_batch([cloud_file_id], target_cid=int(str(plan.request.target_dir or "0")))
            else:
                await self._store.mark_phase_failed(plan.plan_id, item.file_id, "remote", error_code="REMOTE_ACTION_INVALID", now=_now_iso())
                return False
        except Exception:
            await self._store.mark_phase_failed(plan.plan_id, item.file_id, "remote", error_code="CLOUD115_OPERATION_FAILED", now=_now_iso())
            return False
        if _batch_result_succeeded(result):
            await self._store.mark_phase_succeeded(plan.plan_id, item.file_id, "remote", result=_safe_batch_result(result), now=_now_iso())
            return True
        if _batch_result_source_missing(result):
            await self._store.mark_phase_succeeded(
                plan.plan_id,
                item.file_id,
                "remote",
                result={**_safe_batch_result(result), "source_missing": True},
                error_code="REMOTE_SOURCE_NOT_FOUND",
                now=_now_iso(),
            )
            return True
        await self._store.mark_phase_failed(plan.plan_id, item.file_id, "remote", error_code="CLOUD115_OPERATION_FAILED", now=_now_iso())
        return False

    async def _run_local_step(self, plan: CleanPlan, item: CleanPlanItem, *, expected_state: str) -> bool:
        if expected_state not in {"pending", "failed"}:
            return expected_state == "succeeded"
        await self._store.mark_phase_started(plan.plan_id, item.file_id, "local", expected_state=expected_state, now=_now_iso())
        if not _local_quarantine_metadata_ready(item):
            await self._store.mark_phase_failed(
                plan.plan_id,
                item.file_id,
                "local",
                error_code="LOCAL_QUARANTINE_METADATA_MISSING",
                now=_now_iso(),
            )
            return False
        try:
            result = await self._local.move(
                original_path=item.original_path,
                quarantine_path=item.quarantine_path,
                fingerprint=item.source_fingerprint,
            )
        except Exception:
            await self._store.mark_phase_failed(plan.plan_id, item.file_id, "local", error_code="LOCAL_QUARANTINE_FAILED", now=_now_iso())
            return False
        await self._store.mark_phase_succeeded(
            plan.plan_id,
            item.file_id,
            "local",
            result={
                "original_path": result.original_path,
                "quarantine_path": result.quarantine_path,
                "recovered": result.recovered,
            },
            now=_now_iso(),
        )
        return True

    async def _mark_local_metadata_failed(self, plan: CleanPlan, item: CleanPlanItem, *, expected_state: str) -> None:
        if expected_state not in {"pending", "failed"}:
            return
        await self._store.mark_phase_started(plan.plan_id, item.file_id, "local", expected_state=expected_state, now=_now_iso())
        await self._store.mark_phase_failed(
            plan.plan_id,
            item.file_id,
            "local",
            error_code="LOCAL_QUARANTINE_METADATA_MISSING",
            now=_now_iso(),
        )

    async def _mark_index_cleaned(self, plan: CleanPlan, item: CleanPlanItem) -> None:
        marker = getattr(self._index, "mark_file_cleaned", None)
        if marker is not None:
            await marker(plan.task_id, item.file_id, plan_id=plan.plan_id)


def _batch_result_succeeded(result: Any) -> bool:
    return (
        int(getattr(result, "total_items", 0) or 0) == 1
        and int(getattr(result, "processed_items", 0) or 0) == 1
        and int(getattr(result, "failed_items", 0) or 0) == 0
        and not getattr(result, "errors", [])
    )


def _local_quarantine_metadata_ready(item: CleanPlanItem) -> bool:
    fingerprint = item.source_fingerprint
    digest = str(getattr(fingerprint, "sha256", "") or "").lower()
    return bool(
        item.original_path
        and item.quarantine_path
        and fingerprint is not None
        and len(digest) == 64
        and all(character in "0123456789abcdef" for character in digest)
    )


def _safe_batch_result(result: Any) -> dict[str, object]:
    return {
        "total_items": int(getattr(result, "total_items", 0) or 0),
        "processed_items": int(getattr(result, "processed_items", 0) or 0),
        "failed_items": int(getattr(result, "failed_items", 0) or 0),
    }


def _batch_result_source_missing(result: Any) -> bool:
    error_codes = {str(code or "").strip() for code in getattr(result, "error_codes", ())}
    return (
        int(getattr(result, "total_items", 0) or 0) == 1
        and int(getattr(result, "processed_items", 0) or 0) == 0
        and int(getattr(result, "failed_items", 0) or 0) == 1
        and error_codes == {"REMOTE_SOURCE_NOT_FOUND"}
    )


def _status_from_result(result: CleanExecutionResult | None) -> str:
    if result is None:
        return "remote_failed"
    if any(item.remote_state == "unknown" for item in result.items):
        return "remote_unknown"
    if any(item.remote_state == "failed" for item in result.items):
        return "remote_failed"
    if any(item.local_state == "failed" for item in result.items):
        return "local_failed"
    if any(item.remote_state in {"pending", "running"} or item.local_state in {"pending", "running"} for item in result.items):
        return "partial"
    if any(item.remote_state in {"failed", "unknown"} or item.local_state == "failed" for item in result.items):
        return "partial"
    return "completed"


def _item_all_required_phases_complete(remote_state: str, local_state: str) -> bool:
    return (
        remote_state in {"none", "blocked", "succeeded"}
        and local_state in {"none", "blocked", "succeeded"}
        and (remote_state == "succeeded" or local_state == "succeeded")
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


_clean_executor: CleanExecutor | None = None


def set_clean_executor(executor: CleanExecutor | None) -> None:
    global _clean_executor
    _clean_executor = executor


def get_clean_executor() -> CleanExecutor | None:
    return _clean_executor


__all__ = ["CleanExecutor", "CleanPlanRunning", "get_clean_executor", "set_clean_executor"]
