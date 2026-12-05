from dataclasses import replace

import pytest

from tests.unit.media_workflows.test_job_recovery import command, seed_dispatched

pytestmark = pytest.mark.asyncio


async def test_cleanup_only_recovers_stale_leases_and_preserves_unknown_receipts(media_client):
    runtime = media_client.runtime
    now = runtime.jobs.clock()
    runtime.jobs.clock = lambda: now
    current = await runtime.config.get()
    async with runtime.db.transaction() as tx:
        await runtime.config.update_in(tx, current["revision"], {"worker_concurrency": 8, "scan_concurrency": 4}, "test")
    rows = []
    for index in range(4):
        rows.append(await runtime.jobs.create(replace(command(), subject_ref=str(index), dedupe_key=str(index))))
        claim = await runtime.jobs.claim(str(index), now, 60_000)
        assert claim
        await runtime.jobs.checkpoint(claim, "scan", {"state": "running"})
    await runtime.db.execute("UPDATE mw_jobs SET lease_until_ms=? WHERE job_id IN (?,?)", (now - 1_800_001, rows[0].job_id, rows[1].job_id))
    await runtime.db.execute("UPDATE mw_jobs SET lease_until_ms=? WHERE job_id=?", (now - 100, rows[2].job_id))
    await seed_dispatched(runtime.db, rows[1].job_id)
    result = await media_client.post("/api/media/jobs/cleanup-zombies", json={"stale_minutes": 30}, headers={"Idempotency-Key": "cleanup"})
    assert result.status_code == 200, result.text
    assert result.json()["data"]["cleaned_count"] == 2
    assert (await runtime.jobs.get(rows[0].job_id))["state"] == "queued"
    assert (await runtime.jobs.get(rows[1].job_id))["state"] == "reconciling"
    assert (await runtime.jobs.get(rows[2].job_id))["state"] == "running"
    assert (await runtime.jobs.get(rows[3].job_id))["state"] == "running"
    assert (await runtime.db.fetchone("SELECT state FROM mw_operation_receipts"))[0] == "dispatched"
    again = await media_client.post("/api/media/jobs/cleanup-zombies", json={"stale_minutes": 30}, headers={"Idempotency-Key": "cleanup"})
    assert again.json()["data"] == result.json()["data"]
