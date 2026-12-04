"""Deletion events consume verified server observations and durable cloud receipts."""

from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

from application.usecases.media_workflows.emby_deletions import DELETION_WAIT_MS
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

pytestmark = pytest.mark.asyncio


class DeletionDrive(FakeDrive):
    lose_response = False
    read_failure = False

    async def delete(self, binding_id, file_id, operation_key):
        self.calls.append(("delete", binding_id, file_id, operation_key))
        del self.entries[binding_id, file_id]
        if self.lose_response:
            self.read_failure = True
            raise OSError("lost delete response")

    async def stat(self, binding_id, file_id):
        if self.read_failure and file_id == "file":
            self.read_failure = False
            raise MediaWorkflowError("UPSTREAM_ERROR", "temporary read failure", retryable=True)
        return await super().stat(binding_id, file_id)


@pytest_asyncio.fixture
async def deletion_system(tmp_path, monkeypatch):
    path, output = tmp_path / "media.db", tmp_path / "strm"
    output.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = DeletionDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
    state = SimpleNamespace(items={}, calls=[], fail_page=False)

    def emby(request):
        state.calls.append(request.url.path)
        if request.url.path == "/System/Info":
            return httpx.Response(200, json={"Id": "fixture"})
        if request.url.path == "/Items":
            start = int(request.url.params.get("StartIndex", 0))
            if state.fail_page and start:
                return httpx.Response(503)
            items = list(state.items.values())
            return httpx.Response(200, json={"Items": items[start : start + 1], "TotalRecordCount": len(items)})
        if request.url.path.startswith("/Items/"):
            item = state.items.get(request.url.path.removeprefix("/Items/"))
            return httpx.Response(200, json=item) if item else httpx.Response(404)
        raise AssertionError(request.url)

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        await runtime.db.execute("UPDATE mw_bindings SET principal_digest=? WHERE binding_id=?", ("principal:" + binding, binding))
        entry = CloudEntry(binding, "file", "0", "Film.mkv", False, 20, "a" * 40, "pick", 10)
        drive.add(entry)
        profile = await client.post(
            "/api/media/strm-profiles",
            json={"name": "Film", "binding_id": binding, "cloud_root_id": "0", "output_root": str(output), "base_url": "http://test"},
            headers={"Idempotency-Key": "profile"},
        )
        assert profile.status_code == 201, profile.text
        run = await client.post(
            "/api/media/strm-profiles/" + profile.json()["data"]["profile_id"] + "/runs",
            json={"expected_revision": 1, "mode": "full"},
            headers={"Idempotency-Key": "generate"},
        )
        scan = await advance_job(runtime.runner, runtime.jobs, run.json()["data"]["job_id"])
        await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"])
        async with httpx.AsyncClient(transport=httpx.MockTransport(emby)) as remote:
            import core.http

            async def http_client():
                return remote

            monkeypatch.setattr(core.http, "get_http_client", http_client)
            runtime.settings.EMBY_BASE_URL, runtime.settings.EMBY_API_KEY = "http://fixture", "fixture-only"
            server = await client.patch(
                "/api/media/emby/server",
                headers={"Idempotency-Key": "emby"},
                json={"expected_revision": 0, "enabled": True, "delete_strm": True, "delete_cloud": True, "notifications": False},
            )
            assert server.status_code == 200, server.text
            yield SimpleNamespace(runtime=runtime, client=client, drive=drive, binding=binding, entry=entry, output=output, remote=state)


