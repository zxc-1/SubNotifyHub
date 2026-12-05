import json
from dataclasses import replace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry, DirectoryPage
from tests.integration.media_workflows.test_share_playback import ROOT, setup

pytestmark = pytest.mark.asyncio


async def path_grant(tmp_path, client, runtime, binding, key):
    analysis = (await runtime.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='share.analyze'"))[0]
    snapshot = await runtime.share_workbench.get(analysis)
    entry = (await runtime.share_workbench.files(analysis))["items"][0]["entry_key"]
    output = tmp_path / "strm" / key
    result = await client.post(
        ROOT + "/grants",
        headers={"Idempotency-Key": key},
        json={
            "analysis_id": analysis,
            "expected_revision": snapshot["revision"],
            "entry_keys": [entry],
            "binding_id": binding,
            "base_url": "http://test",
            "output_root": str(output),
        },
    )
    assert result.status_code == 201, result.text
    return (output / "Film.strm").read_text().strip()


async def root_receipts(runtime):
    return await runtime.db.fetchall("SELECT state FROM mw_operation_receipts WHERE kind='playback.root.mkdir'")


async def test_global_share_path_is_frozen_and_created_inside_the_selected_account(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, _):
        current = (await client.get("/api/media/config")).json()["data"]
        result = await client.patch(
            "/api/media/config",
            headers={"Idempotency-Key": "path"},
            json={"expected_revision": current["revision"], "patch": {"playback": {"share_target_path": "/分享播放/测试"}}},
        )
        assert result.status_code == 200, result.text
        drive.direct = False
        url = await path_grant(tmp_path, client, runtime, binding, "path-grant")
        assert (await client.head(url)).status_code == 503
        # A subsequent setting change cannot move the accepted materialization to a new path.
        current = await runtime.config.get()
        async with runtime.db.transaction() as tx:
            await runtime.config.update_in(tx, current["revision"], {"playback": {"share_target_path": "/别处"}}, "test")
        assert await runtime.run_once(runtime.jobs.clock())
        copied = await runtime.db.fetchone("SELECT * FROM mw_play_copies")
        assert copied["state"] == "ready"
        root = await drive.stat(binding, copied["target_root_id"])
        assert root.name == "测试"
        assert (await drive.stat(binding, root.parent_id)).name == "分享播放"
        assert all(entry.name != "别处" for entry in drive.entries.values())
        assert json.loads(copied["stage_json"])["parent_id"] == root.file_id
        assert drive.received == ["101"]


async def test_share_copy_rejects_directory_that_moved_since_listing(tmp_path):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, _):
        listed = CloudEntry(binding, "listed", "0", "分享播放", True, 0, None, None, None)
        drive.add(replace(listed, parent_id="cache", name="Moved"))
        drive.pages[binding, "0", None] = DirectoryPage((listed,), None, True)
        drive.direct = False
        url = await path_grant(tmp_path, client, runtime, binding, "drift")
        assert (await client.head(url)).status_code == 503
        assert await runtime.run_once(runtime.jobs.clock())
        row = await runtime.db.fetchone("SELECT error_code FROM mw_jobs WHERE kind='playback.materialize'")
        assert row["error_code"] == "PLAN_STALE"
        assert not [call for call in drive.calls if call[0] == "mkdir"]
        assert not drive.received


async def test_share_copy_rechecks_frozen_path_when_a_preparation_restarts(tmp_path, monkeypatch):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, _):
        drive.direct = False
        url = await path_grant(tmp_path, client, runtime, binding, "revalidate")
        assert (await client.head(url)).status_code == 503
        list_page = drive.list_page

        async def busy_preparing_stage(binding_id, parent_id, *args):
            if parent_id != "0":
                raise MediaWorkflowError("BINDING_BUSY", "temporary provider account reservation", retryable=True)
            return await list_page(binding_id, parent_id, *args)

        now = runtime.jobs.clock()
        with monkeypatch.context() as patch:
            patch.setattr(drive, "list_page", busy_preparing_stage)
            assert await runtime.run_once(now)
        copy = await runtime.db.fetchone("SELECT job_id,target_root_id FROM mw_play_copies")
        assert (await runtime.jobs.get(copy["job_id"]))["state"] == "waiting_retry"
        old_root = await drive.stat(binding, copy["target_root_id"])
        drive.add(replace(old_root, parent_id="cache"))
        drive.add(replace(old_root, file_id="replacement"))
        now += 60_000
        runtime.jobs.clock = runtime.runner._clock = lambda: now
        assert await runtime.run_once(now)
        row = await runtime.jobs.get(copy["job_id"])
        assert row["error"] and row["error"]["code"] == "PLAN_STALE"
        assert [call[3] for call in drive.calls if call[0] == "mkdir"] == ["分享播放"]
        assert not drive.received


