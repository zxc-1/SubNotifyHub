import httpx
import pytest
import pytest_asyncio

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

pytestmark = pytest.mark.asyncio


async def test_empty_task_multi_mapping_run_edit_disable_and_archive(tmp_path):
    path = tmp_path / "runtime.db"
    out = tmp_path / "strm"
    out.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[out])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        for fid, parent, name, directory in [
            ("films", "0", "Films", True),
            ("tv", "0", "TV", True),
            ("one", "films", "One.mkv", False),
            ("two", "tv", "Two.mkv", False),
        ]:
            drive.add(CloudEntry(binding, fid, parent, name, directory, 0 if directory else 20, None, None, None))

        async def request(method, route, key, body, expected=200):
            options = {"params": body} if method == "DELETE" else {"json": body}
            response = await client.request(method, "/api/media/strm-tasks" + route, headers={"Idempotency-Key": key}, **options)
            assert response.status_code == expected, response.text
            return response.json()["data"]

        body = {"name": "媒体库", "binding_id": binding, "base_url": "http://test", "path_mappings": []}
        task = await request("POST", "", "create", body, 201)
        ref = "/" + task["task_id"]
        assert task["path_mappings"] == []
        empty = await request("POST", ref + "/runs", "empty", {"expected_revision": task["revision"]}, 202)
        assert (await advance_job(runtime.runner, runtime.jobs, empty["job_id"]))["result"]["mappings"] == []
        mappings = [
            {"mapping_id": "movies", "cloud_root_id": "films", "output_root": str(out / "Movies")},
            {"mapping_id": "tv", "cloud_root_id": "tv", "output_root": str(out / "TV")},
        ]
        task = await request("PATCH", ref, "mappings", {"expected_revision": task["revision"], "path_mappings": mappings})
        run = await request("POST", ref + "/runs", "run", {"expected_revision": task["revision"]}, 202)
        duplicate = await request("POST", ref + "/runs", "duplicate-run", {"expected_revision": task["revision"]}, 202)
        assert duplicate["job_id"] == run["job_id"]
        done = await advance_job(runtime.runner, runtime.jobs, run["job_id"])
        assert done["state"] == "succeeded", done
        assert len(done["result"]["mappings"]) == 2
        assert (out / "Movies/One.strm").is_file() and (out / "TV/Two.strm").is_file()
        assert done["task_name"] == "媒体库"
        # The mapping keeps its identity and receipt when its output directory changes.
        mappings[0]["output_root"] = str(out / "NewMovies")
        mappings[1]["enabled"] = False
        task = await request("PATCH", ref, "edit", {"expected_revision": task["revision"], "path_mappings": mappings, "enabled": False})
        run = await request("POST", ref + "/runs", "changed", {"expected_revision": task["revision"]}, 202)
        done = await advance_job(runtime.runner, runtime.jobs, run["job_id"])
        assert done["state"] == "succeeded", done
        assert (out / "NewMovies/One.strm").is_file() and not (out / "Movies/One.strm").exists()
        assert (out / "TV/Two.strm").is_file()
        assert len(done["result"]["mappings"]) == 1
        archived = await request("DELETE", ref, "archive", {"expected_revision": task["revision"]})
        assert archived["archived"]
        listing = (await client.get("/api/media/strm-tasks")).json()["data"]["items"]
        assert listing == []
        history = (await client.get("/api/media/strm-tasks" + ref + "/history")).json()["data"]["items"]
        assert {item["job_id"] for item in history} == {empty["job_id"], run["job_id"], duplicate["job_id"]}


@pytest_asyncio.fixture
async def group_fixture(tmp_path, request):
    path = tmp_path / "tasks.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        drive.add(CloudEntry(binding, "films", "0", "Films", True, 0, None, None, None))
        drive.add(CloudEntry(binding, "file", "films", "Film.mkv", False, 20, None, "pick", None))
        response = await client.post(
            "/api/media/strm-tasks",
            json={
                "name": "Movies",
                "binding_id": binding,
                "base_url": "http://test",
                "task_timeout_seconds": getattr(request, "param", 60),
                "path_mappings": [{"mapping_id": "movies", "cloud_root_id": "films", "output_root": str(tmp_path / "out")}],
            },
            headers={"Idempotency-Key": "create"},
        )
        assert response.status_code == 201, response.text
        yield client, runtime, drive, binding, response.json()["data"], tmp_path / "out"


