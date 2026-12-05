import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware

from admin.routes_base import get_admin_user
from admin.routes_media_task_center import router
from application.usecases.media_workflows.jobs import JobCommands
from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.dedup.services.scanner import MediaScanner
from services.dedup.stores.task_store import TaskStore
from services.media_workflows.db import Db
from services.media_workflows.jobs.task_center import DedupTaskCenter, RapidTaskCenter, TaskCenter
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.events import EventStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch
from tests.unit.netdisk_rapid.test_task_service_lifecycle import service as rapid_service


@pytest_asyncio.fixture
async def media_db_path(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    return path


@asynccontextmanager
async def task_client(path, engine, adapter, actor="test"):
    db = await Db.open(path)
    try:
        jobs = JobStore(db)
        commands = JobCommands(jobs, IdempotencyStore(db, MediaSecretVault.open(path)))
        center = TaskCenter(jobs, commands, **{engine: adapter})
        app = FastAPI()
        app.include_router(router)
        if actor is None:
            app.add_middleware(SessionMiddleware, secret_key="isolated-task-center-test")
        else:
            app.dependency_overrides[get_admin_user] = lambda: actor
        app.state.media_workflows = SimpleNamespace(backend_instance_id="native:test", require_ready=lambda: None, task_center=center, events=EventStore(db))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client
    finally:
        await db.close()


async def external_tasks(engine, action, monkeypatch):
    if engine == "dedup":
        store = TaskStore()
        monkeypatch.setattr("services.dedup.services.scanner.get_clean_runtime", lambda: SimpleNamespace(account_identity="test"))
        scanner = MediaScanner(task_store=store, incremental_store=object(), strm_catalog_builder=object(), provenance_resolver=object())
        ids = [(await store.create_task()).task_id for _ in range(2)]
        return DedupTaskCenter(scanner, store), store, ids
    service, store, _ = await rapid_service()
    ids = [(await service.submit_openlist_path(path=name, target_cid="0", target_type="115_normal")).task_id for name in ("/a.mkv", "/b.mkv")]
    if action == "retry":
        for task_id in ids:
            await store.update_task(task_id, TransferTaskPatch(status=TaskStatus.FAILED))
    return RapidTaskCenter(service), store, ids


async def versions(client, engine):
    listing = await client.get(f"/api/media/task-center/{engine}")
    assert listing.status_code == 200, listing.text
    return {item["task_id"]: item["version"] for item in listing.json()["data"]["items"]}


async def send(client, engine, task_id, action, version, key="one-key"):
    return await client.post(f"/api/media/task-center/{engine}/{task_id}/{action}", json={"expected_version": version}, headers={"Idempotency-Key": key})


@pytest.mark.asyncio
async def test_missing_rapid_task_keeps_the_owner_error_for_direct_calls_and_http_not_found_for_keyed_calls(media_db_path, monkeypatch):
    adapter, _, _ = await external_tasks("rapid", "retry", monkeypatch)
    with pytest.raises(NetdiskRapidError) as direct:
        await TaskCenter(None, None, rapid=adapter).action("rapid", "absent", "retry", "irrelevant")
    assert direct.value.code == "TASK_NOT_FOUND"
    async with task_client(media_db_path, "rapid", adapter) as client:
        for _ in range(2):
            response = await send(client, "rapid", "absent", "retry", "irrelevant")
            assert response.status_code == 404 and response.json()["error"]["code"] == "NOT_FOUND", response.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("engine", "action"), [("dedup", "cancel"), ("rapid", "cancel"), ("rapid", "retry")])
async def test_confirmed_task_action_replays_across_reopen_and_binds_entire_request(media_db_path, monkeypatch, engine, action):
    adapter, store, (first, second) = await external_tasks(engine, action, monkeypatch)
    async with task_client(media_db_path, engine, adapter) as client:
        initial = await versions(client, engine)
        original = await send(client, engine, first, action, initial[first])
        assert original.status_code == 200, original.text
        receipt = original.json()["data"]

    async with task_client(media_db_path, engine, adapter) as client:
        replay = await send(client, engine, first, action, initial[first])
        assert replay.status_code == 200 and replay.json()["data"] == receipt, replay.text
        for task_id, requested, version in (
            (second, action, initial[second]),
            (first, "retry" if action == "cancel" else "cancel", initial[first]),
            (first, action, "changed-version"),
        ):
            conflict = await send(client, engine, task_id, requested, version)
            assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT", conflict.text
        expected = "failed" if action == "retry" else "pending"
        assert (await store.get_task(second)).status == expected
        if engine == "rapid":
            attempts = await store.list_attempts(first)
            assert [item.phase for item in attempts].count(action) == 1

    async with task_client(media_db_path, engine, adapter, actor="another-admin") as other:
        independent = await send(other, engine, second, action, initial[second])
        assert independent.status_code == 200, independent.text
    async with task_client(media_db_path, engine, None) as unavailable:
        saved = await send(unavailable, engine, first, action, initial[first])
        assert saved.status_code == 200 and saved.json()["data"] == receipt
        other_engine = "dedup" if engine == "rapid" else "rapid"
        different_engine = await send(unavailable, other_engine, first, action, initial[first])
        assert different_engine.status_code == 409 and different_engine.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT", different_engine.text
    async with task_client(media_db_path, engine, adapter, actor=None) as anonymous:
        denied = await send(anonymous, engine, first, action, initial[first])
        assert denied.status_code == 401, denied.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("engine", "action"), [("dedup", "cancel"), ("rapid", "retry")])
