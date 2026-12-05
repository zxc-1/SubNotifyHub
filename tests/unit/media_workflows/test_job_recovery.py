import asyncio
from dataclasses import replace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations

pytestmark = pytest.mark.asyncio


def command(*, budget=5):
    return JobCommand(
        "library.scan",
        "root:0",
        "one",
        {"task_timeout_seconds": budget},
        1,
        "library:default",
        CommandContext("system:test", "system", "req-one", "trace-one", "native:test"),
    )


async def seed_dispatched(db, job_id):
    await db.execute(
        "INSERT INTO mw_operation_receipts (operation_key,job_id,step_key,kind,state,request_digest,intent_json,updated_at_ms) "
        "VALUES ('write-once',?,'scan','test.write','dispatched','digest','{}',100)",
        (job_id,),
    )


async def test_recovery_routes_unconfirmed_write_to_control_with_queue_paused(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = 100
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: now)
    entry = await jobs.create(command())
    old = await jobs.claim("old", now, 100)
    assert old is not None
    await jobs.checkpoint(old, "scan", {"state": "running"})
    await seed_dispatched(db, entry.job_id)
    await db.execute("UPDATE mw_runtime_control SET queue_paused=1")
    await db.close()
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: now)
    try:
        now = 1000
        assert await jobs.recover_expired(now) == 1
        state = await jobs.get(entry.job_id)
        assert state["state"] == "reconciling"
        assert await jobs.claim("worker", now, 100) is None
        control = await jobs.claim_control("control", now, 100)
        assert control is not None and control.lease_epoch > old.lease_epoch
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.transition(control, "queued")
        assert err.value.code == "OPERATION_OUTCOME_UNKNOWN"
        async with db.transaction() as tx:
            with pytest.raises(MediaWorkflowError) as err:
                await jobs.assert_fence(tx, control, for_dispatch=True)
            assert err.value.code == "LEASE_LOST"
            await jobs.assert_fence(tx, control)
        await jobs.transition(control, "waiting_review")
    finally:
        await db.close()


async def test_historical_cancelled_job_can_recheck_its_receipt_after_another_run_finishes(tmp_path):
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.receipts import ReceiptStore

    path = tmp_path / "historical.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        jobs = JobStore(db)
        original = replace(command(), kind="subscription.run")
        entry = await jobs.create(original)
        claim = await jobs.claim("old", jobs.clock(), 60_000)
        await jobs.checkpoint(claim, "scan", {"state": "running"})
        await seed_dispatched(db, entry.job_id)
        await jobs.transition(claim, "waiting_review")
        # The old cancellation path finished both records while the write was still dispatched.
        await db.execute("UPDATE mw_jobs SET state='cancelled',finished_at_ms=100 WHERE job_id=?", (entry.job_id,))
        await db.execute("UPDATE mw_job_attempts SET outcome='cancelled',finished_at_ms=100 WHERE job_id=?", (entry.job_id,))
        other = await jobs.create(replace(original, dedupe_key="new"))
    finally:
        await db.close()

    db = await Db.open(path)
    try:
        jobs = JobStore(db)
        legacy = await jobs.get(entry.job_id)
        assert legacy["effects"]["unknown_operations"] == 1 and not legacy["actions"]["cancel"]
        with pytest.raises(MediaWorkflowError) as busy:
            await jobs.cancel(entry.job_id, legacy["revision"])
        assert busy.value.code == "JOB_ALREADY_ACTIVE"
        assert (await jobs.cancel(other.job_id, other.revision)).state == "cancelled"
        assert (await jobs.get(entry.job_id))["actions"]["cancel"]
        requested = await jobs.cancel(entry.job_id, legacy["revision"])
        assert requested.state == "cancel_requested"
        live = await jobs.get(entry.job_id)
        assert live["finished_at"] is None and live["attempts"][-1]["finished_at"] is None
        assert await jobs.claim("normal", jobs.clock(), 60_000) is None
        control = await jobs.claim_control("recheck", jobs.clock(), 60_000)
        assert control.job_id == entry.job_id and control.attempt_no == claim.attempt_no
        with pytest.raises(MediaWorkflowError) as pending:
            await jobs.transition(control, "cancelled")
        assert pending.value.code == "OPERATION_OUTCOME_UNKNOWN"
        await ReceiptStore(db, jobs).confirm(control, "write-once", {"verified": True})
        await jobs.transition(control, "cancelled")
        final = await jobs.get(entry.job_id)
        assert final["effects"]["unknown_operations"] == 0 and not final["actions"]["cancel"]
        assert (await jobs.cancel(entry.job_id, legacy["revision"])).state == "cancelled"
    finally:
        await db.close()


