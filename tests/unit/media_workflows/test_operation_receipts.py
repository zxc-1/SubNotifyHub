import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations

pytestmark = pytest.mark.asyncio


async def test_dispatched_write_fenced_and_reconciled_without_resubmission(tmp_path):
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.receipts import ReceiptStore

    path = tmp_path / "media.db"
    await apply_migrations(path)
    db = await Db.open(path)
    now = [1000]
    jobs = JobStore(db, clock=lambda: now[0])
    receipts = ReceiptStore(db, jobs)
    ctx = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
    cmd = JobCommand("plan.execute", "plan:a", "one", {}, 1, "library:default", ctx)
    try:
        job = await jobs.create(cmd)
        claim = await jobs.claim("worker-a", now[0], 5000)
        assert claim and claim.job_id == job.job_id
        await jobs.checkpoint(claim, "move", {})
        async with db.transaction() as tx:
            await receipts.prepare_in(tx, "operation-a", job.job_id, "move", "move", {"file_id": "1", "parent_id": "5"}, "digest")
        await receipts.mark_dispatched(claim, "operation-a")
        with pytest.raises(MediaWorkflowError):
            await receipts.mark_dispatched(claim, "operation-a")
        now[0] += 5100
        await jobs.recover_expired(now[0])
        assert (await jobs.get(job.job_id))["state"] == "reconciling"
        with pytest.raises(MediaWorkflowError) as err:
            await receipts.confirm(claim, "operation-a", {"file_id": "1"})
        assert err.value.code == "LEASE_LOST"
        second = await jobs.claim_control("worker-b", now[0], 5000)
        assert second
        await receipts.mark_unknown(second, "operation-a", "UPSTREAM_ERROR")
        with pytest.raises(MediaWorkflowError):
            async with db.transaction() as tx:
                await receipts.prepare_in(tx, "operation-a", job.job_id, "move", "move", {"file_id": "2"}, "other")
        await receipts.confirm(second, "operation-a", {"file_id": "1", "parent_id": "5"})
        await receipts.confirm(second, "operation-a", {"file_id": "1", "parent_id": "5"})
        assert (await receipts.get("operation-a"))["state"] == "confirmed"
        assert not await db.fetchall("SELECT * FROM mw_operation_receipts WHERE state='prepared'")
        events = await db.fetchall("SELECT event_type,code FROM mw_job_events WHERE operation_key='operation-a' ORDER BY event_id")
        assert sum(e["code"] == "UPSTREAM_ERROR" for e in events) == 1
    finally:
        await db.close()