async def observe(system, *item_ids):
    for item_id in item_ids:
        system.remote.items[item_id] = {"Id": item_id, "Path": str(system.output / "Film.strm"), "Type": "Movie"}
    response = await system.client.post(
        "/api/media/emby/server/sync-items", headers={"Idempotency-Key": "observe-" + "-".join(item_ids)}, json={"expected_revision": 1}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def removed(system, item_id="one"):
    system.remote.items.pop(item_id, None)
    return await system.runtime.emby_servers.webhook(
        {"Event": "library.deleted", "Server": {"Id": "fixture"}, "Item": {"Id": item_id, "Path": str(system.output / "Film.strm")}},
        deletions=system.runtime.emby_deletions,
    )


async def test_unobserved_path_cannot_authorize_deletion(deletion_system):
    system = deletion_system
    decision = await removed(system, "invented")
    assert decision.job_id is None
    assert (system.output / "Film.strm").is_file()
    assert (system.binding, "file") in system.drive.entries
    assert (await system.runtime.db.fetchone("SELECT count(*) FROM mw_emby_items"))[0] == 0


async def test_paged_server_observation_enables_scanned_source_and_deduplicates_finished_webhook(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    result = await observe(system, "one")
    assert result == {"server_id": "fixture", "scanned": 1, "observed": 1}
    event = await removed(system)
    done = await advance_job(runtime.runner, runtime.jobs, event.job_id)
    assert done["state"] == "succeeded", done
    assert done["result"]["cloud"] == "removed"
    assert not (system.output / "Film.strm").exists()
    assert (system.binding, "file") not in system.drive.entries
    assert (await removed(system)).job_id == event.job_id
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1
    assert (await runtime.db.fetchone("SELECT removed_at_ms FROM mw_emby_items"))[0] is not None


async def test_shared_item_observations_release_on_each_confirmed_removal(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    result = await observe(system, "one", "two")
    assert result == {"server_id": "fixture", "scanned": 2, "observed": 2}
    assert system.remote.calls.count("/Items") == 2
    first = await removed(system, "one")
    done = await advance_job(runtime.runner, runtime.jobs, first.job_id)
    assert done["state"] == "succeeded", done
    assert done["result"]["cloud"] == "shared"
    assert (system.output / "Film.strm").is_file()
    second = await removed(system, "two")
    done = await advance_job(runtime.runner, runtime.jobs, second.job_id)
    assert done["state"] == "succeeded", done
    assert done["result"]["cloud"] == "removed"
    assert not (system.output / "Film.strm").exists()
    assert (await removed(system, "one")).job_id == first.job_id
    assert (await removed(system, "two")).job_id == second.job_id
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1


async def test_cloud_delete_lost_response_recovers_after_restart_without_resending(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    system.drive.lose_response = True
    event = await removed(system)
    assert await runtime.run_once(runtime.jobs.clock() + DELETION_WAIT_MS)
    pending = await runtime.jobs.get(event.job_id)
    assert pending["state"] == "reconciling", pending
    await runtime.stop()
    await runtime.start()
    done = await advance_job(runtime.runner, runtime.jobs, event.job_id)
    assert done["state"] == "succeeded", done
    assert done["result"]["cloud"] == "removed"
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1
    assert (await runtime.receipts.get(event.job_id + ":cloud"))["state"] == "confirmed"


@pytest.mark.parametrize("field,value", [("sha1", "b" * 40), ("pickcode", "new-pick"), ("modified_at_ms", 20), ("parent_id", "elsewhere")])
async def test_changed_cloud_identity_is_preserved(deletion_system, field, value):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    event = await removed(system)
    system.drive.add(replace(system.entry, **{field: value}))
    done = await advance_job(runtime.runner, runtime.jobs, event.job_id)
    assert done["state"] == "failed" and done["error"]["code"] == "PLAN_STALE"
    assert (system.binding, "file") in system.drive.entries
    assert not [call for call in system.drive.calls if call[0] == "delete"]


async def test_failed_second_page_does_not_publish_partial_observations(deletion_system):
    system = deletion_system
    system.remote.fail_page = True
    for item_id in ("one", "two"):
        system.remote.items[item_id] = {"Id": item_id, "Path": str(system.output / "Film.strm")}
    response = await system.client.post("/api/media/emby/server/sync-items", headers={"Idempotency-Key": "bad-page"}, json={"expected_revision": 1})
    assert response.status_code == 502, response.text
    assert (await system.runtime.db.fetchone("SELECT count(*) FROM mw_emby_items"))[0] == 0


async def test_reobserved_item_generation_uses_a_new_deletion_receipt(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    first = await removed(system)
    await advance_job(runtime.runner, runtime.jobs, first.job_id)
    # A re-created observation must not reuse the previous item's deletion receipt.
    row = await runtime.db.fetchone("SELECT * FROM mw_emby_items")
    assert row["removed_at_ms"] is not None
    # Use a second real generated artifact for the reused Emby item ID.
    system.drive.add(replace(system.entry, file_id="new-file", name="New.mkv", pickcode="new-pick"))
    profiles = (await runtime.strm_store.list_profiles())["items"]
    run = await system.client.post(
        "/api/media/strm-profiles/" + profiles[0]["profile_id"] + "/runs",
        headers={"Idempotency-Key": "new-artifact"},
        json={"expected_revision": profiles[0]["revision"], "mode": "full"},
    )
    scan = await advance_job(runtime.runner, runtime.jobs, run.json()["data"]["job_id"])
    await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"])
    system.remote.items["one"] = {"Id": "one", "Path": str(system.output / "New.strm")}
    assert (await runtime.emby_servers.sync_items())["observed"] == 1
    current = await runtime.db.fetchone("SELECT * FROM mw_emby_items")
    assert current["observation_revision"] == row["observation_revision"] + 1
    assert current["removed_at_ms"] is None
    second = await removed(system)
    assert second.job_id != first.job_id
    done = await advance_job(runtime.runner, runtime.jobs, second.job_id)
    assert done["state"] == "succeeded"
    assert (system.binding, "new-file") not in system.drive.entries


async def test_unknown_legacy_review_can_reconcile_with_scoped_admin_request(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    system.drive.lose_response = True
    event = await removed(system)
    assert await runtime.run_once(runtime.jobs.clock() + DELETION_WAIT_MS)
    await runtime.db.execute("UPDATE mw_jobs SET state='waiting_review' WHERE job_id=?", (event.job_id,))
    job = await runtime.jobs.get(event.job_id)
    url = "/api/media/emby/server/deletions/" + event.job_id + "/reconcile"
    body = {"expected_revision": job["revision"]}
    response = await system.client.post(url, headers={"Idempotency-Key": "reconcile-old-review"}, json=body)
    assert response.status_code == 202, response.text
    result = response.json()["data"]
    assert result == {
        "job_id": event.job_id,
        "state": "reconciling",
        "revision": job["revision"] + 1,
        "attempt_no": job["attempt_no"],
        "created": False,
    }
    assert (await system.client.post(url, headers={"Idempotency-Key": "reconcile-old-review"}, json=body)).json()["data"] == result
    done = await advance_job(runtime.runner, runtime.jobs, event.job_id)
    assert done["state"] == "succeeded"
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1


async def test_cancelled_unknown_deletion_finishes_receipt_without_resending(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    system.drive.lose_response = True
    event = await removed(system)
    assert await runtime.run_once(runtime.jobs.clock() + DELETION_WAIT_MS)
    job = await runtime.jobs.get(event.job_id)
    response = await system.client.post(
        "/api/media/jobs/" + event.job_id + "/cancel", headers={"Idempotency-Key": "cancel-unknown"}, json={"expected_revision": job["revision"]}
    )
    assert response.status_code == 202, response.text
    done = await advance_job(runtime.runner, runtime.jobs, event.job_id)
    assert done["state"] == "cancelled"
    assert (await runtime.receipts.get(event.job_id + ":cloud"))["state"] == "confirmed"
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1


async def test_item_observation_requires_the_configured_server_identity(deletion_system, monkeypatch):
    from application.usecases.media_workflows import emby_servers

    system, runtime = deletion_system, deletion_system.runtime
    system.remote.items["one"] = {"Id": "one", "Path": str(system.output / "Film.strm")}

    async def different_server(*args):
        return "another-server"

    monkeypatch.setattr(emby_servers, "server_identity", different_server)
    with pytest.raises(MediaWorkflowError) as error:
        await runtime.emby_servers.webhook({"Event": "library.new", "Server": {"Id": "fixture"}, "Item": {"Id": "one"}}, deletions=runtime.emby_deletions)
    assert error.value.code == "ACCOUNT_IDENTITY_CHANGED"
    assert (await runtime.db.fetchone("SELECT count(*) FROM mw_emby_items"))[0] == 0
