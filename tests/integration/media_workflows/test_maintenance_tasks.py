import pytest

from tests.media_workflows_support import advance_job

pytestmark = pytest.mark.asyncio


async def test_maintenance_api_exposes_durable_poster_definition(media_client):
    response = await media_client.post(
        "/api/media/maintenance-tasks",
        headers={"Idempotency-Key": "poster"},
        json={
            "kind": "library_poster_refresh",
            "name": "每日海报",
            "enabled": False,
            "cron": "0 4 * * *",
            "emby_server_ids": [],
        },
    )
    assert response.status_code == 201, response.text
    task = response.json()["data"]
    assert task["kind"] == "library_poster_refresh" and task["enabled"] is False
    assert task["next_run_at_ms"] is None
    listed = await media_client.get("/api/media/maintenance-tasks", params={"kind": "library_poster_refresh"})
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["items"] == [task]


class FakeMaintenance:
    def __init__(self):
        self.dispatched = []
        self.pending = False
        self.unknown = False
        self.fail = set()

    async def prepare(self, kind, targets, *, job_id):
        return [{**target, "operation": "recycle" if kind == "cloud_recycle_bin_clear" else "poster"} for target in targets]

    async def dispatch(self, operation, *, password=None):
        from domain.media_workflows.errors import MediaWorkflowError

        identity = operation.get("binding_id") or operation.get("server_id")
        self.dispatched.append((identity, password))
        if identity in self.fail:
            raise MediaWorkflowError("ACCOUNT_IDENTITY_CHANGED", "test account changed")
        if self.unknown:
            raise MediaWorkflowError("OPERATION_OUTCOME_UNKNOWN", "test response lost")
        return {"task_id": "task-" + identity}

    async def verify(self, operation, token):
        if self.unknown:
            return "unknown"
        return "pending" if self.pending else "confirmed"


async def _binding(client, name="binding", provider="pan115"):
    await client.runtime.db.execute(
        "INSERT INTO mw_bindings(binding_id,provider_id,principal_digest,credential_ref,state,created_at_ms) VALUES(?,?,?,'env','verified',1)",
        (name, provider, "principal-" + name),
    )
    return name


async def _create(client, *, provider="pan115", bindings=None, kind="cloud_recycle_bin_clear", enabled=False):
    payload = {"kind": kind, "name": "维护测试", "enabled": enabled, "cron": "0 3 * * *"}
    if kind == "cloud_recycle_bin_clear":
        payload.update(provider=provider, binding_ids=bindings or [])
    response = await client.post("/api/media/maintenance-tasks", headers={"Idempotency-Key": "create-" + kind}, json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _run(client, task, key="run"):
    response = await client.post(
        "/api/media/maintenance-tasks/" + task["task_id"] + "/runs", headers={"Idempotency-Key": key}, json={"expected_revision": task["revision"]}
    )
    assert response.status_code == 202, response.text
    return response.json()["data"]["job_id"]


async def test_recycle_password_is_encrypted_frozen_and_consumed_only_for_its_account(media_client):
    import json

    client = media_client
    binding = await _binding(client)
    adapter = FakeMaintenance()
    client.runtime.maintenance.adapter = adapter
    saved = await client.put(
        "/api/media/maintenance/recycle-passwords/" + binding, headers={"Idempotency-Key": "password"}, json={"expected_revision": 0, "password": "123456"}
    )
    assert saved.status_code == 200 and saved.json()["data"]["configured"], saved.text
    assert "123456" not in saved.text
    invalid = await client.put(
        "/api/media/maintenance/recycle-passwords/" + binding, headers={"Idempotency-Key": "bad-password"}, json={"expected_revision": 1, "password": "123"}
    )
    assert invalid.status_code == 422
    task = await _create(client, bindings=[binding])
    job_id = await _run(client, task)
    changed = await client.put(
        "/api/media/maintenance/recycle-passwords/" + binding, headers={"Idempotency-Key": "password-new"}, json={"expected_revision": 1, "password": "654321"}
    )
    assert changed.status_code == 200
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert job["state"] == "succeeded", job
    assert adapter.dispatched == [(binding, "123456")]
    rows = await client.runtime.db.fetchall("SELECT ciphertext_json FROM mw_secrets WHERE purpose='recycle_password'")
    assert all("123456" not in row[0] and "654321" not in row[0] for row in rows)
    inputs = (await client.runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (job_id,)))[0]
    assert "123456" not in inputs and "654321" not in inputs
    assert json.loads(inputs)["targets"][0]["binding_id"] == binding
    assert await _run(client, task) == job_id
    history = await client.get("/api/media/maintenance-tasks/" + task["task_id"] + "/history")
    assert history.json()["data"]["items"][0]["job_id"] == job_id