async def test_share_copy_can_restart_after_cancelling_with_only_a_shared_root_created(tmp_path, monkeypatch):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, _):
        drive.direct = False
        url = await path_grant(tmp_path, client, runtime, binding, "cancel")
        assert (await client.head(url)).status_code == 503
        old = await runtime.db.fetchone("SELECT copy_id,job_id FROM mw_play_copies")
        staging = runtime.playback_copies.staging
        ensure = staging.ensure

        async def cancel_before_staging(claim, *args):
            row = await runtime.jobs.get(claim.job_id)
            await runtime.jobs.cancel(claim.job_id, row["revision"])
            return await ensure(claim, *args)

        with monkeypatch.context() as patch:
            patch.setattr(staging, "ensure", cancel_before_staging)
            assert await runtime.run_once(runtime.jobs.clock())
        assert (await runtime.jobs.get(old["job_id"]))["state"] == "cancelled"
        assert [row["state"] for row in await root_receipts(runtime)] == ["confirmed"]
        assert not drive.received

        assert (await client.head(url)).status_code == 503
        assert await runtime.run_once(runtime.jobs.clock())
        row = await runtime.db.fetchone("SELECT copy_id,state FROM mw_play_copies WHERE state<>'deleted'")
        assert row["copy_id"] != old["copy_id"]
        assert row["state"] == "ready"
        assert [call[3] for call in drive.calls if call[0] == "mkdir"].count("分享播放") == 1
        assert drive.received == ["101"]


@pytest.mark.parametrize("cancel", [False, True])
async def test_share_directory_reconciles_lost_mkdir_and_list_responses_after_reopen(tmp_path, monkeypatch, cancel):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, _):
        drive.direct = False
        url = await path_grant(tmp_path, client, runtime, binding, "reopen")
        assert (await client.head(url)).status_code == 503
        job_id = (await runtime.db.fetchone("SELECT job_id FROM mw_play_copies"))[0]
        mkdir, list_page = drive.mkdir, drive.list_page
        source_page = runtime.share_workbench.sources.page
        read_lost = False

        async def lost_mkdir(*args):
            nonlocal read_lost
            result = await mkdir(*args)
            if args[2] == "分享播放":
                read_lost = True
                raise OSError("directory was created before the response was lost")
            return result

        async def lost_observation(*args):
            nonlocal read_lost
            if args[1] == "0" and read_lost:
                read_lost = False
                raise OSError("directory listing temporarily unavailable")
            return await list_page(*args)

        monkeypatch.setattr(drive, "mkdir", lost_mkdir)
        monkeypatch.setattr(drive, "list_page", lost_observation)
        now = runtime.jobs.clock()
        assert await runtime.run_once(now)
        row = await runtime.jobs.get(job_id)
        assert row["state"] == "reconciling"
        assert row["error"]["code"] == "OPERATION_OUTCOME_UNKNOWN"
        assert [row["state"] for row in await root_receipts(runtime)] == ["unknown"]
        if cancel:
            await runtime.jobs.cancel(job_id, row["revision"])

        await runtime.stop()
        await runtime.start()
        runtime.share_workbench.sources.page = source_page
        now += 120_000
        runtime.jobs.clock = runtime.runner._clock = lambda: now
        for _ in range(3):
            await runtime.run_once(now)
        assert (await runtime.jobs.get(job_id))["state"] == ("cancelled" if cancel else "succeeded")
        assert [row["state"] for row in await root_receipts(runtime)] == ["confirmed"]
        assert [call[3] for call in drive.calls if call[0] == "mkdir"].count("分享播放") == 1
        assert drive.received == ([] if cancel else ["101"])


async def test_concurrent_share_copies_recheck_an_absent_directory_before_mkdir(tmp_path, monkeypatch):
    async with setup(tmp_path) as (client, runtime, drive, binding, _, _):
        drive.direct = False
        for key in ("first-concurrent", "second-concurrent"):
            url = await path_grant(tmp_path, client, runtime, binding, key)
            assert (await client.head(url)).status_code == 503
        list_page = drive.list_page
        first_list = True
        now = runtime.jobs.clock()

        async def overlapping_listing(*args):
            nonlocal first_list
            result = await list_page(*args)
            if args[1] == "0" and first_list:
                first_list = False
                assert await runtime.run_once(now)
            return result

        monkeypatch.setattr(drive, "list_page", overlapping_listing)
        assert await runtime.run_once(now)
        now += 60_000
        runtime.jobs.clock = runtime.runner._clock = lambda: now
        for _ in range(3):
            await runtime.run_once(now)
        assert [call[3] for call in drive.calls if call[0] == "mkdir"].count("分享播放") == 1
        rows = await runtime.db.fetchall("SELECT target_root_id,state FROM mw_play_copies")
        assert len(rows) == 2
        assert rows[0]["target_root_id"] == rows[1]["target_root_id"]
        assert {row["state"] for row in rows} == {"ready"}
        assert drive.received == ["101", "101"]
