from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.idempotency import IdempotencyStore
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.outbox import OutboxStore
from services.media_workflows.stores.schedules import ScheduleStore
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


async def make_commands(strm_db, **kwargs):
    from application.usecases.media_workflows.subscriptions import SubscriptionUsecase
    from services.media_workflows.stores.subscriptions import SubscriptionStore

    db, secrets, path = strm_db
    config = ConfigStore(db)
    async with db.transaction() as tx:
        await config.update_in(tx, 1, {"search": {"sources": [{"id": "crawler", "enabled": True}, {"id": "manual", "enabled": True}]}}, "admin:test")
    jobs = JobStore(db)
    drive = FakeDrive()
    drive.add(CloudEntry("binding", "root", "0", "Root", True, 0, None, None, None))
    store = SubscriptionStore(db)
    kwargs.setdefault("source_available", lambda _source: True)
    return SubscriptionUsecase(
        db,
        store,
        jobs,
        IdempotencyStore(db, MediaSecretVault.open(path)),
        ScheduleStore(db),
        secrets,
        drive,
        outbox=OutboxStore(db),
        job_available=lambda _kind: True,
        **kwargs,
    )


def tv():
    return {
        "media_type": "tv",
        "tmdb_id": 99,
        "title": "Show",
        "target": {"binding_id": "binding", "root_id": "root"},
        "selection": {"mode": "explicit", "seasons": [1]},
    }