async def test_maintenance_pending_reopens_and_cancels_without_second_dispatch(media_client):
    client = media_client
    await _binding(client, provider="cloud189")
    adapter = FakeMaintenance()
    adapter.pending = True
    client.runtime.maintenance.adapter = adapter
    task = await _create(client, provider="cloud189")
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert job["state"] == "waiting_external", job
    assert len(adapter.dispatched) == 1
    await client.runtime.stop()
    await client.runtime.start()
    client.runtime.maintenance.adapter = adapter
    job = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    response = await client.post("/api/media/jobs/" + job_id + "/cancel", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "cancel"})
    assert response.status_code == 202, response.text
    adapter.pending = False
    assert await client.runtime.run_once(client.runtime.jobs.clock() + 1001)
    after = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert after["state"] == "cancelled", after
    assert len(adapter.dispatched) == 1
    receipts = await client.runtime.db.fetchall("SELECT state FROM mw_operation_receipts WHERE job_id=?", (job_id,))
    assert [row[0] for row in receipts] == ["confirmed"]


async def test_unknown_maintenance_send_requires_review_then_continues_without_resending(media_client):
    client = media_client
    await _binding(client)
    adapter = FakeMaintenance()
    adapter.unknown = True
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    current = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert current["state"] == "waiting_review", current
    operation = (await client.runtime.db.fetchone("SELECT operation_key FROM mw_operation_receipts WHERE job_id=?", (job_id,)))[0]
    review = await client.post(
        "/api/media/maintenance/runs/" + job_id + "/review",
        headers={"Idempotency-Key": "review"},
        json={
            "expected_revision": current["revision"],
            "operation_key": operation,
            "resolution": "completed",
        },
    )
    assert review.status_code == 200, review.text
    current = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    resumed = await client.post(
        "/api/media/jobs/" + job_id + "/resume",
        headers={"Idempotency-Key": "resume"},
        json={"expected_revision": current["revision"], "reason": "reviewed outcome"},
    )
    assert resumed.status_code == 202, resumed.text
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert (await client.runtime.jobs.get(job_id))["state"] == "succeeded"
    assert len(adapter.dispatched) == 1


async def test_maintenance_freezes_targets_and_retains_partial_failures(media_client):
    client = media_client
    await _binding(client, "first")
    await _binding(client, "second")
    adapter = FakeMaintenance()
    adapter.fail.add("first")
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    job_id = await _run(client, task)
    await _binding(client, "later")
    edit = await client.patch(
        "/api/media/maintenance-tasks/" + task["task_id"],
        headers={"Idempotency-Key": "edit"},
        json={"expected_revision": task["revision"], "patch": {"name": "新名称", "binding_ids": ["later"]}},
    )
    assert edit.status_code == 200, edit.text
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = await client.runtime.jobs.get(job_id)
    assert job["state"] == "partial_success" and job["result"]["counts"] == {"completed": 1, "failed": 1}
    assert [identity for identity, _ in adapter.dispatched] == ["first", "second"]
    assert job["task_name"] == "维护测试" and job["task_type"] == "cloud_recycle_bin_clear"


