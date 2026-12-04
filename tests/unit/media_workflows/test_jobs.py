import asyncio

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.migrations import apply_migrations

pytestmark = pytest.mark.asyncio


def command(key, *, kind="library.scan", subject="root:0", priority=50, payload=None):
    return JobCommand(
        kind=kind,
        subject_ref=subject,
        dedupe_key=key,
        payload=payload or {},
        config_revision=1,
        owner_key="library:default",
        context=CommandContext("admin:1", "admin_api", "req-one", "trace-one", "native:test"),
        priority=priority,
    )


async def test_business_dedupe_survives_reopen(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    store = await JobStore.open(path)
    first = await store.create(command("one"))
    await store.close()
    reopened = await JobStore.open(path)
    try:
        second = await reopened.create(command("one"))
        assert first.created and not second.created
        assert second.job_id == first.job_id
    finally:
        await reopened.close()


async def test_two_connections_contend_for_subscription_and_lease(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = 100
    left = await JobStore.open(path, clock=lambda: now)
    right = await JobStore.open(path, clock=lambda: now)
    try:
        created = await asyncio.gather(
            left.create(command("one", kind="subscription.run", subject="sub:1")),
            right.create(command("two", kind="subscription.run", subject="sub:1")),
        )
        assert len({item.job_id for item in created}) == 1
        assert sum(item.created for item in created) == 1
        claims = await asyncio.gather(left.claim("left", now, 50), right.claim("right", now, 50))
        assert sum(item is not None for item in claims) == 1
        old = next(item for item in claims if item is not None)
        now = 150
        assert await left.recover_expired(now) == 1
        fresh = await right.claim("fresh", now, 50)
        assert fresh is not None and fresh.lease_epoch > old.lease_epoch
        with pytest.raises(MediaWorkflowError) as err:
            await left.finish(old, "succeeded", {})
        assert err.value.code == "LEASE_LOST"
        with pytest.raises(MediaWorkflowError) as err:
            await left.checkpoint(old, "scan", {})
        assert err.value.code == "LEASE_LOST"
        with pytest.raises(MediaWorkflowError) as err:
            await left.heartbeat(old, now, 50)
        assert err.value.code == "LEASE_LOST"
        await right.finish(fresh, "succeeded", {"files": 1})
    finally:
        await left.close()
        await right.close()


async def test_queue_delayed_and_history_use_execution_order(tmp_path):
    from services.media_workflows.db import Db
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    now = 100
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: now)
    try:
        low = await jobs.create(command("low"))
        now += 1
        high = await jobs.create(command("high", priority=90))
        page = await jobs.list(view="queue", limit=1)
        assert page["items"][0]["job_id"] == high.job_id
        assert page["items"][0]["queue_position"] == 1
        second = await jobs.list(view="queue", limit=1, cursor=page["next_cursor"])
        assert second["items"][0]["job_id"] == low.job_id
        assert second["items"][0]["queue_position"] == 2
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.list(view="history", cursor=page["next_cursor"])
        assert err.value.code == "VALIDATION_ERROR"
        high_claim = await jobs.claim("worker", now, 100)
        assert high_claim is not None and high_claim.job_id == high.job_id
        await jobs.transition(high_claim, "waiting_retry", available_at_ms=120)
        delayed = await jobs.list(view="delayed")
        assert [job["job_id"] for job in delayed["items"]] == [high.job_id]
        await db.execute("UPDATE mw_runtime_control SET queue_paused=1")
        assert (await jobs.list(view="queue"))["items"] == []
        assert await jobs.claim("worker", now, 100) is None
        await db.execute("UPDATE mw_runtime_control SET queue_paused=0")
        now = 120
        high_claim = await jobs.claim("worker", now, 100)
        assert high_claim is not None and high_claim.job_id == high.job_id
        low_claim = await jobs.claim("worker", now, 100)
        assert low_claim is not None and low_claim.job_id == low.job_id
        await jobs.finish(low_claim, "succeeded", {})
        now += 1
        await jobs.finish(high_claim, "succeeded", {})
        assert [job["job_id"] for job in (await jobs.list(view="history"))["items"]] == [high.job_id, low.job_id]
    finally:
        await db.close()


async def test_operator_actions_use_revisions_and_cancel_fences_late_callback(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    jobs = await JobStore.open(path, clock=lambda: 100)
    try:
        entry = await jobs.create(command("entry"))
        prioritized = await jobs.reprioritize(entry.job_id, entry.revision, 99)
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.cancel(entry.job_id, entry.revision)
        assert err.value.code == "REVISION_CONFLICT"
        claim = await jobs.claim("worker", 100, 100)
        assert claim is not None
        current = await jobs.get(entry.job_id)
        assert current["revision"] > prioritized.revision
        cancel = await jobs.cancel(entry.job_id, current["revision"])
        assert cancel.state == "cancel_requested"
        assert await jobs.cancel(entry.job_id, current["revision"]) == cancel
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.finish(claim, "succeeded", {})
        assert err.value.code == "LEASE_LOST"
        assert (await jobs.get(entry.job_id))["state"] == "cancel_requested"
    finally:
        await jobs.close()


@pytest.mark.parametrize("stopped", ["waiting_review", "partial_success"])
async def test_file_effects_survive_reentry_and_follow_new_verification(tmp_path, stopped):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "effects.db"
    await apply_migrations(path)
    jobs = await JobStore.open(path)
    try:
        entry = await jobs.create(command("counts", kind="strm.generate"))
        claim = await jobs.claim("first", jobs.clock(), 60_000)
        # Older jobs retain file counts only in their result.
        await jobs.transition(claim, stopped, {"verified_files": 3, "committed_artifacts": 1, "changed": 1})
        prior = await jobs.get(entry.job_id)
        if stopped == "waiting_review":
            await jobs.resume(entry.job_id, prior["revision"], "reviewed")
        else:
            await jobs.retry(entry.job_id, prior["revision"])
        assert (await jobs.get(entry.job_id))["effects"] == {"verified_files": 3, "committed_artifacts": 1, "unknown_operations": 0}
        active = await jobs.claim("next", jobs.clock(), 60_000)
        latest = {"verified_files": 2, "committed_artifacts": 2}
        await jobs.checkpoint(active, f"write.{active.attempt_no}", latest)
        assert (await jobs.list())["items"][0]["effects"] == {**latest, "unknown_operations": 0}
        await jobs.finish(active, "succeeded", latest)
        assert (await jobs.get(entry.job_id))["effects"] == {**latest, "unknown_operations": 0}
    finally:
        await jobs.close()


async def test_resume_waiting_review_requires_revision_and_nonempty_reason(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    jobs = await JobStore.open(path, clock=lambda: 100)
    try:
        entry = await jobs.create(command("entry"))
        claim = await jobs.claim("worker", 100, 100)
        assert claim is not None
        await jobs.transition(claim, "waiting_review")
        review = await jobs.get(entry.job_id)
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.resume(entry.job_id, review["revision"] - 1, "reviewed")
        assert err.value.code == "REVISION_CONFLICT"
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.resume(entry.job_id, review["revision"], " ")
        assert err.value.code == "VALIDATION_ERROR"
        resumed = await jobs.resume(entry.job_id, review["revision"], "reviewed")
        assert resumed.state == "queued" and resumed.attempt_no == 1
    finally:
        await jobs.close()


async def test_confirmed_analysis_resume_replaces_input_and_clears_review_error(tmp_path):
    from services.media_workflows.db import Db
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    try:
        entry = await jobs.create(command("execution", kind="plan.execute", priority=90, payload={"analysis_ref": {"analysis_id": "analysis", "revision": 1}}))
        analysis = await jobs.create(command("analysis", kind="library.analyze"))
        claim = await jobs.claim("old", 100, 100)
        assert claim is not None and claim.job_id == entry.job_id
        await jobs.transition(claim, "waiting_review", code="ANALYSIS_REVIEW_REQUIRED")
        waiting = await jobs.get(entry.job_id)
        await db.execute(
            "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) "
            "VALUES ('drive','pan115','principal','ref','verified',100)"
        )
        await db.execute(
            "INSERT INTO mw_snapshots(snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms) "
            "VALUES ('snapshot',?,'drive','root','{}','complete',100)",
            (analysis.job_id,),
        )
        await db.execute(
            "INSERT INTO mw_analyses(analysis_id,job_id,snapshot_id,state,revision,confirmed_revision,created_at_ms) "
            "VALUES ('analysis',?,'snapshot','complete',2,2,100)",
            (analysis.job_id,),
        )
        with pytest.raises(MediaWorkflowError) as err:
            await jobs.resume(entry.job_id, waiting["revision"], "reviewed", analysis_ref={"analysis_id": "analysis", "revision": 1})
        assert err.value.code == "ANALYSIS_REVIEW_REQUIRED"
        new_ref = {"analysis_id": "analysis", "revision": 2}
        resumed = await jobs.resume(entry.job_id, waiting["revision"], "reviewed", analysis_ref=new_ref)
        assert (await jobs.get(resumed.job_id))["error"] is None
        new_claim = await jobs.claim("new", 100, 100)
        assert new_claim is not None and new_claim.job_id == entry.job_id
        assert (await jobs.execution_details(new_claim))["input"]["analysis_ref"] == new_ref
    finally:
        await db.close()
