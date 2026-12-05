from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.dedup.models.scan import ScanTaskStatus
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


@pytest.mark.asyncio
async def test_task_center_routes_versioned_actions_to_only_one_engine(tmp_path):
    from application.usecases.media_workflows.jobs import JobCommands
    from services.media_workflows.jobs.task_center import DedupTaskCenter, TaskCenter

    class Dedup:
        state = ScanTaskStatus("dedup-task", status="running", created_at="2026-01-01T00:00:00Z")
        cancels = 0

        async def list_tasks(self, status=None, limit=100):
            return [self.state] if status is None or status == self.state.status else []

        async def get_task_status(self, task_id):
            return self.state if task_id == self.state.task_id else None

        async def cancel_task(self, task_id):
            assert task_id == self.state.task_id
            self.cancels += 1
            self.state = replace(self.state, status="cancelled")
            return True

    path = tmp_path / "task-center.db"
    await apply_migrations(path)
    db = await Db.open(path)
    try:
        context = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
        jobs = JobStore(db)
        commands = JobCommands(jobs, IdempotencyStore(db, MediaSecretVault.initialize(path)))
        native = await jobs.create(JobCommand("library.scan", "test", "test", {}, 1, "library:default", context))
        dedup = Dedup()
        center = TaskCenter(jobs, commands, dedup=DedupTaskCenter(dedup, dedup))
        summary = await center.summary({"limit": 5})
        assert len(summary["media"]["items"]) == len(summary["dedup"]["items"]) == 1
        assert summary["rapid"]["available"] is False
        assert summary["dedup"]["total"] is None
        native_item = summary["media"]["items"][0]
        dedup_item = summary["dedup"]["items"][0]
        with pytest.raises(MediaWorkflowError) as unsupported:
            await center.action("dedup", "dedup-task", "retry", dedup_item["version"])
        assert unsupported.value.code == "ACTION_NOT_SUPPORTED"
        await center.action("dedup", "dedup-task", "cancel", dedup_item["version"])
        with pytest.raises(MediaWorkflowError):
            await center.action("dedup", "dedup-task", "cancel", dedup_item["version"])
        assert dedup.cancels == 1 and (await jobs.get(native.job_id))["state"] == "queued"
        await center.action("media", native.job_id, "cancel", native_item["version"], context=context, key="cancel")
        assert (await jobs.get(native.job_id))["state"] == "cancelled"
        assert dedup.cancels == 1
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_task_history_durations_and_definition_schedule_are_read_through_their_http_routes(strm_db, tmp_path):
    from admin.routes_base import get_admin_user
    from admin.routes_media_plans import router as definitions_router
    from admin.routes_media_strm import router as strm_router
    from admin.routes_media_subscriptions import router as subscriptions_router
    from admin.routes_media_task_center import router as task_router
    from application.usecases.media_workflows.jobs import JobCommands
    from services.media_workflows.jobs.task_center import TaskCenter
    from services.media_workflows.stores.strm import StrmProfile, StrmStore
    from tests.integration.media_workflows.test_subscription_api import make_commands, operator, tv

    commands = await make_commands(strm_db)
    db, _, _ = strm_db
    jobs = commands.jobs
    start = int(datetime(2026, 11, 28, 8, tzinfo=UTC).timestamp() * 1000)
    now = start
    jobs.clock = lambda: now
    store = StrmStore(db)
    schedule = {"enabled": True, "cron": "0 * * * *", "timezone": "UTC"}
    profile = await store.create(
        StrmProfile(
            name="Films", binding_id="binding", cloud_root_id="root", output_root=str(tmp_path), base_url="https://media.example.test", schedule=schedule
        )
    )
    profile_id = profile["profile_id"]
    async with db.transaction() as tx:
        await commands.schedules.upsert_in(tx, "strm_profile", profile_id, schedule["cron"], schedule["timezone"], True, now_ms=start)
    actor = operator()
    active = (await commands.create(actor, {**tv(), "schedule": schedule}, "create-active"))["subscription"]
    paused = (await commands.create(actor, {**tv(), "tmdb_id": 100, "lifecycle": "paused", "schedule": schedule}, "create-paused"))["subscription"]
    sub_id = active["subscription_id"]

    context = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
    generation = await jobs.create(JobCommand("strm.generate", profile_id, "strm-job", {}, 2, "library:default", context))
    now = start + 2_000
    generation_claim = await jobs.claim("generator", now, 60_000)
    assert generation_claim is not None and generation_claim.job_id == generation.job_id
    now = start + 3_000
    subscription = await commands.run(actor, sub_id, active["revision"], "run-subscription")
    now = start + 4_000
    subscription_claim = await jobs.claim("subscription", now, 60_000)
    assert subscription_claim is not None and subscription_claim.job_id == subscription.job_id
    now = start + 5_000
    await jobs.finish(subscription_claim, "succeeded", {"outcome": "no_update"})
    now = start + 7_000
    await jobs.finish(generation_claim, "succeeded", {"committed_artifacts": 1})
    now = start + 9_000
    scan = await jobs.create(JobCommand("library.scan", "root", "scan", {}, 2, "library:default", context))
    scan_claim = await jobs.claim("scanner", now, 60_000)
    assert scan_claim is not None and scan_claim.job_id == scan.job_id
    now = start + 12_000

    app = FastAPI()
    for router in (task_router, definitions_router, strm_router, subscriptions_router):
        app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(
        backend_instance_id="native:test",
        require_ready=lambda: None,
        events=jobs.events,
        task_center=TaskCenter(jobs, JobCommands(jobs, commands.requests)),
        schedules=commands.schedules,
        strm_store=store,
        subscription_commands=commands,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:

        async def read(path):
            response = await client.get(f"/api/media/{path}")
            assert response.status_code == 200, response.text
            return response.json()["data"]

        history = (await read("task-center/media?view=history"))["items"]
        assert [row["task_id"] for row in history] == [generation.job_id, subscription.job_id]
        finished = history[0]
        assert finished["started_at"] == "2026-11-28T08:00:02.000Z"
        assert finished["finished_at"] == "2026-11-28T08:00:07.000Z"
        assert (finished["active_duration_ms"], finished["wall_duration_ms"]) == (5_000, 7_000)
        (running,) = (await read("task-center/media?state=running"))["items"]
        assert running["task_id"] == scan.job_id and running["finished_at"] is None
        assert (await read("task-definitions/summary")) == {
            "subscription": {"total": 2, "enabled": 1},
            "strm_profile": {"total": 1, "enabled": 1},
            "telegram_command": {"total": 0, "enabled": 0},
            "auto_transfer": {"available": True, "counts": {"enabled": 0, "total": 0}},
            "scheduled_organization": {"available": True, "counts": {"enabled": 0, "total": 0}},
        }
        read_profile = await read(f"strm-profiles/{profile_id}")
        assert (read_profile["last_job_id"], read_profile["last_run_at"], read_profile["last_outcome"], read_profile["next_run_at"]) == (
            generation.job_id,
            "2026-11-28T08:00:00.000Z",
            "succeeded",
            "2026-11-28T09:00:00.000Z",
        )
        read_subscription = await read(f"subscriptions/{sub_id}")
        assert (read_subscription["latest_job_id"], read_subscription["last_run_at"], read_subscription["last_outcome"], read_subscription["next_run_at"]) == (
            subscription.job_id,
            "2026-11-28T08:00:03.000Z",
            "no_update",
            "2026-11-28T09:00:00.000Z",
        )
        read_paused = await read(f"subscriptions/{paused['subscription_id']}")
        assert read_paused["latest_job_id"] is read_paused["next_run_at"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("limit", "status"), [(0, 422), (100, 200), (101, 200), (200, 200), (201, 422)])
async def test_jobs_and_task_center_accept_the_advertised_page_bound(media_client, limit, status):
    for path in ("jobs", "task-center/media", "task-center"):
        response = await media_client.get(f"/api/media/{path}", params={"limit": limit})
        assert response.status_code == status, (path, response.text)
        if status == 200 and path.startswith("task-center"):
            data = response.json()["data"]
            assert (data["media"] if path == "task-center" else data)["available"] is True
        if status == 422:
            error = response.json()["error"]
            assert error["code"] == "VALIDATION_ERROR"
            assert {"loc": ["query", "limit"], "type": "greater_than_equal" if limit == 0 else "less_than_equal"} in error["details"]["fields"]


@pytest.mark.asyncio
async def test_health_reports_queue_totals_and_persisted_recent_history(media_client):
    runtime = media_client.runtime
    jobs = runtime.jobs
    now = jobs.clock()
    jobs.clock = lambda: now
    context = CommandContext("admin:test", "admin_api", "req", "trace", runtime.backend_instance_id)

    async def create(name):
        return await jobs.create(JobCommand("library.scan", name, name, {}, 1, "library:default", context))

    async def read_health(client):
        response = await client.get("/api/media/health")
        assert response.status_code == 200, response.text
        return response.json()["data"]

    first = await create("first")
    first_claim = await jobs.claim("worker-one", now, 60_000)
    second = await create("second")
    second_claim = await jobs.claim("worker-two", now, 60_000)
    assert (first_claim.job_id, second_claim.job_id) == (first.job_id, second.job_id)
    now += 200
    await jobs.finish(second_claim, "failed", {"error_code": "SCAN_FAILED"})
    now += 300
    await jobs.finish(first_claim, "succeeded", {})
    await create("running")
    assert await jobs.claim("worker-three", now, 60_000)
    delayed = await create("delayed")
    delayed_claim = await jobs.claim("worker-delay", now, 60_000)
    assert delayed_claim.job_id == delayed.job_id
    await jobs.transition(delayed_claim, "waiting_retry", available_at_ms=now + 100_000)
    await create("ready")
    cancelled = await create("cancelled")
    now += 200
    await jobs.cancel(cancelled.job_id, cancelled.revision)

    health = await read_health(media_client)
    assert health["job_counts"] == {"queued": 1, "waiting_retry": 1, "running": 1, "failed": 1, "succeeded": 1, "cancelled": 1}
    assert [row["job_id"] for row in health["recent_history"]] == [cancelled.job_id, first.job_id, second.job_id]
    assert health["recent_history"][1]["active_duration_ms"] == 500

    reply = await media_client.patch(
        "/api/media/queue", json={"expected_revision": health["queue_revision"], "paused": True}, headers={"Idempotency-Key": "pause"}
    )
    assert reply.status_code == 200, reply.text
    paused = await read_health(media_client)
    assert paused["queue_paused"] is True
    assert paused["job_counts"] == health["job_counts"]
    assert paused["recent_history"] == health["recent_history"]


@pytest.mark.asyncio
async def test_task_center_native_detail_uses_persisted_attempts_and_owner_scope(media_client):
    jobs = media_client.runtime.jobs
    context = CommandContext("admin:test", "admin_api", "req", "trace", "native:test")
    native = await jobs.create(JobCommand("library.scan", "owned", "one", {}, 1, "library:default", context))
    foreign = await jobs.create(JobCommand("library.scan", "foreign", "two", {}, 1, "other-library", context))
    response = await media_client.get(f"/api/media/task-center/media/{native.job_id}")
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert detail["engine"] == "media" and detail["version"] == f"media:{native.job_id}:{native.revision}"
    assert len(detail["attempts"]) == 1
    hidden = await media_client.get(f"/api/media/task-center/media/{foreign.job_id}")
    assert hidden.status_code == 404 and hidden.json()["error"]["code"] == "NOT_FOUND", hidden.text
