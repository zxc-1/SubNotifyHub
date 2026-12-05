"""Job detail views the task center shows: failure reasons, closed steps, step labels, cancel marks and counts."""

import pytest

from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from tests.unit.media_workflows.test_jobs import command

pytestmark = pytest.mark.asyncio


async def _store(tmp_path, now=100):
    path = tmp_path / "jobs.db"
    await apply_migrations(path)
    return await JobStore.open(path, clock=lambda: now)


async def _finish_each(store, outcomes):
    """Claim every queued job once and finish it with the state its dedupe key names; claim order follows random job IDs."""
    ids = {}
    for key in outcomes:
        ids[(await store.create(command(key))).job_id] = key
    for _ in outcomes:
        claim = await store.claim("worker", 100, 1000)
        await store.finish(claim, outcomes[ids[claim.job_id]], {})
    return {key: job_id for job_id, key in ids.items()}


async def test_failed_and_partial_jobs_without_a_code_still_report_a_reason(tmp_path):
    store = await _store(tmp_path)
    try:
        ids = await _finish_each(store, {"failed": "failed", "partial_success": "partial_success", "succeeded": "succeeded"})
        assert (await store.get(ids["failed"]))["error"] == {"code": "JOB_FAILED", "message": "任务失败，没有记录具体原因"}
        assert (await store.get(ids["partial_success"]))["error"] == {"code": "JOB_PARTIAL_SUCCESS", "message": "任务部分完成，没有记录具体原因"}
        assert (await store.get(ids["succeeded"]))["error"] is None
        history = {entry["job_id"]: entry["error_code"] for entry in (await store.queue_health(owner_key="library:default"))["recent_history"]}
        assert history == {ids["failed"]: "JOB_FAILED", ids["partial_success"]: "JOB_PARTIAL_SUCCESS", ids["succeeded"]: None}
    finally:
        await store.close()