async def test_maintenance_schedule_and_manual_run_share_the_active_run(media_client):
    from services.media_workflows.jobs.scheduler import Scheduler

    client = media_client
    await _binding(client)
    adapter = FakeMaintenance()
    client.runtime.maintenance.adapter = adapter
    task = await _create(client, enabled=True)
    job_id = await _run(client, task)
    row = await client.runtime.db.fetchone(
        "SELECT schedule_id,next_run_at_ms FROM mw_schedules WHERE subject_type='maintenance_task' AND subject_id=?", (task["task_id"],)
    )
    scheduler = Scheduler(client.runtime.schedules, {"maintenance_task": client.runtime.maintenance.schedule_in})
    await scheduler.tick(row["next_run_at_ms"])
    occurrences = await client.runtime.db.fetchall("SELECT job_id FROM mw_schedule_occurrences WHERE schedule_id=?", (row["schedule_id"],))
    assert [entry[0] for entry in occurrences] == [job_id]
    assert len((await client.runtime.jobs.list(kind="maintenance.run"))["items"]) == 1


async def test_cancelling_pending_cloud_task_keeps_reconciling_until_provider_completes(media_client):
    client = media_client
    await _binding(client, provider="cloud189")
    adapter = FakeMaintenance()
    adapter.pending = True
    client.runtime.maintenance.adapter = adapter
    task = await _create(client, provider="cloud189")
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = await client.runtime.jobs.get(job_id)
    response = await client.post(
        "/api/media/jobs/" + job_id + "/cancel", headers={"Idempotency-Key": "cancel-pending"}, json={"expected_revision": job["revision"]}
    )
    assert response.status_code == 202
    assert await client.runtime.run_once(client.runtime.jobs.clock() + 1001)
    current = await client.runtime.jobs.get(job_id)
    assert current["state"] == "reconciling" and (current["error"] or {}).get("code") != "JOB_HANDLER_FAILED", current
    adapter.pending = False
    assert await client.runtime.run_once(client.runtime.jobs.clock() + 2002)
    assert (await client.runtime.jobs.get(job_id))["state"] == "cancelled"
    assert len(adapter.dispatched) == 1


async def test_maintenance_uses_per_kind_timeout_and_stops_before_dispatch_after_queue_cancel(media_client):
    client = media_client
    binding = await _binding(client)
    adapter = FakeMaintenance()
    client.runtime.maintenance.adapter = adapter
    config = await client.runtime.config.get()
    updated = await client.patch(
        "/api/media/config",
        headers={"Idempotency-Key": "timeouts"},
        json={
            "expected_revision": config["revision"],
            "patch": {"jobs": {"timeout_seconds_by_kind": {"maintenance.run.cloud_recycle_bin_clear": 17}}},
        },
    )
    assert updated.status_code == 200
    task = await _create(client)
    job_id = await _run(client, task)
    job = await client.runtime.jobs.get(job_id)
    assert job["timeout_seconds"] == 17
    response = await client.post(
        "/api/media/jobs/" + job_id + "/cancel", headers={"Idempotency-Key": "cancel-before"}, json={"expected_revision": job["revision"]}
    )
    assert response.status_code == 202, response.text
    assert (await client.runtime.jobs.get(job_id))["state"] == "cancelled"
    assert adapter.dispatched == []
    manual = await client.post("/api/media/maintenance/recycle/" + binding + "/runs", headers={"Idempotency-Key": "manual-account"})
    assert manual.status_code == 202, manual.text
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert adapter.dispatched == [(binding, None)]
    result = await client.runtime.jobs.get(manual.json()["data"]["job_id"])
    assert result["state"] == "succeeded" and result["timeout_seconds"] == 17


