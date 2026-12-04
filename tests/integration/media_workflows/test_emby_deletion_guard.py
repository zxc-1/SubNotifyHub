"""Emby deletion webhooks wait for scan activity before dispatching managed deletes."""

import json

import pytest

from domain.media_workflows.library import CloudEntry
from tests.integration.media_workflows.test_emby_deletion_recovery import deletion_system, observe, removed
from tests.media_workflows_support import advance_job

__all__ = ["deletion_system"]
pytestmark = pytest.mark.asyncio


def _set_clock(runtime, now):
    runtime.jobs.clock = runtime.runner._clock = lambda: now[0]


async def _add_second_artifact(system):
    runtime = system.runtime
    system.drive.add(CloudEntry(system.binding, "second", "0", "Second.mkv", False, 21, "b" * 40, "second-pick", 11))
    profile = await runtime.db.fetchone("SELECT profile_id,revision FROM mw_strm_profiles")
    run = await system.client.post(
        f"/api/media/strm-profiles/{profile['profile_id']}/runs",
        json={"expected_revision": profile["revision"], "mode": "full"},
        headers={"Idempotency-Key": "generate-second"},
    )
    assert run.status_code == 202, run.text
    scan = await advance_job(runtime.runner, runtime.jobs, run.json()["data"]["job_id"])
    await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"])
    for item_id, filename in (("one", "Film.strm"), ("two", "Second.strm")):
        system.remote.items[item_id] = {"Id": item_id, "Path": str(system.output / filename), "Type": "Movie"}
    sync = await system.client.post("/api/media/emby/server/sync-items", headers={"Idempotency-Key": "sync-two-artifacts"}, json={"expected_revision": 1})
    assert sync.status_code == 200, sync.text
    assert sync.json()["data"]["observed"] == 2


async def _notifications(runtime):
    rows = await runtime.db.fetchall("SELECT payload_json FROM mw_outbox WHERE json_extract(payload_json,'$.kind')='media.emby_deletion.result' ORDER BY rowid")
    return [json.loads(row[0]) for row in rows]


@pytest.mark.parametrize("restart", [False, True])
async def test_rapid_removal_of_distinct_items_skips_both_deletes(deletion_system, restart):
    system, runtime = deletion_system, deletion_system.runtime
    await _add_second_artifact(system)
    now = [runtime.jobs.clock()]
    _set_clock(runtime, now)
    first = await removed(system, "one")
    assert first.job_id
    if restart:
        await runtime.stop()
        await runtime.start()
        _set_clock(runtime, now)

    now[0] += 1000
    second = await removed(system, "two")
    now[0] += 3000

    assert await runtime.jobs.claim("test", now[0], 30_000) is None
    assert all((system.output / name).is_file() for name in ("Film.strm", "Second.strm"))
    assert all((system.binding, file_id) in system.drive.entries for file_id in ("file", "second"))
    assert not [call for call in system.drive.calls if call[0] == "delete"]
    assert (await removed(system, "one")).job_id == first.job_id
    assert (await removed(system, "two")).job_id == second.job_id
    notices = await _notifications(runtime)
    assert [(note["outcome"], note["notification_type"]) for note in notices] == [("scan_skipped", "SYSTEM_INFO")]


async def test_single_removal_waits_three_seconds_and_ignores_duplicate_delivery(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    now = [runtime.jobs.clock()]
    _set_clock(runtime, now)
    first = await removed(system)
    now[0] += 1000
    assert (await removed(system)).job_id == first.job_id
    now[0] += 1999
    assert not await runtime.runner.run_once(now[0])
    assert (system.output / "Film.strm").is_file()

    now[0] += 1
    assert await runtime.runner.run_once(now[0])
    done = await runtime.jobs.get(first.job_id)
    assert done["state"] == "succeeded", done
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1
    assert (await removed(system)).job_id == first.job_id
    [notice] = await _notifications(runtime)
    assert (notice["outcome"], notice["notification_type"], notice["strm"], notice["cloud"]) == ("succeeded", "SYSTEM_INFO", "removed", "removed")


async def test_unmapped_removal_notifies_once_without_recording_webhook_path(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    payload = {
        "Event": "library.deleted",
        "Server": {"Id": "fixture"},
        "Item": {"Id": "unknown", "Path": "/private/deletion-path?api_key=webhook-secret", "Name": "private-media-name"},
    }
    for _ in range(2):
        assert (await runtime.emby_servers.webhook(payload, deletions=runtime.emby_deletions)).job_id is None

    [notice] = await _notifications(runtime)
    assert (notice["outcome"], notice["notification_type"]) == ("unmapped", "SYSTEM_WARNING")
    assert all(private not in json.dumps(notice) for private in ("deletion-path", "webhook-secret", "private-media-name"))
    assert not [call for call in system.drive.calls if call[0] == "delete"]


async def test_verified_reobservation_permits_a_new_removal_after_a_scan(deletion_system):
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    now = [runtime.jobs.clock()]
    _set_clock(runtime, now)
    skipped = await removed(system)
    now[0] += 1000
    assert (await removed(system, "unmapped")).job_id is None
    assert (await runtime.jobs.get(skipped.job_id))["state"] == "cancelled"
    assert [notice["outcome"] for notice in await _notifications(runtime)] == ["scan_skipped"]

    now[0] += 5000
    assert (await removed(system)).job_id == skipped.job_id
    system.remote.items["one"] = {"Id": "one", "Path": str(system.output / "Film.strm"), "Type": "Movie"}
    await runtime.emby_servers.sync_items(expected_revision=1)
    first_valid = await removed(system)
    assert first_valid.job_id and first_valid.job_id != skipped.job_id
    now[0] += 3000

    assert await runtime.runner.run_once(now[0])
    assert (await runtime.jobs.get(first_valid.job_id))["state"] == "succeeded"
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1


async def test_removals_from_an_unbound_server_do_not_join_the_deletion_window(deletion_system):
    # Only the integration-configured server is bound; another server's removal must not look like a scan here.
    system, runtime = deletion_system, deletion_system.runtime
    await observe(system, "one")
    now = [runtime.jobs.clock()]
    _set_clock(runtime, now)
    first = await removed(system)
    now[0] += 1000
    other = await runtime.emby_servers.webhook(
        {"Event": "library.deleted", "Server": {"Id": "second-server"}, "Item": {"Id": "two"}}, deletions=runtime.emby_deletions
    )
    assert (other.status, other.job_id) == ("UNKNOWN_SERVER", None)
    now[0] += 2000

    assert await runtime.runner.run_once(now[0])
    assert (await runtime.jobs.get(first.job_id))["state"] == "succeeded"
    assert len([call for call in system.drive.calls if call[0] == "delete"]) == 1
    assert [notice["outcome"] for notice in await _notifications(runtime)] == ["succeeded"]