@pytest.mark.asyncio
async def test_crud_scope_and_frozen_job_from_normal_routes(strm_db):
    from admin.routes_base import get_admin_user
    from admin.routes_media_subscriptions import router

    commands = await make_commands(strm_db)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(
        backend_instance_id="native:test",
        require_ready=lambda: None,
        subscription_commands=commands,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        headers = {"Idempotency-Key": "create"}
        response = await client.post("/api/media/subscriptions", json=tv(), headers=headers)
        assert response.status_code == 201, response.text
        subscription = response.json()["data"]["subscription"]
        ref = f"/api/media/subscriptions/{subscription['subscription_id']}"
        assert subscription["owner_key"] == "library:default" and subscription["created_by"] == "admin:test"
        assert (await client.post("/api/media/subscriptions", json=tv(), headers=headers)).json()["data"] == response.json()["data"]
        duplicate = await client.post("/api/media/subscriptions", json=tv(), headers={"Idempotency-Key": "dupe"})
        assert duplicate.status_code == 409 and duplicate.json()["error"]["code"] == "SUBSCRIPTION_EXISTS"
        receipt = await client.post(ref + "/run", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
        assert receipt.status_code == 202, receipt.text
        changed = await client.patch(
            ref, json={"expected_revision": 1, "selection": {"mode": "explicit", "seasons": [0, 2]}}, headers={"Idempotency-Key": "patch"}
        )
        assert changed.status_code == 200, changed.text
        assert changed.json()["data"]["selection"]["seasons"] == [0, 2]
        body = await commands.db.fetchone("SELECT json_extract(input_json,'$.subscription.selection.seasons') FROM mw_jobs WHERE kind='subscription.run'")
        assert body[0] == "[1]"
        archived = await client.delete(ref, params={"expected_revision": 2}, headers={"Idempotency-Key": "archive"})
        assert archived.status_code == 409 and archived.json()["error"]["code"] == "JOB_ALREADY_ACTIVE", archived.text


def operator():
    from application.usecases.media_workflows import LIBRARY_OWNER
    from domain.media_workflows.models import MediaActor

    return MediaActor("admin:test", True, frozenset({LIBRARY_OWNER}))


@pytest.mark.asyncio
@pytest.mark.parametrize(("action", "initial", "updated"), [("resume", "paused", "active"), ("pause", "active", "paused"), ("archive", "active", "archived")])
async def test_batch_lifecycle_edits_only_selected_current_revisions(strm_db, action, initial, updated):
    from admin.routes_base import get_admin_user
    from admin.routes_media_subscriptions import router

    commands = await make_commands(strm_db)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(backend_instance_id="native:test", require_ready=lambda: None, subscription_commands=commands)
    path = "/api/media/subscriptions"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        rows = []
        for number in range(1, 5):
            created = await client.post(path, json={**tv(), "tmdb_id": number, "lifecycle": initial}, headers={"Idempotency-Key": f"create-{number}"})
            assert created.status_code == 201, created.text
            rows.append(created.json()["data"]["subscription"])
        first, stale, last, unselected = [row["subscription_id"] for row in rows]
        changed = await client.patch(f"{path}/{stale}", json={"expected_revision": 1, "title": "New title"}, headers={"Idempotency-Key": "change-title"})
        assert changed.status_code == 200 and changed.json()["data"]["revision"] == 2, changed.text

        response = await client.post(
            f"{path}/batch-{action}",
            json={"items": [{"subscription_id": item, "expected_revision": 1} for item in (first, stale, last)]},
            headers={"Idempotency-Key": "batch-edit"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["items"] == [
            {"subscription_id": first, "status": "updated", "revision": 2},
            {"subscription_id": stale, "status": "failed", "reason": "REVISION_CONFLICT"},
            {"subscription_id": last, "status": "updated", "revision": 2},
        ]
        replay = await client.post(f"{path}/batch-{action}", content=response.request.content, headers=response.request.headers)
        assert replay.status_code == 200 and replay.json()["data"] == response.json()["data"]
        changed_batch = await client.post(
            f"{path}/batch-{action}",
            json={"items": [{"subscription_id": unselected, "expected_revision": 1}]},
            headers={"Idempotency-Key": "batch-edit"},
        )
        assert changed_batch.status_code == 409 and changed_batch.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
        for item, state, revision in ((first, updated, 2), (stale, initial, 2), (last, updated, 2), (unselected, initial, 1)):
            response = await client.get(f"{path}/{item}")
            assert response.status_code == 200, response.text
            current = response.json()["data"]
            assert (current["lifecycle"], current["revision"]) == (state, revision), current


@pytest.mark.asyncio
async def test_batch_keeps_preexisting_leaf_receipts_and_rolls_back_if_the_batch_receipt_fails(strm_db):
    import hashlib
    import sqlite3

    commands = await make_commands(strm_db)
    actor = operator()
    items = []
    for tmdb_id in (17, 18):
        row = (await commands.create(actor, {**tv(), "tmdb_id": tmdb_id, "lifecycle": "active"}, str(tmdb_id)))["subscription"]
        items.append({"subscription_id": row["subscription_id"], "expected_revision": row["revision"]})
    first, second = (item["subscription_id"] for item in items)
    old_leaf_key = hashlib.sha256(f"batch-key:{first}".encode()).hexdigest()
    await commands.pause(actor, first, 1, old_leaf_key)
    await commands.db.execute(
        """CREATE TRIGGER reject_batch_receipt BEFORE UPDATE ON mw_idempotency
           WHEN NEW.operation='subscription.batch_edit' AND NEW.state='completed'
           BEGIN SELECT RAISE(ABORT,'receipt unavailable'); END"""
    )
    with pytest.raises(sqlite3.IntegrityError, match="receipt unavailable"):
        await commands.batch_edit(actor, "pause", items, "batch-key")
    assert (await commands.get(actor, second))["revision"] == 1
    await commands.db.execute("DROP TRIGGER reject_batch_receipt")
    result = await commands.batch_edit(actor, "pause", items, "batch-key")
    assert result["items"] == [{"subscription_id": ident, "status": "updated", "revision": 2} for ident in (first, second)]
    assert await commands.batch_edit(actor, "pause", items, "batch-key") == result


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["resume", "run"])
async def test_binding_retired_during_target_verification_rejects_new_work(strm_db, monkeypatch, action):
    from domain.media_workflows.errors import MediaWorkflowError

    commands = await make_commands(strm_db)
    actor = operator()
    lifecycle = "paused" if action == "resume" else "active"
    row = (await commands.create(actor, {**tv(), "lifecycle": lifecycle}, "new"))["subscription"]
    verify = commands.drive.verify_binding

    async def retire(binding_id):
        result = await verify(binding_id)
        await commands.db.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id=?", (binding_id,))
        return result

    monkeypatch.setattr(commands.drive, "verify_binding", retire)
    with pytest.raises(MediaWorkflowError) as rejected:
        await getattr(commands, action)(actor, row["subscription_id"], row["revision"], "retire")
    assert rejected.value.code == "ACCOUNT_IDENTITY_CHANGED"
    assert (await commands.get(actor, row["subscription_id"]))["lifecycle"] == lifecycle
    assert (await commands.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='subscription.run'"))[0] == 0


@pytest.mark.asyncio
async def test_batch_freezes_active_rows_and_preserves_per_item_outcomes(strm_db):
    from services.media_workflows.jobs.registry import JobOutcome, JobRegistry
    from services.media_workflows.jobs.runner import JobRunner

    commands = await make_commands(strm_db)
    actor = operator()
    owned = {}
    for number in range(1, 5):
        payload = {**tv(), "tmdb_id": number, "title": f"Show {number}"}
        if number == 3:
            payload["policy"] = {"space_guard": {"enabled": True, "min_free_bytes": 1024}}
        if number == 4:
            payload["lifecycle"] = "paused"
        owned[number] = (await commands.create(actor, payload, str(number)))["subscription"]
    original = await commands.run(actor, owned[1]["subscription_id"], 1, "run")
    registry = JobRegistry()
    commands.register(registry)

    async def wait_external(execution):
        return JobOutcome("waiting_external", available_at_ms=execution.store.clock() + 60_000)

    registry.register("subscription.run", wait_external)
    runner = JobRunner(commands.jobs, registry, worker_id="batch", lease_ms=60_000, heartbeat_ms=1000)
    assert await runner.run_once()
    batch = await commands.batch_run(actor, "batch-key")
    await commands.pause(actor, owned[2]["subscription_id"], 1, "pause-after")
    commands.drive.free_bytes = 0
    newest = (await commands.create(actor, {**tv(), "tmdb_id": 20}, "late"))["subscription"]
    assert await runner.run_once()
    outcomes = {item["subscription_id"]: item for item in (await commands.batch_items(actor, batch.job_id))["items"]}
    assert outcomes[owned[1]["subscription_id"]]["child_job_id"] == original.job_id
    assert outcomes[owned[1]["subscription_id"]]["status"] == "reused"
    assert outcomes[owned[2]["subscription_id"]]["status"] == "skipped"
    assert outcomes[owned[3]["subscription_id"]]["reason"] == "TARGET_SPACE_LOW"
    assert {newest["subscription_id"], owned[4]["subscription_id"]}.isdisjoint(outcomes)
    assert (await commands.batch_run(actor, "batch-key")).job_id == batch.job_id
    finished = await commands.jobs.get(batch.job_id)
    assert finished["state"] == "partial_success"
    # 部分完成要有自己的错误码和原因，不能只给占位码 JOB_PARTIAL_SUCCESS
    assert finished["error"] == {"code": "SUBSCRIPTION_BATCH_PARTIAL", "message": "共 3 个订阅：1 个开始运行，1 个没能开始，1 个跳过"}


@pytest.mark.asyncio
async def test_sources_keep_stable_identity_and_invalidate_the_old_verification(strm_db):
    commands = await make_commands(strm_db)
    actor = operator()
    row = (await commands.create(actor, tv(), "create"))["subscription"]
    subscription_id = row["subscription_id"]
    url = "https://115.com/s/synthetic?password=hidden"
    added = await commands.add_source(actor, subscription_id, 1, url, "old", "add")
    source_id = added["source"]["source_id"]
    assert added["revision"] == 2 and "secret_ref" not in added["source"]
    assert await commands.store.record_source_validation(subscription_id, "library:default", source_id, 1, state="valid", checked_at_ms=10, next_check_at_ms=20)
    changed = await commands.update_source(actor, subscription_id, 2, source_id, {"password": "new"}, "replace")
    assert changed["source"]["source_id"] == source_id and changed["source"]["validation_state"] == "unchecked"
    assert not await commands.store.record_source_validation(
        subscription_id, "library:default", source_id, 1, state="invalid", checked_at_ms=12, next_check_at_ms=22
    )
    active = await commands.revalidate_source(actor, subscription_id, 3, source_id, "revalidate")
    assert (await commands.jobs.get(active.job_id))["kind"] == "subscription.search"
    persisted = await commands.db.fetchone("SELECT manual_sources_json FROM mw_subscriptions WHERE subscription_id=?", (subscription_id,))
    assert url not in persisted[0] and "password" not in persisted[0]
    await commands.remove_source(actor, subscription_id, 3, source_id, "remove")
    assert (await commands.sources(actor, subscription_id))["items"] == []


@pytest.mark.asyncio
async def test_aliyun_manual_route_deduplicates_aliases_but_keeps_sibling_folders(strm_db):
    from admin.routes_base import get_admin_user
    from admin.routes_media_subscriptions import router

    commands = await make_commands(strm_db)
    item = (await commands.create(operator(), {**tv(), "lifecycle": "paused", "policy": {"enable_rapid": True}}, "create"))["subscription"]
    root = f"/api/media/subscriptions/{item['subscription_id']}/sources"
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(backend_instance_id="native:test", require_ready=lambda: None, subscription_commands=commands)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        revision = item["revision"]
        added = []
        for key, link in (
            ("a", "https://www.alipan.com/s/share/folder/alpha"),
            ("b", "https://www.alipan.com/s/share/folder/beta"),
            ("alias", "https://www.aliyundrive.com/s/share/folder/alpha"),
            ("whole", "https://www.aliyundrive.com/s/share"),
        ):
            response = await client.post(root, json={"url": link, "expected_revision": revision}, headers={"Idempotency-Key": key})
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            added.append(data["source"]["source_id"])
            revision = data["revision"]
        rows = (await client.get(root)).json()["data"]["items"]
        assert {row["source_id"] for row in rows} == {added[0], added[1], added[3]}
        assert len(rows) == 3 and added[0] == added[2]


@pytest.mark.asyncio
async def test_manual_source_revalidation_at_expiry_recovers_after_transient_timeout(strm_db, monkeypatch):
    from admin.routes_base import get_admin_user
    from admin.routes_media_subscriptions import router
    from application.usecases.media_workflows import search as search_module
    from integrations.media_workflows.search_expansion import SearchShareExpander
    from integrations.media_workflows.search_sources import BuiltinSearchSources
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.stores.events import timestamp

    class ShareListing:
        def __init__(self):
            self.calls = []

        async def page(self, credential, parent, cursor):
            self.calls.append((credential["share_code"], parent, cursor))
            if len(self.calls) == 2:
                raise TimeoutError
            return [{"id": "episode", "name": "Show.S01E01.mkv", "size": 100, "is_dir": False}], None, True

    commands = await make_commands(strm_db)
    db, secrets, _ = strm_db
    listing = ShareListing()
    now = [commands.jobs.clock()]
    commands.jobs.clock = lambda: now[0]
    monkeypatch.setattr(search_module, "wall_time_ms", commands.jobs.clock)
    search = search_module.SearchUsecase(
        ConfigStore(db),
        commands.jobs,
        commands.requests,
        secrets,
        builtin_sources=BuiltinSearchSources(secrets),
        expand_share=SearchShareExpander(secrets, listing).expand,
    )
    registry = JobRegistry()
    search.register(registry)
    runner = JobRunner(commands.jobs, registry, worker_id="source-test", lease_ms=60_000, heartbeat_ms=1000)
    actor = operator()
    item = (await commands.create(actor, {**tv(), "lifecycle": "paused"}, "create"))["subscription"]
    sub_id = item["subscription_id"]
    added = await commands.add_source(actor, sub_id, 1, "https://115.com/s/synthetic", None, "add")
    source_id = added["source"]["source_id"]
    sources_path = f"/api/media/subscriptions/{sub_id}/sources"
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(backend_instance_id="native:test", require_ready=lambda: None, subscription_commands=commands)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        job_ids = set()
        for key, job_state, source_state, reason, expiry_ms in (
            ("first", "succeeded", "valid", None, 86_400_000),
            ("expired", "partial_success", "transient", "SHARE_VERIFICATION_TIMEOUT", 300_000),
            ("recovered", "succeeded", "valid", None, 86_400_000),
        ):
            receipt = await client.post(
                f"{sources_path}/{source_id}/revalidate", json={"expected_revision": added["revision"]}, headers={"Idempotency-Key": key}
            )
            assert receipt.status_code == 202, receipt.text
            job_id = receipt.json()["data"]["job_id"]
            assert job_id not in job_ids
            job_ids.add(job_id)
            assert await runner.run_once()
            job = await commands.jobs.get(job_id)
            assert job["state"] == job_state and job["result"]["reason"] == reason, job
            response = await client.get(sources_path)
            assert response.status_code == 200, response.text
            (source,) = response.json()["data"]["items"]
            assert (source["source_id"], source["revision"], source["validation_state"], source["reason"]) == (source_id, 1, source_state, reason)
            assert source["checked_at"] == timestamp(now[0])
            assert source["next_check_at"] == timestamp(now[0] + expiry_ms)
            now[0] += expiry_ms
    assert listing.calls == [("synthetic", "0", None)] * 3


@pytest.mark.asyncio
async def test_manual_and_scheduled_runs_merge_and_require_handler(strm_db):
    import asyncio

    from services.media_workflows.jobs.scheduler import Scheduler

    commands = await make_commands(strm_db)
    actor = operator()
    row = (await commands.create(actor, {**tv(), "schedule": {"enabled": True, "cron": "* * * * *"}}, "create"))["subscription"]
    data = await commands.db.fetchone("SELECT next_run_at_ms FROM mw_schedules WHERE subject_id=?", (row["subscription_id"],))
    scheduler = Scheduler(commands.schedules, {"subscription": commands.schedule_in})
    receipt, count = await asyncio.gather(commands.run(actor, row["subscription_id"], 1, "manual"), scheduler.tick(data[0]))
    assert count == 1
    rows = await commands.db.fetchall("SELECT job_id FROM mw_jobs WHERE kind='subscription.run'")
    assert [item[0] for item in rows] == [receipt.job_id]
    assert (await commands.db.fetchone("SELECT job_id FROM mw_schedule_occurrences"))[0] == receipt.job_id
    commands.job_available = lambda _kind: False
    assert await scheduler.tick(data[0] + 60_000) == 0
    assert len(await commands.db.fetchall("SELECT job_id FROM mw_jobs WHERE kind='subscription.run'")) == 1


@pytest.mark.asyncio
async def test_scheduled_job_freezes_ready_source_account_generations(strm_db):
    import json

    from services.media_workflows.jobs.scheduler import Scheduler

    current = {"telegram_generation": 3, "re0_generation": 7}

    async def sources_in(tx, config):
        await tx.fetchone("SELECT singleton FROM mw_runtime_control")
        return {"readiness": {"crawler": "SEARCH_NOT_CONFIGURED", "tg_private": None, "re0": None}, **current}

    commands = await make_commands(strm_db, source_snapshot_in=sources_in)
    config = ConfigStore(commands.db)
    async with commands.db.transaction() as tx:
        await config.update_in(
            tx,
            2,
            {"search": {"sources": [{"id": "crawler", "enabled": True}, {"id": "tg_private", "enabled": True}, {"id": "re0", "enabled": True}]}},
            "admin:test",
        )
    actor = operator()
    row = (await commands.create(actor, {**tv(), "schedule": {"enabled": True, "cron": "* * * * *"}}, "create"))["subscription"]
    schedule = await commands.db.fetchone("SELECT next_run_at_ms FROM mw_schedules WHERE subject_id=?", (row["subscription_id"],))
    scheduler = Scheduler(commands.schedules, {"subscription": commands.schedule_in})
    assert await scheduler.tick(schedule[0]) == 1
    current.update(telegram_generation=4, re0_generation=8)
    replay = await commands.run(actor, row["subscription_id"], 1, "manual")
    job = await commands.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (replay.job_id,))
    old = json.loads(job[0])
    assert not replay.created
    assert old["effective_sources"] == ["tg_private", "re0"]
    assert old["telegram_generation"] == 3 and old["re0_generation"] == 7
    assert old["excluded_sources"] == [{"source_id": "crawler", "reason": "SEARCH_NOT_CONFIGURED"}]
