"""Exercise durable automatic tasks through the mounted media API."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.states import TERMINAL_JOB_STATES
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.share_sources import ShareSources
from ports.app_context import bind_ctx, reset_ctx
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_directory_analysis_surface import Catalog
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app, iso_ms

API = "/api/media/automation-tasks"


@pytest.mark.asyncio
async def test_automation_tasks_are_listed_by_kind(media_client):
    response = await media_client.get(API, params={"kind": "auto_save"})
    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"items": [], "total": 0, "next_cursor": None}


class Drive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.source = {}
        self.received = []

    async def receive_share_file(self, binding_id, share_code, receive_code, source_file_id, parent_id):
        assert share_code == "fixture" and receive_code == "secret-fixture"
        leaf = self.source[source_file_id]
        self.received.append(source_file_id)
        self.add(CloudEntry(binding_id, self._new_id(binding_id), parent_id, leaf["name"], False, leaf["size"], None, None, None))


@pytest.fixture
def automation_fixture(tmp_path, monkeypatch):
    path = tmp_path / "media.db"
    drive = Drive()
    share = {"11": [{"id": "101", "name": "Film.mkv", "is_dir": False, "size": 20}]}
    now = [0]

    async def page(self, credential, parent, cursor):
        if parent == "11" and cursor is None and share.get("incomplete"):
            return share["11"], None, False
        assert cursor is None
        return share.get(parent, []), None, True

    monkeypatch.setattr(ShareSources, "page", page)

    @asynccontextmanager
    async def reopen():
        if not path.exists():
            await apply_migrations(path)
            MediaSecretVault.initialize(path)
        app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
        token = bind_ctx(SimpleNamespace(tmdb_gateway=Catalog()))
        try:
            async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                runtime = app.state.media_workflows
                now[0] = now[0] or runtime.jobs.clock()
                runtime.jobs.clock = runtime.runner._clock = lambda: now[0]
                existing = await runtime.library.list_bindings()
                binding = existing[0]["binding_id"] if existing else (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
                yield client, runtime, binding
        finally:
            reset_ctx(token)

    return reopen, drive, share, now


async def request(client, method, path, body, key, status):
    data = await client.request(method, API + path, json=body, headers={"Idempotency-Key": key})
    assert data.status_code == status, data.text
    return data.json()["data"]


async def run(client, task, key):
    return (await request(client, "POST", f"/{task['task_id']}/runs", {"expected_revision": task["revision"]}, key, 202))["job_id"]


async def advance(runtime, now, job_id):
    for _ in range(200):
        current = await runtime.jobs.get(job_id)
        if current["state"] in TERMINAL_JOB_STATES:
            return current
        if not await runtime.run_once(now[0]):
            now[0] += 1000
    pytest.fail(f"Job did not complete: {current}")


@pytest.mark.asyncio
async def test_auto_save_resumes_and_only_receives_new_matching_renamed_files(automation_fixture):
    reopen, drive, share, now = automation_fixture
    share["11"] += [
        {"id": "102", "name": "Film.nfo", "is_dir": False, "size": 20},
        {"id": "104", "name": "Ignore.mkv", "is_dir": False, "size": 20},
        {"id": "20", "name": "Samples", "is_dir": True, "size": None},
    ]
    share["20"] = [{"id": "21", "name": "Film.Sample.mkv", "is_dir": False, "size": 20}]
    drive.source.update({item["id"]: item for item in share["11"]})
    async with reopen() as (client, runtime, binding):
        task = await request(
            client,
            "POST",
            "",
            {
                "name": "Daily",
                "kind": "auto_save",
                "url": "https://115.com/s/fixture",
                "password": "secret-fixture",
                "target": {"binding_id": binding, "root_id": "0"},
                "source_root_id": "11",
                "file_filter": {"extensions": [".mkv"]},
                "exclude_directories": ["Samples"],
                "include_regex": r"^Film",
                "filename_template": "{stem}.saved{extension}",
                "notify": True,
            },
            "create",
            201,
        )
        assert task["source_configured"] and "secret-fixture" not in str(task)
        job_id = await run(client, task, "run")
        assert await run(client, task, "concurrent") == job_id
        assert await runtime.run_once(now[0])
        assert await runtime.run_once(now[0])
        assert not drive.received

    async with reopen() as (client, runtime, _):
        first = await advance(runtime, now, job_id)
        assert first["state"] == "succeeded", first
        assert drive.received == ["101"]
        target = next(entry for entry in drive.entries.values() if entry.name == "Film.saved.mkv")
        assert target.parent_id == "0"
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_outbox WHERE job_id=?", (job_id,)))[0] == 1
        added = {"id": "103", "name": "Film2.mkv", "is_dir": False, "size": 30}
        share["11"].append(added)
        drive.source["103"] = added
        assert (await advance(runtime, now, await run(client, task, "incremental")))["state"] == "succeeded"
        assert drive.received == ["101", "103"]
        assert (await advance(runtime, now, await run(client, task, "unchanged")))["result"]["counts"]["saved_files"] == 0
        share["incomplete"] = True
        failed = await advance(runtime, now, await run(client, task, "incomplete"))
        assert failed["state"] == "failed" and failed["error"]["code"] == "SCAN_INCOMPLETE"
        assert drive.received == ["101", "103"]


async def create_auto_save_with_strm(client, binding, *, target="0"):
    return await request(
        client,
        "POST",
        "",
        {
            "name": "Daily",
            "kind": "auto_save",
            "url": "https://115.com/s/fixture",
            "password": "secret-fixture",
            "target": {"binding_id": binding, "root_id": target},
            "source_root_id": "11",
            "generate_strm": True,
        },
        "create-auto-save",
        201,
    )


@pytest.mark.asyncio
async def test_retry_after_reopen_completes_strm_without_receiving_again(automation_fixture, tmp_path):
    reopen, drive, share, now = automation_fixture
    drive.source["101"] = share["11"][0]
    artifact = tmp_path / "strm" / "Film.strm"
    artifact.parent.mkdir()
    artifact.write_text("external file", encoding="utf-8")

    async with reopen() as (client, runtime, binding):
        response = await client.post(
            "/api/media/strm-profiles",
            json={"name": "Movies", "binding_id": binding, "cloud_root_id": "0", "output_root": str(artifact.parent), "base_url": "http://test"},
            headers={"Idempotency-Key": "profile"},
        )
        assert response.status_code == 201, response.text
        task = await create_auto_save_with_strm(client, binding)
        job_id = await run(client, task, "run")
        first = await advance(runtime, now, job_id)
        assert first["state"] == "partial_success", first
        assert first["error"]["code"] == "PATH_CONFLICT"
        assert first["result"]["counts"] == {"saved_files": 1, "strm_artifacts": 0}
        assert drive.received == ["101"]
        assert artifact.read_text(encoding="utf-8") == "external file"

    artifact.unlink()
    async with reopen() as (client, runtime, _):
        response = await client.post(
            f"/api/media/jobs/{job_id}/retry",
            json={"expected_revision": first["revision"]},
            headers={"Idempotency-Key": "retry"},
        )
        assert response.status_code == 202, response.text
        done = await advance(runtime, now, job_id)
        assert done["state"] == "succeeded", done
        assert artifact.is_file(), done
        assert artifact.read_text(encoding="utf-8").startswith("http://test/")
        assert done["result"]["counts"] == {"saved_files": 1, "strm_artifacts": 1}
        assert drive.received == ["101"]


@pytest.mark.asyncio
async def test_auto_save_resolves_deepest_mapping_in_each_strm_group(automation_fixture, tmp_path):
    reopen, drive, share, now = automation_fixture
    drive.source["101"] = share["11"][0]
    async with reopen() as (client, runtime, binding):
        drive.add(CloudEntry(binding, "target", "0", "Movies", True, 0, None, None, None))
        for name, cloud_roots in (("first", ["0", "target"]), ("second", ["target"])):
            response = await client.post(
                "/api/media/strm-tasks",
                json={
                    "name": name,
                    "binding_id": binding,
                    "base_url": "http://test",
                    "path_mappings": [{"mapping_id": root, "cloud_root_id": root, "output_root": str(tmp_path / name / root)} for root in cloud_roots],
                },
                headers={"Idempotency-Key": name},
            )
            assert response.status_code == 201, response.text
        task = await create_auto_save_with_strm(client, binding, target="target")
        done = await advance(runtime, now, await run(client, task, "run"))
        assert done["state"] == "succeeded", done
        assert done["result"]["counts"] == {"saved_files": 1, "strm_artifacts": 2}
        assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*.strm")) == [
            (tmp_path / name / "target" / "Film.strm").relative_to(tmp_path) for name in ("first", "second")
        ]
        assert drive.received == ["101"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("lost_reply", "cancel"), [("rename", False), ("move", False), ("move", True)])
async def test_reopen_reconciles_renamed_transfers_without_resending(automation_fixture, monkeypatch, lost_reply, cancel):
    reopen, drive, share, now = automation_fixture
    drive.source.update({item["id"]: item for item in share["11"]})
    original_mutation, original_page = getattr(drive, lost_reply), drive.list_page
    unavailable = False

    async def mutation(*args):
        nonlocal unavailable
        await original_mutation(*args)
        unavailable = True
        raise OSError("reply lost after remote mutation")

    async def page(*args):
        if unavailable:
            raise MediaWorkflowError("PROVIDER_UNAVAILABLE", "Remote view is temporarily unavailable")
        return await original_page(*args)

    monkeypatch.setattr(drive, lost_reply, mutation)
    monkeypatch.setattr(drive, "list_page", page)
    async with reopen() as (client, runtime, binding):
        task = await request(
            client,
            "POST",
            "",
            {
                "kind": "auto_save",
                "name": "Recovery",
                "url": "https://115.com/s/fixture",
                "password": "secret-fixture",
                "target": {"binding_id": binding, "root_id": "0"},
                "source_root_id": "11",
                "filename_template": "{stem}.saved{extension}",
            },
            "create",
            201,
        )
        job_id = await run(client, task, "run")
        for _ in range(60):
            row = await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND state='reconciling'", (job_id,))
            if row:
                break
            if not await runtime.run_once(now[0]):
                now[0] += 1000
        else:
            pytest.fail("Expected an unresolved remote write")
        if cancel:
            parent = await runtime.jobs.get(job_id)
            response = await client.post(
                f"/api/media/jobs/{job_id}/cancel",
                json={"expected_revision": parent["revision"]},
                headers={"Idempotency-Key": "cancel"},
            )
            assert response.status_code == 202, response.text
        assert drive.received == ["101"]

    unavailable = False
    async with reopen() as (client, runtime, _):
        finished = await advance(runtime, now, job_id)
        assert finished["state"] == ("cancelled" if cancel else "succeeded"), finished
        second = await advance(runtime, now, await run(client, task, "repeat"))
        assert second["state"] == "succeeded", second
        assert second["result"]["counts"]["saved_files"] == 0
        assert drive.received == ["101"]
        assert len([call for call in drive.calls if call[0] == "rename"]) == 1
        assert len([call for call in drive.calls if call[0] == "move"]) == 1


@pytest.mark.asyncio
async def test_organize_schedule_scans_enabled_sources_then_copies_with_the_frozen_definition(automation_fixture):
    reopen, drive, _, now = automation_fixture
    async with reopen() as (client, runtime, binding):
        for path in ("from-a", "from-b", "to"):
            drive.add(CloudEntry(binding, path, "0", path, True, 0, None, None, None))
        drive.add(CloudEntry(binding, "film", "from-a", "Known.Film.2022.mkv", False, 30, None, None, None))
        task = await request(
            client,
            "POST",
            "",
            {
                "kind": "organize",
                "name": "Organize",
                "enabled": True,
                "cron": "* * * * *",
                "target": {"binding_id": binding, "root_id": "to"},
                "sources": [{"root_id": "from-a"}, {"root_id": "from-b", "enabled": False}],
                "rename": True,
            },
            "create",
            201,
        )
        now[0] = iso_ms(task["next_run_at"])
        assert await runtime.scheduled_tick(now[0]) == 1
        history = await client.get(API + f"/{task['task_id']}/history")
        (parent,) = history.json()["data"]["items"]
        await request(client, "PATCH", "/" + task["task_id"], {"expected_revision": task["revision"], "patch": {"operation_mode": "move"}}, "edit", 200)
        finished = await advance(runtime, now, parent["job_id"])
        assert finished["state"] == "succeeded", finished
        assert len([call for call in drive.calls if call[0] == "copy"]) == 1
        assert (await drive.stat(binding, "film")).parent_id == "from-a"
        assert "from-b" not in finished["result"]["sources"]
        current = (await client.get(API + "/" + task["task_id"])).json()["data"]
        task = await request(
            client,
            "PATCH",
            "/" + task["task_id"],
            {"expected_revision": current["revision"], "patch": {"operation_mode": "copy"}},
            "restore-copy",
            200,
        )
        second = await advance(runtime, now, await run(client, task, "repeat-copy"))
        assert second["state"] == "succeeded", second
        assert second["result"]["sources"]["from-a"]["counts"] == {"confirmed_files": 0, "review_files": 0}
        assert len([call for call in drive.calls if call[0] == "copy"]) == 1


@pytest.mark.asyncio
async def test_notification_is_enqueued_with_the_terminal_job_state(automation_fixture):
    reopen, _, _, now = automation_fixture
    async with reopen() as (client, runtime, binding):
        await runtime.db.execute(
            """CREATE TRIGGER terminal_automation_notification BEFORE INSERT ON mw_outbox
               WHEN (SELECT kind='automation.run' AND state NOT IN ('succeeded','partial_success','failed','cancelled')
                     FROM mw_jobs WHERE job_id=NEW.job_id)
               BEGIN SELECT RAISE(ABORT,'automation notification preceded its terminal state'); END"""
        )
        task = await request(
            client,
            "POST",
            "",
            {"kind": "auto_save", "name": "Empty", "url": "https://115.com/s/fixture", "notify": True, "target": {"binding_id": binding, "root_id": "0"}},
            "create",
            201,
        )
        job_id = await run(client, task, "run")
        completed = await advance(runtime, now, job_id)
        assert completed["state"] == "succeeded", completed
        rows = await runtime.db.fetchall("SELECT payload_json FROM mw_outbox WHERE job_id=?", (job_id,))
        assert len(rows) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", ["cancel", "timeout"])
async def test_stopping_waiting_automation_cancels_its_child_and_notifies_once(automation_fixture, stop):
    reopen, drive, _, now = automation_fixture
    async with reopen() as (client, runtime, binding):
        task = await request(
            client,
            "POST",
            "",
            {
                "kind": "auto_save",
                "name": "Stop",
                "url": "https://115.com/s/fixture",
                "notify": True,
                "target": {"binding_id": binding, "root_id": "0"},
                "timeout_seconds": 1,
            },
            "create",
            201,
        )
        job_id = await run(client, task, "run")
        assert await runtime.run_once(now[0])
        parent = await runtime.jobs.get(job_id)
        assert parent["state"] == "waiting_external"
        if stop == "cancel":
            response = await client.post(
                f"/api/media/jobs/{job_id}/cancel",
                json={"expected_revision": parent["revision"]},
                headers={"Idempotency-Key": "cancel"},
            )
            assert response.status_code == 202, response.text
        now[0] += 2000
        completed = await advance(runtime, now, job_id)
        assert completed["state"] == ("cancelled" if stop == "cancel" else "failed"), completed
        children = await runtime.db.fetchall("SELECT state FROM mw_jobs WHERE parent_job_id=?", (job_id,))
        assert children and all(row["state"] == "cancelled" for row in children)
        assert not drive.received
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_outbox WHERE job_id=?", (job_id,)))[0] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["scan", "received", "queued"])
async def test_cancel_survives_a_crash_before_parent_control_propagates_to_the_child(automation_fixture, phase):
    reopen, drive, share, now = automation_fixture
    drive.source.update({item["id"]: item for item in share["11"]})
    async with reopen() as (client, runtime, binding):
        task = await request(
            client,
            "POST",
            "",
            {
                "kind": "auto_save",
                "name": "Stop after crash",
                "url": "https://115.com/s/fixture",
                "password": "secret-fixture",
                "target": {"binding_id": binding, "root_id": "0"},
                "source_root_id": "11",
            },
            "create",
            201,
        )
        job_id = await run(client, task, "run")
        assert await runtime.run_once(now[0])
        if phase in {"received", "queued"}:
            for _ in range(60):
                received = await runtime.db.fetchone("SELECT 1 FROM mw_jobs WHERE parent_job_id=? AND kind='plan.execute' AND state='succeeded'", (job_id,))
                if received:
                    break
                if not await runtime.run_once(now[0]):
                    now[0] += 1000
            else:
                pytest.fail("Expected the transfer to finish before its parent")
        now[0] += 1000
        if phase == "queued":
            assert await runtime.run_once(now[0])
            assert (await runtime.jobs.get(job_id))["state"] == "queued"
        else:
            claim = await runtime.jobs.claim_control("crashed-worker", now[0], 1000, external_kinds=runtime.registry.control_kinds)
            assert claim.job_id == job_id
        parent = await runtime.jobs.get(job_id)
        response = await client.post(
            f"/api/media/jobs/{job_id}/cancel",
            json={"expected_revision": parent["revision"]},
            headers={"Idempotency-Key": "cancel"},
        )
        assert response.status_code == 202, response.text

    now[0] += 2000
    async with reopen() as (client, runtime, _):
        finished = await advance(runtime, now, job_id)
        assert finished["state"] == "cancelled"
        children = await runtime.db.fetchall("SELECT state FROM mw_jobs WHERE parent_job_id=?", (job_id,))
        assert children and all(row["state"] in TERMINAL_JOB_STATES for row in children)
        if phase == "scan":
            assert all(row["state"] == "cancelled" for row in children)
            assert not drive.received
        else:
            second = await advance(runtime, now, await run(client, task, "repeat"))
            assert second["state"] == "succeeded", second
            assert second["result"]["counts"]["saved_files"] == 0
            assert drive.received == ["101"]