async def test_disabled_maintenance_can_run_manually_and_archive_preserves_history(media_client):
    client = media_client
    await _binding(client)
    client.runtime.maintenance.adapter = FakeMaintenance()
    task = await _create(client, enabled=False)
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    stale = await client.patch(
        "/api/media/maintenance-tasks/" + task["task_id"],
        headers={"Idempotency-Key": "invalid-kind"},
        json={
            "expected_revision": task["revision"],
            "patch": {"kind": "library_poster_refresh"},
        },
    )
    assert stale.status_code == 422, stale.text
    archived = await client.delete(
        "/api/media/maintenance-tasks/" + task["task_id"], headers={"Idempotency-Key": "archive"}, params={"expected_revision": task["revision"]}
    )
    assert archived.status_code == 200 and archived.json()["data"]["archived"], archived.text
    assert (await client.get("/api/media/maintenance-tasks")).json()["data"]["items"] == []
    history = (await client.get("/api/media/maintenance-tasks/" + task["task_id"] + "/history")).json()["data"]["items"]
    assert history[0]["job_id"] == job_id
    rejected = await client.post(
        "/api/media/maintenance-tasks/" + task["task_id"] + "/runs",
        headers={"Idempotency-Key": "archived-run"},
        json={"expected_revision": archived.json()["data"]["revision"]},
    )
    assert rejected.status_code == 409


async def test_maintenance_migration_preserves_existing_schedules_secrets_and_is_idempotent(tmp_path, monkeypatch):
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from services.media_workflows import migrations
    from services.media_workflows.db import Db
    from services.media_workflows.stores.schedules import ScheduleStore
    from services.media_workflows.stores.secrets import SecretsStore

    scripts = migrations.SCRIPTS[: migrations.SCRIPTS.index("015_media_maintenance.sql") + 1]
    path = tmp_path / "migration.db"
    monkeypatch.setattr(migrations, "SCRIPTS", scripts[:-1])
    await migrations.apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    async with db.transaction() as tx:
        schedule = await ScheduleStore(db).upsert_in(tx, "strm_task", "existing-strm-task", "0 3 * * *", "Asia/Shanghai", True, now_ms=100)
        secret = await SecretsStore(db, vault).put({"access": "retained-secret"}, purpose="share_access", owner_ref="test", created_at_ms=100, tx=tx)
    before = dict(await db.fetchone("SELECT * FROM mw_schedules WHERE schedule_id=?", (schedule,)))
    await db.close()
    monkeypatch.setattr(migrations, "SCRIPTS", scripts)
    report = await migrations.apply_migrations(path)
    assert report.current_version == 15 and len(report.applied) == 1
    assert not (await migrations.apply_migrations(path)).applied
    db = await Db.open(path)
    try:
        assert dict(await db.fetchone("SELECT * FROM mw_schedules WHERE schedule_id=?", (schedule,))) == before
        assert await SecretsStore(db, vault).get(secret, purpose="share_access", owner_ref="test", now_ms=100) == {"access": "retained-secret"}
        assert not await db.fetchall("PRAGMA foreign_key_check")
        async with db.transaction() as tx:
            await ScheduleStore(db).upsert_in(tx, "maintenance_task", "maintenance", "0 4 * * *", "Asia/Shanghai", False)
    finally:
        await db.close()


async def test_retry_reprepares_failed_targets_and_keeps_confirmed_clears(media_client):
    client = media_client
    await _binding(client, "first")
    await _binding(client, "second")

    class PrepareFailure(FakeMaintenance):
        attempts = 0

        async def prepare(self, kind, targets, *, job_id):
            self.attempts += 1
            return [
                {**target, "operation": "recycle", **({"prepare_error": "UPSTREAM_ERROR"} if self.attempts == 1 and target["binding_id"] == "second" else {})}
                for target in targets
            ]

    adapter = PrepareFailure()
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = await client.runtime.jobs.get(job_id)
    assert job["state"] == "partial_success"
    retry = await client.post("/api/media/jobs/" + job_id + "/retry", headers={"Idempotency-Key": "retry"}, json={"expected_revision": job["revision"]})
    assert retry.status_code == 202, retry.text
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert (await client.runtime.jobs.get(job_id))["state"] == "succeeded"
    assert adapter.dispatched == [("first", None), ("second", None)]


