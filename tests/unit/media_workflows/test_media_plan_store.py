import asyncio

import pytest
import pytest_asyncio

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand, PlanAction
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.jobs.registry import JobOutcome, JobRegistry
from services.media_workflows.jobs.runner import JobRunner
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore

_CONTEXT = CommandContext("admin:test", "admin_api", "request", "trace", "native:test")
_NOW = 1_000
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def repository(tmp_path):
    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    await db.execute(
        "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) VALUES ('pan','pan115','p','ref','verified',0)"
    )
    try:
        yield db, JobStore(db, clock=lambda: _NOW), IdempotencyStore(db, vault)
    finally:
        await db.close()


async def build(plans, jobs, tx, *, key="preview", kind="strm", owner="library:default", expires_at_ms=2_000, conflicts=()):
    preview = await jobs.create_in(tx, JobCommand("plan.build", "profile", key, {}, 1, owner, _CONTEXT))
    return await plans.create_in(
        tx,
        job_id=preview.job_id,
        kind=kind,
        binding_id="pan",
        config_revision=1,
        inputs={"profile_id": "profile", "selected": ["01", "02"]},
        actions=(
            PlanAction("a1", "write_strm", {"file_id": "01"}, {"name": "A.mkv"}, {"path": "A.strm"}, f"{key}:01", 1),
            PlanAction("a2", "skip", {"file_id": "02"}, {"name": "B.mkv"}, {}, f"{key}:02", 2, ("a1",)),
        ),
        conflicts=conflicts,
        expires_at_ms=expires_at_ms,
    )


async def test_plan_round_trips_frozen_inputs_order_dependencies_and_scope(repository):
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, _ = repository
    store = PlanStore(db)
    async with db.transaction() as tx:
        plan_id = await build(store, jobs, tx)
        assert await build(store, jobs, tx) == plan_id
    saved = await store.get(plan_id)
    assert saved["state"] == "ready"
    assert saved["inputs"] == {"profile_id": "profile", "selected": ["01", "02"]}
    assert len(saved["digest"]) == 64
    with pytest.raises(MediaWorkflowError) as wrong_owner:
        await store.get(plan_id, owner_key="library:other")
    assert wrong_owner.value.code == "NOT_FOUND"
    page = await store.actions(plan_id, limit=1)
    assert page["items"][0]["file_ref"] == {"file_id": "01"}
    assert page["items"][0]["before"] == {"name": "A.mkv"}
    assert page["items"][0]["after"] == {"path": "A.strm"}
    async with db.transaction() as tx:
        await store.action_state_in(tx, plan_id, "a1", "confirmed")
    next_page = await store.actions(plan_id, limit=1, cursor=page["next_cursor"])
    assert next_page["items"][0]["depends_on"] == ["a1"]
    assert next_page["next_cursor"] is None
    assert (await store.actions(plan_id))["items"][0]["state"] == "confirmed"
    assert (await store.get(plan_id))["digest"] == saved["digest"]
    with pytest.raises(MediaWorkflowError) as invalid:
        await store.actions(plan_id, cursor="arbitrary")
    assert invalid.value.code == "INVALID_CURSOR"


async def test_plan_command_replays_receipt_and_rejects_another_confirmation(repository):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, requests = repository
    store = PlanStore(db)

    async def handler(execution, plan):
        assert plan["plan_id"] == plan_id
        return JobOutcome("succeeded", {"plan_id": plan_id})

    dispatch = PlanDispatcher(store, strm=handler)
    commands = PlanCommands(store, jobs, requests, dispatch)
    async with db.transaction() as tx:
        plan_id = await build(store, jobs, tx)
        await tx.execute("UPDATE mw_jobs SET state='succeeded' WHERE kind='plan.build'")
    saved = await store.get(plan_id)

    async def execute(key, *, digest=saved["digest"]):
        return await commands.execute(_CONTEXT, key, plan_id, expected_revision=1, digest=digest)

    with pytest.raises(MediaWorkflowError) as invalid:
        await execute("changed", digest="invalid")
    assert invalid.value.code == "PLAN_STALE"
    first, second = await asyncio.gather(execute("same"), execute("same"))
    assert first == second
    assert first[0] == 202 and first[1]["created"] is True
    with pytest.raises(MediaWorkflowError) as duplicate:
        await execute("different")
    assert duplicate.value.code == "PLAN_NOT_READY"
    assert (await store.get(plan_id))["state"] == "executing"
    registry = JobRegistry()
    registry.register("plan.execute", dispatch.execute)
    runner = JobRunner(jobs, registry, worker_id="test", lease_ms=500, heartbeat_ms=100)
    assert await runner.run_once(_NOW)
    assert (await jobs.get(first[1]["job_id"]))["state"] == "succeeded"
    assert (await store.get(plan_id))["state"] == "complete"