@pytest.mark.parametrize("owner_lost_record", [False, True], ids=["connection-lost", "record-lost"])
async def test_external_action_with_lost_ack_survives_restart_without_another_dispatch(media_db_path, monkeypatch, engine, action, owner_lost_record):
    adapter, store, (task_id, other_id) = await external_tasks(engine, action, monkeypatch)
    owner = adapter.scanner if engine == "dedup" else adapter.facade
    method = f"{action}_task"
    perform = getattr(owner, method)
    calls = []

    async def lost_ack(target):
        calls.append(target)
        await perform(target)
        if owner_lost_record:
            raise MediaWorkflowError("NOT_FOUND", "owner lost its record after applying the action")
        raise OSError("test dropped the executor receipt")

    monkeypatch.setattr(owner, method, lost_ack)
    async with task_client(media_db_path, engine, adapter) as client:
        initial = await versions(client, engine)
        first = await send(client, engine, task_id, action, initial[task_id])
        assert first.status_code == 409 and first.json()["error"]["code"] == "OPERATION_OUTCOME_UNKNOWN", first.text
    async with task_client(media_db_path, engine, adapter) as reopened:
        replay = await send(reopened, engine, task_id, action, initial[task_id])
        assert replay.status_code == 409 and replay.json()["error"]["code"] == "OPERATION_OUTCOME_UNKNOWN", replay.text
        conflict = await send(reopened, engine, other_id, action, initial[other_id])
        assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT", conflict.text
    assert calls == [task_id]
    assert (await store.get_task(task_id)).status == ("cancelled" if engine == "dedup" else "pending")


@pytest.mark.asyncio
async def test_media_receipt_commit_failure_preserves_the_dispatch_after_reopen(media_db_path, monkeypatch):
    adapter, store, (task_id, _) = await external_tasks("dedup", "cancel", monkeypatch)
    db = await Db.open(media_db_path)
    cancel = adapter.scanner.cancel_task
    calls = []

    async def lose_local_commit(target):
        calls.append(target)
        done = await cancel(target)
        await db.execute("CREATE TRIGGER fail_new_receipt BEFORE INSERT ON mw_idempotency BEGIN SELECT RAISE(ABORT, 'receipt storage unavailable'); END")
        return done

    monkeypatch.setattr(adapter.scanner, "cancel_task", lose_local_commit)
    try:
        async with task_client(media_db_path, "dedup", adapter) as client:
            initial = await versions(client, "dedup")
            first = await send(client, "dedup", task_id, "cancel", initial[task_id])
            assert first.status_code == 409 and first.json()["error"]["code"] == "OPERATION_OUTCOME_UNKNOWN", first.text
        await db.execute("DROP TRIGGER fail_new_receipt")
        async with task_client(media_db_path, "dedup", adapter) as reopened:
            replay = await send(reopened, "dedup", task_id, "cancel", initial[task_id])
            assert replay.status_code == 409 and replay.json()["error"]["code"] == "OPERATION_OUTCOME_UNKNOWN", replay.text
        assert calls == [task_id]
        assert (await store.get_task(task_id)).status == "cancelled"
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_concurrent_requests_on_separate_media_connections_dispatch_only_once(media_db_path, monkeypatch):
    adapter, _, (task_id, other_id) = await external_tasks("rapid", "retry", monkeypatch)
    service = adapter.facade
    entered, release = asyncio.Event(), asyncio.Event()
    retry = service.retry_task
    calls = []

    async def delayed_retry(target):
        calls.append(target)
        entered.set()
        await release.wait()
        return await retry(target)

    monkeypatch.setattr(service, "retry_task", delayed_retry)
    async with task_client(media_db_path, "rapid", adapter) as first, task_client(media_db_path, "rapid", RapidTaskCenter(service)) as second:
        initial = await versions(first, "rapid")
        in_flight = asyncio.create_task(send(first, "rapid", task_id, "retry", initial[task_id]))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            duplicate = await asyncio.wait_for(send(second, "rapid", task_id, "retry", initial[task_id]), timeout=2)
            assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] in {"OPERATION_OUTCOME_UNKNOWN", "IDEMPOTENCY_IN_PROGRESS"}, (
                duplicate.text
            )
            conflict = await send(second, "rapid", other_id, "retry", initial[other_id])
            assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT", conflict.text
        finally:
            release.set()
            committed = await in_flight
        replay = await send(second, "rapid", task_id, "retry", initial[task_id])
        assert committed.status_code == replay.status_code == 200
        assert committed.json()["data"] == replay.json()["data"]
    assert calls == [task_id]


@pytest.mark.asyncio
@pytest.mark.parametrize("engine", ["rapid", "dedup"])
async def test_task_center_reads_current_detail_from_the_owning_engine(media_db_path, monkeypatch, engine):
    adapter, _, (task_id, _) = await external_tasks(engine, "cancel", monkeypatch)
    async with task_client(media_db_path, engine, adapter) as client:
        original = (await versions(client, engine))[task_id]
        route = f"/api/media/task-center/{engine}/{task_id}"
        detail = await client.get(route)
        assert detail.status_code == 200, detail.text
        data = detail.json()["data"]
        assert (data["task_id"], data["engine"], data["version"]) == (task_id, engine, original)
        cancelled = await send(client, engine, task_id, "cancel", original)
        assert cancelled.status_code == 200, cancelled.text

    async with task_client(media_db_path, engine, adapter) as client:
        detail = await client.get(route)
        assert detail.status_code == 200, detail.text
        assert detail.json()["data"]["native_state"] == "cancelled"
        missing = await client.get(f"/api/media/task-center/{engine}/absent")
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND", missing.text
    async with task_client(media_db_path, engine, None) as client:
        unavailable = await client.get(route)
        assert unavailable.status_code == 503 and unavailable.json()["error"]["code"] == "MEDIA_TASK_ENGINE_UNAVAILABLE", unavailable.text