async def test_lost_clear_response_is_reconciled_by_read_without_repeating_write(media_client):
    client = media_client
    await _binding(client)

    class LostResponse(FakeMaintenance):
        unknown = True

        async def verify(self, operation, token):
            return "confirmed"

    adapter = LostResponse()
    adapter.unknown = True
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    result = await client.runtime.jobs.get(job_id)
    assert result["state"] == "succeeded", result
    assert adapter.dispatched == [("binding", None)]


async def test_pending_provider_task_respects_frozen_overall_timeout(media_client):
    client = media_client
    await _binding(client, provider="cloud189")
    adapter = FakeMaintenance()
    adapter.pending = True
    client.runtime.maintenance.adapter = adapter
    task = await _create(client, provider="cloud189")
    updated = await client.patch(
        "/api/media/maintenance-tasks/" + task["task_id"],
        headers={"Idempotency-Key": "short-timeout"},
        json={"expected_revision": task["revision"], "patch": {"timeout_seconds": 1}},
    )
    assert updated.status_code == 200
    now = [client.runtime.jobs.clock()]
    client.runtime.jobs.clock = client.runtime.runner._clock = lambda: now[0]
    job_id = await _run(client, updated.json()["data"])
    assert await client.runtime.run_once(now[0])
    assert (await client.runtime.jobs.get(job_id))["state"] == "waiting_external"
    now[0] += 1001
    assert await client.runtime.run_once(now[0])
    result = await client.runtime.jobs.get(job_id)
    assert result["state"] == "waiting_review" and result["error"]["code"] == "TASK_TIMEOUT", result
    assert len(adapter.dispatched) == 1


async def test_poster_run_freezes_selected_servers_and_reports_each_library(media_client):
    client = media_client

    class Posters(FakeMaintenance):
        async def prepare(self, kind, targets, *, job_id):
            return [
                {**target, "operation": "poster", "library_id": identifier, "name": target["name"] + "/" + identifier}
                for target in targets
                for identifier in ("movies", "shows")
            ]

    adapter = Posters()
    client.runtime.maintenance.adapter = adapter
    await client.runtime.db.execute("INSERT INTO mw_emby_servers(server_id,name,enabled,policy_json) VALUES('one','one',1,'{}')")
    response = await client.post(
        "/api/media/maintenance-tasks",
        headers={"Idempotency-Key": "posters"},
        json={
            "kind": "library_poster_refresh",
            "name": "海报刷新",
            "emby_server_ids": ["one"],
            "enabled": True,
        },
    )
    assert response.status_code == 201, response.text
    task = response.json()["data"]
    job_id = await _run(client, task)
    # The integration settings now reach another server; the queued run keeps the server it froze.
    await client.runtime.db.execute("UPDATE mw_emby_servers SET enabled=0,retired=1 WHERE server_id='one'")
    await client.runtime.db.execute("INSERT INTO mw_emby_servers(server_id,name,enabled,policy_json) VALUES('two','two',1,'{}')")
    changed = await client.patch(
        "/api/media/maintenance-tasks/" + task["task_id"],
        headers={"Idempotency-Key": "other-emby"},
        json={
            "expected_revision": task["revision"],
            "patch": {"emby_server_ids": ["two"]},
        },
    )
    assert changed.status_code == 200
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    result = await client.runtime.jobs.get(job_id)
    assert result["state"] == "succeeded"
    assert result["result"]["completed"] == ["one/movies", "one/shows"]
    assert [identity for identity, _ in adapter.dispatched] == ["one", "one"]
    assert result["timeout_seconds"] == 3600


async def test_overlapping_recycle_definitions_do_not_clear_same_account_concurrently(media_client):
    client = media_client
    binding = await _binding(client, provider="cloud189")
    adapter = FakeMaintenance()
    adapter.pending = True
    client.runtime.maintenance.adapter = adapter
    task = await _create(client, provider="cloud189")
    first = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    direct = await client.post("/api/media/maintenance/recycle/" + binding + "/runs", headers={"Idempotency-Key": "overlap"})
    assert direct.status_code == 409 and direct.json()["error"]["code"] == "JOB_ALREADY_ACTIVE", direct.text
    assert (await client.runtime.jobs.get(first))["state"] == "waiting_external"
    assert len(adapter.dispatched) == 1