async def test_budget_counts_active_segments_and_survives_restart(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = 100
    jobs = await JobStore.open(path, clock=lambda: now)
    entry = await jobs.create(command())
    first = await jobs.claim("worker", now, 1000)
    assert first is not None
    now = 300
    await jobs.heartbeat(first, now, 1000)
    now = 500
    await jobs.transition(first, "waiting_external", available_at_ms=1000)
    now = 1200
    control = await jobs.claim_control("control", now, 1000)
    assert control is not None
    now = 1500
    await jobs.transition(control, "queued")
    now = 2000
    second = await jobs.claim("old", now, 1000)
    assert second is not None
    now = 2300
    await jobs.heartbeat(second, now, 1000)
    await jobs.close()
    now = 8000
    jobs = await JobStore.open(path, clock=lambda: now)
    try:
        assert await jobs.recover_expired(now) == 1
        after = await jobs.get(entry.job_id)
        assert after["active_duration_ms"] == 700
        assert after["wall_duration_ms"] == 7900
        assert after["timeout_seconds"] == 5
        assert await jobs.claim("new", now, 1000)
    finally:
        await jobs.close()


@pytest.mark.parametrize("dispatched", [False, True])
async def test_watchdog_stops_heartbeating_handler_and_holds_live_job_until_exit(tmp_path, dispatched):
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = 100
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: now)
    other = await JobStore.open(path, clock=lambda: now)
    entry = await jobs.create(command(budget=1))
    started = asyncio.Event()
    cancel_observed = asyncio.Event()
    finish = asyncio.Event()
    exited = asyncio.Event()
    executions = []

    async def stuck(execution):
        executions.append(execution.claim)
        await execution.store.checkpoint(execution.claim, "scan", {"state": "running"})
        if dispatched:
            await seed_dispatched(db, entry.job_id)
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancel_observed.set()
            await finish.wait()
        finally:
            exited.set()

    registry = JobRegistry()
    registry.register("library.scan", stuck)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=2500, heartbeat_ms=10, clock=lambda: now)
    task = asyncio.create_task(runner.run_once())
    try:
        await asyncio.wait_for(started.wait(), 2)
        now = 550
        async with asyncio.timeout(2):
            while (await jobs.get(entry.job_id))["attempts"][0]["active_elapsed_ms"] < 450:
                await asyncio.sleep(0.005)
        now = 1100
        assert await asyncio.wait_for(task, 2)
        await asyncio.wait_for(cancel_observed.wait(), 2)
        current = await jobs.get(entry.job_id)
        assert current["state"] == ("reconciling" if dispatched else "failed")
        assert current["error"]["code"] == "TASK_TIMEOUT"
        now = 9000
        assert not await other.claim_control("other", now, 1000)
        assert not await runner.run_once()
        assert len(executions) == 1
    finally:
        finish.set()
        await asyncio.wait_for(exited.wait(), 2)
        await asyncio.sleep(0)
        await db.close()
        await other.close()


async def test_control_does_not_requeue_an_exhausted_attempt(tmp_path):
    from services.media_workflows.jobs.registry import JobOutcome, JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.jobs import JobStore
    from services.media_workflows.stores.receipts import ReceiptStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = 100
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: now)
    receipts = ReceiptStore(db, jobs)
    executions = []

    async def execute(execution):
        executions.append(execution.claim)

    async def reconcile(execution):
        await receipts.confirm(execution.claim, "write-once", {"confirmed": True})
        return JobOutcome("queued", result={"verified": 1})

    registry = JobRegistry()
    registry.register("library.scan", execute, control=reconcile)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=2500, heartbeat_ms=100, clock=lambda: now)
    try:
        entry = await jobs.create(command(budget=1))
        claim = await jobs.claim("old", now, 2500)
        assert claim is not None
        await jobs.checkpoint(claim, "scan", {"state": "running"})
        await seed_dispatched(db, entry.job_id)
        now += 1000
        await jobs.timeout(claim, now)
        assert await runner.run_once()
        timed_out = await jobs.get(entry.job_id)
        assert timed_out["state"] == "failed"
        assert timed_out["result"] == {"verified": 1}
        assert timed_out["error"]["code"] == "TASK_TIMEOUT"
        assert executions == []
        retried = await jobs.retry(entry.job_id, timed_out["revision"])
        assert retried.attempt_no == 2
        assert (await jobs.get(entry.job_id))["active_duration_ms"] == 0
        assert (await receipts.get("write-once"))["state"] == "confirmed"
        assert await runner.run_once()
        assert [execution.attempt_no for execution in executions] == [2]
    finally:
        await db.close()


async def test_cancel_control_still_runs_while_normal_queue_is_paused(tmp_path):
    from services.media_workflows.jobs.registry import JobOutcome, JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    control_states = []

    async def execute(execution):
        raise AssertionError("Paused queue must not dispatch ordinary work")

    async def cancel(execution):
        control_states.append(execution.job["state"])
        return JobOutcome("cancelled")

    registry = JobRegistry()
    registry.register("library.scan", execute, control=cancel)
    runner = JobRunner(jobs, registry, worker_id="worker", lease_ms=2500, heartbeat_ms=100)
    try:
        entry = await jobs.create(command())
        claim = await jobs.claim("old", 100, 2500)
        assert claim is not None
        await jobs.transition(claim, "waiting_external")
        waiting = await jobs.get(entry.job_id)
        await jobs.cancel(entry.job_id, waiting["revision"])
        await db.execute("UPDATE mw_runtime_control SET queue_paused=1")
        assert await runner.run_once()
        assert control_states == ["cancel_requested"]
        assert (await jobs.get(entry.job_id))["state"] == "cancelled"
    finally:
        await db.close()