async def test_plan_confirmation_rejects_expired_conflicting_and_out_of_scope_plans(repository):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, requests = repository
    store = PlanStore(db)

    async def unused(execution, plan):
        pytest.fail("A rejected plan was dispatched")

    commands = PlanCommands(store, jobs, requests, PlanDispatcher(store, strm=unused))
    async with db.transaction() as tx:
        expired = await build(store, jobs, tx, key="old", expires_at_ms=_NOW)
        conflict = await build(store, jobs, tx, key="conflict", conflicts=[{"code": "PATH_CONFLICT", "path": "A.strm"}])
        foreign = await build(store, jobs, tx, key="foreign", owner="library:other")
    for plan_id, code in ((expired, "PLAN_STALE"), (conflict, "PLAN_CONFLICT"), (foreign, "NOT_FOUND")):
        saved = await store.get(plan_id, owner_key="library:other" if plan_id == foreign else "library:default")
        with pytest.raises(MediaWorkflowError) as err:
            await commands.execute(_CONTEXT, plan_id, plan_id, expected_revision=1, digest=saved["digest"])
        assert err.value.code == code
    assert await db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='plan.execute'") is None


async def test_plan_deadline_is_rechecked_at_worker_start(repository):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, requests = repository
    store = PlanStore(db)
    async with db.transaction() as tx:
        plan_id = await build(store, jobs, tx, expires_at_ms=_NOW + 25)
        await tx.execute("UPDATE mw_jobs SET state='succeeded' WHERE kind='plan.build'")

    async def unused(execution, plan):
        pytest.fail("Expired plan was dispatched")

    dispatch = PlanDispatcher(store, strm=unused)
    commands = PlanCommands(store, jobs, requests, dispatch)
    saved = await store.get(plan_id)
    _, receipt = await commands.execute(_CONTEXT, "key", plan_id, expected_revision=1, digest=saved["digest"])
    registry = JobRegistry()
    registry.register("plan.execute", dispatch.execute)
    jobs.clock = lambda: _NOW + 25
    runner = JobRunner(jobs, registry, worker_id="test", lease_ms=500, heartbeat_ms=100)
    assert await runner.run_once()
    assert (await jobs.get(receipt["job_id"]))["error"]["code"] == "PLAN_STALE"
    assert (await store.get(plan_id))["state"] == "stale"