async def test_maintenance_retry_respects_active_target_of_another_definition(media_client):
    client = media_client
    binding = await _binding(client)

    class PrepareFailure(FakeMaintenance):
        async def prepare(self, kind, targets, *, job_id):
            operations = await super().prepare(kind, targets, job_id=job_id)
            if job_id == failed_id and not self.dispatched:
                operations[0]["prepare_error"] = "UPSTREAM_ERROR"
            return operations

    adapter = PrepareFailure()
    client.runtime.maintenance.adapter = adapter
    task = await _create(client, bindings=[binding])
    failed_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    failed = await client.runtime.jobs.get(failed_id)
    assert failed["state"] == "failed"

    adapter.pending = True
    direct = await client.post("/api/media/maintenance/recycle/" + binding + "/runs", headers={"Idempotency-Key": "overlap"})
    assert direct.status_code == 202, direct.text
    busy_id = direct.json()["data"]["job_id"]
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert (await client.runtime.jobs.get(busy_id))["state"] == "waiting_external"

    route = "/api/media/jobs/" + failed_id + "/retry"
    body = {"expected_revision": failed["revision"]}
    retry = await client.post(route, headers={"Idempotency-Key": "blocked-retry"}, json=body)
    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "JOB_ALREADY_ACTIVE"
    assert retry.json()["error"]["details"]["job_id"] == busy_id
    assert (await client.runtime.jobs.get(failed_id))["attempt_no"] == 1

    adapter.pending = False
    completed = await advance_job(client.runtime.runner, client.runtime.jobs, busy_id)
    assert completed["state"] == "succeeded", completed
    retry = await client.post(route, headers={"Idempotency-Key": "retry"}, json=body)
    assert retry.status_code == 202, retry.text
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert (await client.runtime.jobs.get(failed_id))["state"] == "succeeded"
    assert adapter.dispatched == [(binding, None), (binding, None)]


async def test_maintenance_attempt_timeout_interrupts_dispatch_and_keeps_unknown_receipt(media_client):
    import asyncio

    client = media_client
    await _binding(client)

    class Slow(FakeMaintenance):
        async def dispatch(self, operation, *, password=None):
            self.dispatched.append((operation["binding_id"], password))
            await asyncio.sleep(2)
            return {"accepted": True}

        async def verify(self, operation, token):
            return "unknown"

    adapter = Slow()
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    update = await client.patch(
        "/api/media/maintenance-tasks/" + task["task_id"],
        headers={"Idempotency-Key": "one-second"},
        json={"expected_revision": task["revision"], "patch": {"timeout_seconds": 1}},
    )
    assert update.status_code == 200
    job_id = await _run(client, update.json()["data"])
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    result = await client.runtime.jobs.get(job_id)
    assert result["state"] == "reconciling" and result["error"]["code"] == "TASK_TIMEOUT", result
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    result = await client.runtime.jobs.get(job_id)
    assert result["state"] == "waiting_review" and result["effects"]["unknown_operations"] == 1, result
    assert adapter.dispatched == [("binding", None)]