@pytest.mark.parametrize("group_fixture", [1], indirect=True)
async def test_group_timeout_reconciles_descendants_before_finishing(group_fixture):
    from domain.media_workflows.models import CommandContext
    from services.media_workflows.jobs.registry import JobExecution

    client, runtime, _, _, task, output = group_fixture
    response = await client.post("/api/media/strm-tasks/" + task["task_id"] + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
    job_id = response.json()["data"]["job_id"]
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    claim = await runtime.jobs.claim("parent", now[0], 60_000)
    assert claim.job_id == job_id
    details = await runtime.jobs.execution_details(claim)
    await runtime.strm_tasks.execute(
        JobExecution(claim, details, runtime.jobs, CommandContext("admin", "admin_api", "test-request", "test-trace", "test-instance"), "test-span")
    )
    now[0] += 1000
    await runtime.jobs.timeout(claim, now[0])
    assert (await runtime.jobs.get(job_id))["state"] == "reconciling"
    done = await advance_job(runtime.runner, runtime.jobs, job_id, now=now)
    assert done["state"] == "failed" and done["error"]["code"] == "TASK_TIMEOUT", done
    assert not output.exists()
    assert all(row[0] == "cancelled" for row in await runtime.db.fetchall("SELECT state FROM mw_jobs WHERE parent_job_id=?", (job_id,)))


@pytest.mark.parametrize("group_fixture", [1], indirect=True)
async def test_group_waiting_children_obeys_whole_run_deadline(group_fixture):
    client, runtime, _, _, task, output = group_fixture
    response = await client.post("/api/media/strm-tasks/" + task["task_id"] + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
    job_id = response.json()["data"]["job_id"]
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    await runtime.runner.run_once()
    assert (await runtime.jobs.get(job_id))["state"] == "waiting_external"
    now[0] += 1001
    done = await advance_job(runtime.runner, runtime.jobs, job_id, now=now)
    assert done["state"] == "failed" and done["error"]["code"] == "TASK_TIMEOUT", done
    assert not output.exists()
    assert all(row[0] == "cancelled" for row in await runtime.db.fetchall("SELECT state FROM mw_jobs WHERE parent_job_id=?", (job_id,)))


async def test_group_review_at_deadline_reconciles_children_and_preserves_foreign_file(group_fixture):
    client, runtime, _, _, task, output = group_fixture
    output.mkdir()
    (output / "Film.strm").write_text("operator file")
    now = [runtime.jobs.clock()]
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
    response = await client.post("/api/media/strm-tasks/" + task["task_id"] + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
    job_id = response.json()["data"]["job_id"]
    assert (await advance_job(runtime.runner, runtime.jobs, job_id, now=now))["state"] == "waiting_review"
    now[0] += 60_001
    await runtime.runner.run_once()
    done = await advance_job(runtime.runner, runtime.jobs, job_id, now=now)
    assert done["state"] == "failed" and done["error"]["code"] == "TASK_TIMEOUT", done
    assert (output / "Film.strm").read_text() == "operator file"


async def test_missing_cloud_root_can_be_disabled_and_archived(group_fixture):
    client, _, drive, binding, task, _ = group_fixture
    del drive.entries[binding, "films"]
    route = "/api/media/strm-tasks/" + task["task_id"]
    response = await client.patch(route, json={"expected_revision": 1, "enabled": False}, headers={"Idempotency-Key": "disable"})
    assert response.status_code == 200, response.text
    response = await client.delete(route, params={"expected_revision": 2}, headers={"Idempotency-Key": "archive"})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["archived"]


async def test_queued_group_protects_its_mapping_profile(group_fixture):
    client, runtime, _, _, task, _ = group_fixture
    response = await client.post("/api/media/strm-tasks/" + task["task_id"] + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
    assert response.status_code == 202
    profile_id = (await runtime.db.fetchone("SELECT profile_id FROM mw_strm_task_mappings WHERE task_id=?", (task["task_id"],)))[0]
    response = await client.delete("/api/media/strm-profiles/" + profile_id, params={"expected_revision": 1}, headers={"Idempotency-Key": "remove-profile"})
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "JOB_ALREADY_ACTIVE"


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
async def test_group_mapping_profile_can_only_be_edited_through_its_group(group_fixture, method):
    client, runtime, _, _, task, output = group_fixture
    profile_id = (await runtime.db.fetchone("SELECT profile_id FROM mw_strm_task_mappings WHERE task_id=?", (task["task_id"],)))[0]
    route = "/api/media/strm-profiles/" + profile_id
    profile = (await client.get(route)).json()["data"]
    body = {"expected_revision": profile["revision"]}
    if method == "PATCH":
        body["output_root"] = str(output.with_name("moved"))
    options = {"params": body} if method == "DELETE" else {"json": body}
    response = await client.request(method, route, headers={"Idempotency-Key": "direct-edit"}, **options)
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "INVALID_STATE"
    assert (await client.get(route)).json()["data"] == profile

    route = "/api/media/strm-tasks/" + task["task_id"]
    edited = [{**task["path_mappings"][0], "output_root": str(output.with_name("moved"))}]
    response = await client.patch(route, json={"expected_revision": task["revision"], "path_mappings": edited}, headers={"Idempotency-Key": "group-edit"})
    assert response.status_code == 200, response.text
    group = response.json()["data"]
    assert group["revision"] == task["revision"] + 1
    assert group["path_mappings"] == edited


async def test_public_strm_profile_cannot_join_a_managed_task_group(group_fixture):
    client, _, _, binding, task, output = group_fixture
    route = "/api/media/strm-profiles"
    profile = {
        "name": "Standalone profile",
        "binding_id": binding,
        "cloud_root_id": "films",
        "output_root": str(output.with_name("standalone")),
        "base_url": "http://test",
    }
    response = await client.post(route, json={**profile, "mapping_set_id": task["task_id"]}, headers={"Idempotency-Key": "join-group"})
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "INVALID_STATE"

    response = await client.post(route, json={**profile, "mapping_set_id": "independent"}, headers={"Idempotency-Key": "create-independent"})
    assert response.status_code == 201, response.text
    assert response.json()["data"]["mapping_set_id"] == "independent"


async def test_edit_keeps_existing_mapping_naming_after_defaults_change(group_fixture):
    import json

    client, runtime, _, _, task, output = group_fixture
    response = await client.post("/api/media/strm-tasks/" + task["task_id"] + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
    assert (await advance_job(runtime.runner, runtime.jobs, response.json()["data"]["job_id"]))["state"] == "succeeded"
    row = await runtime.db.fetchone("SELECT revision,payload_json FROM mw_config_versions ORDER BY revision DESC LIMIT 1")
    config = json.loads(row["payload_json"])
    config["strm"]["simple_naming"] = False
    await runtime.db.execute("UPDATE mw_config_versions SET payload_json=? WHERE revision=?", (json.dumps(config), row["revision"]))
    response = await client.patch(
        "/api/media/strm-tasks/" + task["task_id"], json={"expected_revision": 1, "name": "Updated"}, headers={"Idempotency-Key": "rename"}
    )
    assert response.status_code == 200, response.text
    profile_id = (await runtime.db.fetchone("SELECT profile_id FROM mw_strm_task_mappings WHERE task_id=?", (task["task_id"],)))[0]
    assert (await runtime.strm_store.get(profile_id))["simple_naming"] is True
    assert (output / "Film.strm").is_file()


async def test_missing_effective_base_url_is_validation_error(group_fixture):
    client, _, _, binding, _, output = group_fixture
    response = await client.post(
        "/api/media/strm-tasks",
        json={
            "name": "Missing URL",
            "binding_id": binding,
            "path_mappings": [{"mapping_id": "m", "cloud_root_id": "films", "output_root": str(output / "other")}],
        },
        headers={"Idempotency-Key": "missing-url"},
    )
    assert response.status_code == 422, response.text


async def test_retry_does_not_start_a_second_active_group(group_fixture):
    client, runtime, _, _, task, _ = group_fixture
    route = "/api/media/strm-tasks/" + task["task_id"] + "/runs"
    body = {"expected_revision": 1}
    first = (await client.post(route, json=body, headers={"Idempotency-Key": "first"})).json()["data"]["job_id"]
    claim = await runtime.jobs.claim("failure", runtime.jobs.clock(), 60_000)
    assert claim.job_id == first
    await runtime.jobs.finish(claim, "failed", {"reason": "simulated pre-dispatch failure"})
    assert (await client.post(route, json=body, headers={"Idempotency-Key": "second"})).status_code == 202
    job = await runtime.jobs.get(first)
    retry = await client.post("/api/media/jobs/" + first + "/retry", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "retry"})
    assert retry.status_code == 409, retry.text


@pytest.mark.parametrize("kind", ["strm.task", "library.scan", "strm.generate"])
async def test_old_run_retry_cannot_restore_outdated_mapping(group_fixture, kind):
    client, runtime, _, _, task, output = group_fixture
    route = "/api/media/strm-tasks/" + task["task_id"]
    first = (await client.post(route + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "first"})).json()["data"]["job_id"]
    if kind != "strm.task":
        # 父任务派出扫描后 100 ms 回来核对，run_once 又先领控制位；时钟不钉住，机器一慢第二次 run_once 就去核对父任务，扫描没跑
        now = [runtime.jobs.clock()]
        runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
        await runtime.runner.run_once()
        if kind == "strm.generate":
            await runtime.runner.run_once()
        row = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind=? ORDER BY created_at_ms DESC", (kind,))
        assert row is not None, [tuple(job) for job in await runtime.db.fetchall("SELECT kind,state,available_at_ms FROM mw_jobs ORDER BY created_at_ms")]
        first = row[0]
    claim = await runtime.jobs.claim("failure", runtime.jobs.clock(), 60_000)
    assert claim.job_id == first
    await runtime.jobs.finish(claim, "failed", {"reason": "pre-dispatch failure"})
    if kind != "strm.task":
        parent = (await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='strm.task'"))[0]
        assert (await advance_job(runtime.runner, runtime.jobs, parent))["state"] == "failed"
    changed = await client.patch(
        route,
        json={"expected_revision": 1, "path_mappings": [{**task["path_mappings"][0], "output_root": str(output.parent / "new")}]},
        headers={"Idempotency-Key": "change"},
    )
    assert changed.status_code == 200, changed.text
    second = (await client.post(route + "/runs", json={"expected_revision": 2}, headers={"Idempotency-Key": "second"})).json()["data"]["job_id"]
    assert (await advance_job(runtime.runner, runtime.jobs, second))["state"] == "succeeded"
    previous = await runtime.jobs.get(first)
    retry = await client.post("/api/media/jobs/" + first + "/retry", json={"expected_revision": previous["revision"]}, headers={"Idempotency-Key": "retry-old"})
    assert retry.status_code == 409, retry.text
    assert retry.json()["error"]["code"] == "PLAN_STALE"
    assert (output.parent / "new/Film.strm").is_file() and not output.exists()


async def test_cancel_and_process_stop_reconcile_group_children(group_fixture):
    from domain.media_workflows.models import CommandContext
    from services.media_workflows.jobs.registry import JobExecution

    client, runtime, _, _, task, output = group_fixture
    response = await client.post("/api/media/strm-tasks/" + task["task_id"] + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "run"})
    job_id = response.json()["data"]["job_id"]
    claim = await runtime.jobs.claim("parent", runtime.jobs.clock(), 60_000)
    details = await runtime.jobs.execution_details(claim)
    await runtime.strm_tasks.execute(JobExecution(claim, details, runtime.jobs, CommandContext("admin", "admin_api", "request", "trace", "instance"), "span"))
    job = await runtime.jobs.get(job_id)
    await runtime.jobs.cancel(job_id, job["revision"])
    await runtime.jobs.release_after_stop(claim)
    assert (await runtime.jobs.get(job_id))["state"] == "reconciling"
    done = await advance_job(runtime.runner, runtime.jobs, job_id)
    assert done["state"] == "cancelled", done
    assert not output.exists()


async def test_duplicate_enabled_cloud_roots_rejected_before_group_save(group_fixture):
    client, _, _, _, task, output = group_fixture
    response = await client.patch(
        "/api/media/strm-tasks/" + task["task_id"],
        json={
            "expected_revision": 1,
            "path_mappings": [*task["path_mappings"], {"mapping_id": "duplicate", "cloud_root_id": "films", "output_root": str(output / "other")}],
        },
        headers={"Idempotency-Key": "duplicate-root"},
    )
    assert response.status_code == 422, response.text


@pytest.mark.parametrize("block_replacement", [False, True])
async def test_child_mapping_replaces_parent_artifact_only_after_confirmed_publication(group_fixture, block_replacement):
    from dataclasses import replace

    client, runtime, drive, binding, task, output = group_fixture
    drive.add(CloudEntry(binding, "child", "films", "Child", True, 0, None, None, None))
    drive.entries[binding, "file"] = replace(drive.entries[binding, "file"], parent_id="child")
    route = "/api/media/strm-tasks/" + task["task_id"]
    first = (await client.post(route + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "first"})).json()["data"]["job_id"]
    assert (await advance_job(runtime.runner, runtime.jobs, first))["state"] == "succeeded"
    old = output / "Child/Film.strm"
    assert old.is_file()
    target = output.parent / "child-mapping/Film.strm"
    if block_replacement:
        target.parent.mkdir()
        target.write_text("user file")
    response = await client.patch(
        route,
        json={
            "expected_revision": 1,
            "path_mappings": [*task["path_mappings"], {"mapping_id": "z-child", "cloud_root_id": "child", "output_root": str(target.parent)}],
        },
        headers={"Idempotency-Key": "add-child"},
    )
    assert response.status_code == 200, response.text
    second = (await client.post(route + "/runs", json={"expected_revision": 2}, headers={"Idempotency-Key": "second"})).json()["data"]["job_id"]
    done = await advance_job(runtime.runner, runtime.jobs, second)
    if block_replacement:
        assert done["state"] == "waiting_review", done
        assert old.is_file() and target.read_text() == "user file"
    else:
        assert done["state"] == "succeeded", done
        assert target.is_file() and not old.exists()
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_artifacts WHERE file_id='file' AND state='committed'"))[0] == 1
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_playback_grants WHERE revoked_at_ms IS NULL"))[0] == 1


async def test_mapping_cleanup_recovers_lost_completion_without_touching_cloud(group_fixture, monkeypatch):
    from dataclasses import replace

    client, runtime, drive, binding, task, output = group_fixture
    drive.add(CloudEntry(binding, "child", "films", "Child", True, 0, None, None, None))
    drive.entries[binding, "file"] = replace(drive.entries[binding, "file"], parent_id="child")
    route = "/api/media/strm-tasks/" + task["task_id"]
    first = (await client.post(route + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "first"})).json()["data"]["job_id"]
    assert (await advance_job(runtime.runner, runtime.jobs, first))["state"] == "succeeded"
    response = await client.patch(
        route,
        json={
            "expected_revision": 1,
            "path_mappings": [*task["path_mappings"], {"mapping_id": "child", "cloud_root_id": "child", "output_root": str(output.parent / "new")}],
        },
        headers={"Idempotency-Key": "add-child"},
    )
    assert response.status_code == 200
    cleanup = runtime.strm_tasks.handlers.cleanup
    original = cleanup.apply
    dropped = False

    async def lost_completion(*args, **kwargs):
        nonlocal dropped
        result = await original(*args, **kwargs)
        if not dropped:
            dropped = True
            raise OSError("process stopped after committed removal")
        return result

    monkeypatch.setattr(cleanup, "apply", lost_completion)
    job_id = (await client.post(route + "/runs", json={"expected_revision": 2}, headers={"Idempotency-Key": "second"})).json()["data"]["job_id"]
    job = await advance_job(runtime.runner, runtime.jobs, job_id)
    assert job["state"] == "failed", job
    monkeypatch.setattr(cleanup, "apply", original)
    await runtime.jobs.retry(job_id, job["revision"])
    done = await advance_job(runtime.runner, runtime.jobs, job_id)
    assert done["state"] == "succeeded", done
    assert not (output / "Child/Film.strm").exists() and (output.parent / "new/Film.strm").is_file()
    assert (binding, "file") in drive.entries
    assert (await runtime.db.fetchone("SELECT count(*) FROM mw_operation_receipts WHERE job_id=? AND kind='remove_strm'", (job_id,)))[0] == 1


@pytest.mark.parametrize("drift", ["content", "grant"])
async def test_mapping_cleanup_rechecks_replacement_at_delete_boundary(group_fixture, monkeypatch, drift):
    from dataclasses import replace

    client, runtime, drive, binding, task, output = group_fixture
    drive.add(CloudEntry(binding, "child", "films", "Child", True, 0, None, None, None))
    drive.entries[binding, "file"] = replace(drive.entries[binding, "file"], parent_id="child")
    route = "/api/media/strm-tasks/" + task["task_id"]
    first = (await client.post(route + "/runs", json={"expected_revision": 1}, headers={"Idempotency-Key": "first"})).json()["data"]["job_id"]
    assert (await advance_job(runtime.runner, runtime.jobs, first))["state"] == "succeeded"
    target = output.parent / "new/Film.strm"
    response = await client.patch(
        route,
        json={
            "expected_revision": 1,
            "path_mappings": [*task["path_mappings"], {"mapping_id": "child", "cloud_root_id": "child", "output_root": str(target.parent)}],
        },
        headers={"Idempotency-Key": "add-child"},
    )
    assert response.status_code == 200
    writer = runtime.strm_tasks.handlers.cleanup.writer
    remove = writer.remove

    async def changed(*args, **kwargs):
        if drift == "content":
            target.write_text("external edit")
        else:
            await runtime.db.execute(
                "UPDATE mw_playback_grants SET revoked_at_ms=1 WHERE artifact_id IN (SELECT artifact_id FROM mw_artifacts WHERE absolute_path=?)",
                (str(target),),
            )
        return await remove(*args, **kwargs)

    monkeypatch.setattr(writer, "remove", changed)
    job_id = (await client.post(route + "/runs", json={"expected_revision": 2}, headers={"Idempotency-Key": "second"})).json()["data"]["job_id"]
    done = await advance_job(runtime.runner, runtime.jobs, job_id)
    assert done["state"] == "waiting_review", done
    assert (output / "Child/Film.strm").is_file()


@pytest.mark.parametrize("remove_mapping", [False, True])
async def test_retired_child_mapping_releases_artifact_after_parent_takes_over(group_fixture, remove_mapping):
    from dataclasses import replace

    client, runtime, drive, binding, task, output = group_fixture
    drive.add(CloudEntry(binding, "child", "films", "Child", True, 0, None, None, None))
    drive.entries[binding, "file"] = replace(drive.entries[binding, "file"], parent_id="child")
    route = "/api/media/strm-tasks/" + task["task_id"]
    child = {"mapping_id": "child", "cloud_root_id": "child", "output_root": str(output.parent / "child")}
    assert (
        await client.patch(route, json={"expected_revision": 1, "path_mappings": [*task["path_mappings"], child]}, headers={"Idempotency-Key": "add-child"})
    ).status_code == 200
    first = (await client.post(route + "/runs", json={"expected_revision": 2}, headers={"Idempotency-Key": "first"})).json()["data"]["job_id"]
    assert (await advance_job(runtime.runner, runtime.jobs, first))["state"] == "succeeded"
    assert (output.parent / "child/Film.strm").is_file()
    mappings = task["path_mappings"] if remove_mapping else [*task["path_mappings"], {**child, "enabled": False}]
    response = await client.patch(route, json={"expected_revision": 2, "path_mappings": mappings}, headers={"Idempotency-Key": "retire-child"})
    assert response.status_code == 200, response.text
    job_id = (await client.post(route + "/runs", json={"expected_revision": 3}, headers={"Idempotency-Key": "second"})).json()["data"]["job_id"]
    done = await advance_job(runtime.runner, runtime.jobs, job_id)
    assert done["state"] == "succeeded", done
    assert (output / "Child/Film.strm").is_file() and not (output.parent / "child/Film.strm").exists()
    assert (await runtime.db.fetchone("SELECT count(*) FROM mw_artifacts WHERE state='committed'"))[0] == 1


async def test_independent_profile_retry_validates_complete_mapping_set(group_fixture):
    from dataclasses import replace

    client, runtime, drive, binding, _, output = group_fixture
    drive.add(CloudEntry(binding, "child", "films", "Child", True, 0, None, None, None))
    drive.entries[binding, "file"] = replace(drive.entries[binding, "file"], parent_id="child")

    async def create_profile(name, root):
        response = await client.post(
            "/api/media/strm-profiles",
            json={
                "name": name,
                "binding_id": binding,
                "cloud_root_id": root,
                "output_root": str(output / name),
                "base_url": "http://test",
                "mapping_set_id": "independent",
            },
            headers={"Idempotency-Key": name},
        )
        assert response.status_code == 201, response.text
        return response.json()["data"]

    parent = await create_profile("parent", "films")
    response = await client.post(
        "/api/media/strm-profiles/" + parent["profile_id"] + "/runs", json={"expected_revision": 1, "mode": "full"}, headers={"Idempotency-Key": "first"}
    )
    job_id = response.json()["data"]["job_id"]
    claim = await runtime.jobs.claim("failure", runtime.jobs.clock(), 60_000)
    assert claim.job_id == job_id
    await runtime.jobs.finish(claim, "failed", {})
    child = await create_profile("child", "child")
    response = await client.post(
        "/api/media/strm-profiles/" + child["profile_id"] + "/runs", json={"expected_revision": 1, "mode": "full"}, headers={"Idempotency-Key": "second"}
    )
    scan = await advance_job(runtime.runner, runtime.jobs, response.json()["data"]["job_id"])
    assert (await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"]))["state"] == "succeeded"
    job = await runtime.jobs.get(job_id)
    response = await client.post("/api/media/jobs/" + job_id + "/retry", json={"expected_revision": job["revision"]}, headers={"Idempotency-Key": "retry"})
    assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE", response.text
    assert (output / "child/Film.strm").is_file() and not (output / "parent").exists()