async def test_plan_api_requires_authorization_and_returns_paged_actions_and_receipt(repository):
    from types import SimpleNamespace

    import httpx
    from fastapi import FastAPI, HTTPException

    from admin.routes_base import get_admin_user
    from admin.routes_media_plans import router
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore
    from services.media_workflows.stores.schedules import ScheduleStore

    db, jobs, requests = repository
    store = PlanStore(db)

    async def handle(execution, plan):
        return None

    async with db.transaction() as tx:
        plan_id = await build(store, jobs, tx)

    app = FastAPI()
    app.state.media_workflows = SimpleNamespace(
        plans=store,
        plan_commands=PlanCommands(store, jobs, requests, PlanDispatcher(store, strm=handle)),
        schedules=ScheduleStore(db),
        require_ready=lambda: None,
        backend_instance_id="native:test",
    )

    def unauthorized():
        raise HTTPException(401)

    app.dependency_overrides[get_admin_user] = unauthorized
    app.include_router(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        base = f"/api/media/plans/{plan_id}"
        assert (await client.get(base)).status_code == 401
        app.dependency_overrides[get_admin_user] = lambda: "admin"
        summary = await client.get(base)
        assert summary.status_code == 200
        data = summary.json()["data"]
        assert data["kind"] == "strm" and data["summary"]["total_actions"] == 2
        assert data["expires_at"] == "1970-01-01T00:00:02.000Z"
        assert "inputs" not in data
        page = (await client.get(f"{base}/actions", params={"limit": 1})).json()["data"]
        assert page["items"][0]["kind"] == "write_strm"
        next_page = (await client.get(f"{base}/actions", params={"cursor": page["next_cursor"]})).json()["data"]
        assert next_page["items"][0]["depends_on"] == ["a1"]
        request = {"digest": data["digest"], "expected_revision": data["revision"]}
        assert (await client.post(f"{base}/execute", json=request)).status_code == 422
        receipt = await client.post(f"{base}/execute", json=request, headers={"Idempotency-Key": "plan:execute"})
        assert receipt.status_code == 202
        assert receipt.json()["data"]["state"] == "queued"
        definitions = (await client.get("/api/media/task-definitions/summary")).json()["data"]
        assert definitions["subscription"] == definitions["strm_profile"] == {"total": 0, "enabled": 0}
        assert definitions["auto_transfer"] == definitions["scheduled_organization"] == {"available": True, "counts": {"total": 0, "enabled": 0}}


async def test_analysis_correction_invalidates_execution_confirmation(repository):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, requests = repository
    plans = PlanStore(db)

    async def unused(execution, plan):
        pytest.fail("A stale plan was dispatched")

    async with db.transaction() as tx:
        prep = await jobs.create_in(tx, JobCommand("plan.build", "organize", "organize", {}, 1, "library:default", _CONTEXT))
        await tx.execute(
            """INSERT INTO mw_snapshots(snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms)
               VALUES ('snapshot',?,'pan','0','{}','complete',0)""",
            (prep.job_id,),
        )
        await tx.execute(
            """INSERT INTO mw_analyses(analysis_id,job_id,snapshot_id,state,revision,created_at_ms)
               VALUES ('analysis',?,'snapshot','complete',2,0)""",
            (prep.job_id,),
        )
        plan_id = await plans.create_in(
            tx,
            job_id=prep.job_id,
            kind="organize",
            binding_id="pan",
            config_revision=1,
            snapshot_id="snapshot",
            analysis_id="analysis",
            inputs={"analysis_revision": 2},
            actions=(),
        )
        await tx.execute("UPDATE mw_analyses SET revision=3 WHERE analysis_id='analysis'")
    saved = await plans.get(plan_id)
    commands = PlanCommands(plans, jobs, requests, PlanDispatcher(plans, organize=unused))
    with pytest.raises(MediaWorkflowError) as stale:
        await commands.execute(_CONTEXT, "key", plan_id, expected_revision=1, digest=saved["digest"])
    assert stale.value.code == "PLAN_STALE"


async def test_plan_control_dispatches_by_kind_after_execution_deadline(repository):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, requests = repository
    store = PlanStore(db)

    async def interrupted(execution, plan):
        return JobOutcome("reconciling", code="OPERATION_OUTCOME_UNKNOWN")

    checked = []

    async def reconcile(execution, plan):
        checked.append(plan["plan_id"])
        return JobOutcome("partial_success", {"verified": 1})

    dispatch = PlanDispatcher(store, strm=interrupted, strm_control=reconcile)
    async with db.transaction() as tx:
        plan_id = await build(store, jobs, tx, expires_at_ms=_NOW + 1)
        await tx.execute("UPDATE mw_jobs SET state='succeeded' WHERE kind='plan.build'")
    saved = await store.get(plan_id)
    _, receipt = await PlanCommands(store, jobs, requests, dispatch).execute(_CONTEXT, "key", plan_id, expected_revision=1, digest=saved["digest"])
    registry = JobRegistry()
    registry.register("plan.execute", dispatch.execute, control=dispatch.control)
    runner = JobRunner(jobs, registry, worker_id="test", lease_ms=500, heartbeat_ms=100)
    assert await runner.run_once()
    assert (await jobs.get(receipt["job_id"]))["state"] == "reconciling"
    jobs.clock = lambda: _NOW + 1
    assert await runner.run_once()
    assert checked == [plan_id]
    assert (await store.get(plan_id))["state"] == "partial"


async def test_snapshot_revision_change_invalidates_strm_plan(repository):
    from application.usecases.media_workflows.plans import PlanCommands, PlanDispatcher
    from services.media_workflows.stores.plans import PlanStore

    db, jobs, requests = repository
    store = PlanStore(db)
    async with db.transaction() as tx:
        prep = await jobs.create_in(tx, JobCommand("plan.build", "profile", "strm", {}, 1, "library:default", _CONTEXT))
        await tx.execute(
            """INSERT INTO mw_snapshots(snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms)
               VALUES ('snapshot',?,'pan','0','{}','complete',0)""",
            (prep.job_id,),
        )
        plan_id = await store.create_in(
            tx,
            job_id=prep.job_id,
            kind="strm",
            binding_id="pan",
            config_revision=1,
            snapshot_id="snapshot",
            inputs={"snapshot_revision": 1},
            actions=(),
        )
        await tx.execute("UPDATE mw_snapshots SET revision=2 WHERE snapshot_id='snapshot'")

    async def unused(execution, plan):
        pytest.fail("A stale plan was dispatched")

    saved = await store.get(plan_id)
    commands = PlanCommands(store, jobs, requests, PlanDispatcher(store, strm=unused))
    with pytest.raises(MediaWorkflowError) as stale:
        await commands.execute(_CONTEXT, "key", plan_id, expected_revision=1, digest=saved["digest"])
    assert stale.value.code == "PLAN_STALE"