async def test_unavailable_maintenance_target_is_recorded_and_next_due_task_is_submitted(media_client):
    from services.media_workflows.jobs.scheduler import Scheduler

    client = media_client
    disabled = await _binding(client, "disabled")
    good = await _binding(client, "enabled", provider="cloud189")
    adapter = FakeMaintenance()
    client.runtime.maintenance.adapter = adapter
    one = await _create(client, bindings=[disabled], enabled=True)
    response = await client.post(
        "/api/media/maintenance-tasks",
        headers={"Idempotency-Key": "next"},
        json={
            "kind": "cloud_recycle_bin_clear",
            "name": "下一轮维护",
            "enabled": True,
            "cron": "1 3 * * *",
            "binding_ids": [good],
            "provider": "cloud189",
        },
    )
    assert response.status_code == 201, response.text
    two = response.json()["data"]
    await client.runtime.db.execute("UPDATE mw_bindings SET state='retired' WHERE binding_id=?", (disabled,))
    scheduler = Scheduler(client.runtime.schedules, {"maintenance_task": client.runtime.maintenance.schedule_in})
    assert await scheduler.tick(max(one["next_run_at_ms"], two["next_run_at_ms"])) == 2
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    jobs = {job["subject_ref"]: job for job in (await client.runtime.jobs.list(kind="maintenance.run"))["items"]}
    assert jobs[one["task_id"]]["state"] == "failed" and jobs[one["task_id"]]["error"]["code"] == "VALIDATION_ERROR"
    assert jobs[two["task_id"]]["state"] == "succeeded" and adapter.dispatched == [(good, None)]
    failed = jobs[one["task_id"]]
    await client.runtime.db.execute("UPDATE mw_bindings SET state='verified' WHERE binding_id=?", (disabled,))
    retry = await client.post(
        "/api/media/jobs/" + failed["job_id"] + "/retry",
        headers={"Idempotency-Key": "retry-unadmitted"},
        json={"expected_revision": failed["revision"]},
    )
    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "INVALID_STATE"
    assert not failed["actions"]["retry"]
    new_job = await _run(client, one, "run-after-admission-error")
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    assert (await client.runtime.jobs.get(new_job))["state"] == "succeeded"
    assert adapter.dispatched == [(good, None), (disabled, None)]


async def test_failed_and_partial_maintenance_runs_report_the_reason_in_error(media_client):
    """维护任务失败或部分完成时，原因要写进 error（中文说明 + 错误码），历史里的 error_code 跟着一致，不能只留在 result.failed 里。"""
    client = media_client
    await _binding(client, "first")
    await _binding(client, "second")
    adapter = FakeMaintenance()
    adapter.fail.add("first")
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    partial_id = await _run(client, task, key="partial")
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    partial = (await client.get("/api/media/jobs/" + partial_id)).json()["data"]
    assert partial["state"] == "partial_success", partial
    names = [item["name"] for item in partial["result"]["failed"]]
    assert partial["error"] == {"code": "ACCOUNT_IDENTITY_CHANGED", "message": "完成 1 项，失败 1 项：" + names[0]}, partial["error"]

    adapter.fail.add("second")
    failed_id = await _run(client, task, key="failed")
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    failed = (await client.get("/api/media/jobs/" + failed_id)).json()["data"]
    assert failed["state"] == "failed", failed
    names = [item["name"] for item in failed["result"]["failed"]]
    assert len(names) == 2
    assert failed["error"] == {"code": "ACCOUNT_IDENTITY_CHANGED", "message": "失败 2 项：" + "、".join(names)}, failed["error"]

    history = (await client.get("/api/media/health")).json()["data"]["recent_history"]
    codes = {entry["job_id"]: entry["error_code"] for entry in history}
    assert codes[partial_id] == codes[failed_id] == "ACCOUNT_IDENTITY_CHANGED", history


async def test_finished_maintenance_run_leaves_no_step_running(media_client):
    """维护任务结束后 maintenance_targets 和每个 maintenance:<job>:<hash> 步骤都要收口，按操作回执分成完成 / 失败。"""
    client = media_client
    await _binding(client, "first")
    await _binding(client, "second")
    adapter = FakeMaintenance()
    adapter.fail.add("first")
    client.runtime.maintenance.adapter = adapter
    task = await _create(client)
    job_id = await _run(client, task)
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert job["state"] == "partial_success", job
    steps = {step["key"]: step for step in job["steps"]}
    assert steps["maintenance_targets"]["state"] == "confirmed", steps
    assert (steps["maintenance_targets"]["processed"], steps["maintenance_targets"]["total"]) == (2, 2)
    receipts = await client.runtime.db.fetchall("SELECT step_key,state FROM mw_operation_receipts WHERE job_id=?", (job_id,))
    assert sorted(row[1] for row in receipts) == ["confirmed", "rejected"]
    for key, receipt_state in receipts:
        assert steps[key]["state"] == {"confirmed": "confirmed", "rejected": "failed"}[receipt_state], steps
    assert all(step["state"] != "running" for step in job["steps"]), job["steps"]


async def test_maintenance_steps_and_progress_are_named_for_people(media_client):
    """任务中心不显示 maintenance:<job>:<hash> 这类内部标识：每个维护操作的步骤叫「清空回收站：<账号>」，key 不变。"""
    client = media_client
    await _binding(client, "first")
    await _binding(client, "second")
    client.runtime.maintenance.adapter = FakeMaintenance()
    job_id = await _run(client, await _create(client))
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    job = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    labels = {step["key"]: step["label"] for step in job["steps"]}
    receipts = {row[0]: row[1] for row in await client.runtime.db.fetchall("SELECT step_key,binding_id FROM mw_operation_receipts WHERE job_id=?", (job_id,))}
    assert labels == {"maintenance_targets": "准备维护目标", **{key: "清空回收站：" + binding for key, binding in receipts.items()}}, labels
    assert job["progress"]["label"] == labels[job["progress"]["phase"]]


async def test_maintenance_steps_recorded_before_labels_existed_are_named_from_their_receipts(media_client):
    """步骤名字写进 checkpoint 之前跑的维护任务：按操作回执里记的操作补上「清空回收站：<账号>」，详情、进度和列表都不显示「维护操作」。"""
    client = media_client
    await _binding(client, "first")
    await _binding(client, "second")
    client.runtime.maintenance.adapter = FakeMaintenance()
    job_id = await _run(client, await _create(client))
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    async with client.runtime.db.transaction() as tx:
        # 旧版本写的 checkpoint 没有 label，其余字段一样
        await tx.execute("UPDATE mw_job_steps SET checkpoint_json=json_remove(checkpoint_json,'$.label') WHERE job_id=?", (job_id,))
    job = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    labels = {step["key"]: step["label"] for step in job["steps"]}
    receipts = {row[0]: row[1] for row in await client.runtime.db.fetchall("SELECT step_key,binding_id FROM mw_operation_receipts WHERE job_id=?", (job_id,))}
    assert labels == {"maintenance_targets": "准备维护目标", **{key: "清空回收站：" + binding for key, binding in receipts.items()}}, labels
    assert job["progress"]["label"] == labels[job["progress"]["phase"]]
    listed = (await client.get("/api/media/jobs", params={"view": "history"})).json()["data"]["items"]
    assert [item["progress"]["label"] for item in listed if item["job_id"] == job_id] == [job["progress"]["label"]]


async def test_cancel_requested_while_waiting_for_review_stays_visible_on_the_job(media_client):
    """待人工确认的任务点了取消、核实又没结果时会退回 waiting_review，复核完才取消；
    JobView 带着取消请求时间，界面才能写「已请求取消」。"""
    client = media_client
    await _binding(client)
    adapter = FakeMaintenance()
    adapter.unknown = True
    client.runtime.maintenance.adapter = adapter
    job_id = await _run(client, await _create(client))
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    current = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert (current["state"], current["cancel_requested_at"]) == ("waiting_review", None), current
    cancel = await client.post("/api/media/jobs/" + job_id + "/cancel", headers={"Idempotency-Key": "cancel"}, json={"expected_revision": current["revision"]})
    assert cancel.status_code == 202, cancel.text
    assert await client.runtime.run_once(client.runtime.jobs.clock())
    current = (await client.get("/api/media/jobs/" + job_id)).json()["data"]
    assert current["state"] == "waiting_review" and current["cancel_requested_at"], current
    listed = (await client.get("/api/media/jobs", params={"state": "waiting_review"})).json()["data"]["items"]
    assert [job["cancel_requested_at"] for job in listed if job["job_id"] == job_id] == [current["cancel_requested_at"]]
