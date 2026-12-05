import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from tests.integration.media_workflows.test_directory_analysis_surface import created, directory, wait_for_result
from tests.integration.media_workflows.test_share_analysis_surface import share
from tests.media_workflows_support import advance_job

__all__ = ["directory"]
pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("foreign_type", ["symlink", "directory"])
async def test_cancel_share_publication_conflict_preserves_foreign_path(directory, tmp_path, monkeypatch, foreign_type):
    async with directory() as (client, runtime, binding):
        runtime.share_playback.roots = (tmp_path,)
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        leaves = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]["items"]
        publish = runtime.share_playback._publish
        path = tmp_path / "out/Known Film (2022)/Known Film (2022).strm"
        foreign = tmp_path / "operator-file"
        foreign.write_text("keep")

        async def raced(*args, **kwargs):
            path.parent.mkdir(parents=True)
            if foreign_type == "symlink":
                path.symlink_to(foreign)
            else:
                path.mkdir()
            return await publish(*args, **kwargs)

        monkeypatch.setattr(runtime.share_playback, "_publish", raced)
        job_id = await created(
            client,
            "/api/media/share-playback/strm-runs",
            "conflict",
            {
                "analysis_id": current["analysis_id"],
                "expected_revision": current["revision"],
                "binding_id": binding,
                "entry_keys": [row["entry_key"] for row in leaves],
                "output_root": str(tmp_path / "out"),
                "base_url": "http://test",
            },
        )
        job = await advance_job(runtime.runner, runtime.jobs, job_id)
        assert job["state"] == "waiting_review", job
        await runtime.jobs.cancel(job_id, job["revision"])
        done = await advance_job(runtime.runner, runtime.jobs, job_id)
        assert done["state"] == "cancelled", done
        assert (await runtime.db.fetchone("SELECT revoked_at_ms FROM mw_share_play_sources"))[0] is not None
        assert foreign.read_text() == "keep"
        assert path.is_symlink() if foreign_type == "symlink" else path.is_dir()


async def test_tmdb_share_receive_uses_named_video_and_subtitle_targets(directory):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        leaves = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]["items"]
        build = await created(
            client,
            url + "/receive-plans",
            "organized-receive",
            {
                "expected_revision": current["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [row["entry_key"] for row in leaves]},
            },
        )
        plan_id = (await wait_for_result(client, runtime, build))["plan_id"]
        actions = (await runtime.plans.actions(plan_id))["items"]
        assert {row["after"]["relative_path"] for row in actions} == {"Known Film (2022)/Known Film (2022).mkv", "Known Film (2022)/Known Film (2022).srt"}
        plan = await runtime.plans.get(plan_id)
        assert {row["target_relative_path"] for row in plan["inputs"]["entries"]} == {row["after"]["relative_path"] for row in actions}


@pytest.mark.parametrize("cancel", [False, True])
async def test_share_organization_keeps_delivered_target_after_new_preview(directory, monkeypatch, cancel):
    async with directory() as (client, runtime, binding):
        url = await share(client, runtime, binding)
        runtime.drive.add(CloudEntry(binding, "11", "0", "Another Library", True, 0, None, None, None))
        page = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]
        entries = {row["name"]: row for row in page["items"]}
        assert set(entries) == {"Known.Film.2022.mkv", "Known.Film.2022.srt"}

        async def receive_file(binding_id, share_code, receive_code, source_file_id, parent_id):
            assert (binding_id, share_code, receive_code) == (binding, "fixture", "private-code")
            source = (await runtime.share_workbench.sources.page({"receive_code": receive_code}, "0", None))[0]
            leaf = next(item for item in source if item["id"] == source_file_id)
            runtime.drive.add(CloudEntry(binding, runtime.drive._new_id(binding), parent_id, leaf["name"], False, leaf["size"], None, None, None))

        monkeypatch.setattr(runtime.drive, "receive_share_file", receive_file, raising=False)

        async def preview(root_id):
            job_id = await created(
                client,
                url + "/receive-plans",
                "preview-" + root_id,
                {
                    "expected_revision": page["revision"],
                    "binding_id": binding,
                    "target_root_id": root_id,
                    "selection": {"entry_keys": [row["entry_key"] for row in entries.values()]},
                },
            )
            plan_id = (await wait_for_result(client, runtime, job_id))["plan_id"]
            return await runtime.plans.get(plan_id)

        async def execute(plan, key):
            return await created(
                client,
                "/api/media/plans/" + plan["plan_id"] + "/execute",
                key,
                {"expected_revision": plan["revision"], "digest": plan["digest"]},
            )

        job_id = await execute(await preview("9"), "original-delivery")
        delivered = await advance_job(runtime.runner, runtime.jobs, job_id)
        assert delivered["state"] == "succeeded", delivered
        filters = {"organization_state": "confirmed"}
        confirmed = (await client.get(url + "/files", params=filters)).json()["data"]
        assert {row["organization_target"]["name"] for row in confirmed["items"]} == {"Known Film (2022).mkv", "Known Film (2022).srt"}

        plan = await preview("11")
        assert plan["state"] == "ready"
        if cancel:
            job_id = await execute(plan, "cancelled-delivery")
            job = await runtime.jobs.get(job_id)
            await runtime.jobs.cancel(job_id, job["revision"])
            stopped = await advance_job(runtime.runner, runtime.jobs, job_id)
            assert stopped["state"] == "cancelled", stopped
            assert (await runtime.plans.get(plan["plan_id"]))["state"] == "cancelled"

        assert (await client.get(url + "/files", params=filters)).json()["data"] == confirmed


async def test_share_grants_skip_subtitles_and_name_identified_media(directory, tmp_path):
    async with directory() as (client, runtime, binding):
        runtime.share_playback.roots = (tmp_path,)
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        leaves = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]["items"]
        body = {
            "analysis_id": current["analysis_id"],
            "expected_revision": current["revision"],
            "binding_id": binding,
            "entry_keys": [row["entry_key"] for row in leaves],
            "output_root": str(tmp_path / "strm"),
            "base_url": "http://test",
        }
        response = await client.post("/api/media/share-playback/grants", json=body, headers={"Idempotency-Key": "grants"})
        assert response.status_code == 201, response.text
        assert [item["relative_path"] for item in response.json()["data"]["items"]] == ["Known Film (2022)/Known Film (2022).strm"]
        other = (await client.get(url + "/files", params={"decision": "ignored"})).json()["data"]["items"][0]
        response = await client.post(
            "/api/media/share-playback/grants", json={**body, "entry_keys": [other["entry_key"]]}, headers={"Idempotency-Key": "nonvideo"}
        )
        assert response.status_code == 422, response.text


async def test_share_strm_runs_are_queued_frozen_recoverable_and_cancellable(directory, tmp_path):
    async with directory() as (client, runtime, binding):
        runtime.share_playback.roots = (tmp_path,)
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        leaves = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]["items"]
        body = {
            "analysis_id": current["analysis_id"],
            "expected_revision": current["revision"],
            "binding_id": binding,
            "entry_keys": [row["entry_key"] for row in leaves],
            "output_root": str(tmp_path / "out"),
            "base_url": "http://test",
        }
        job_id = await created(client, "/api/media/share-playback/strm-runs", "strm-job", body)
        assert not (tmp_path / "out").exists()
        details = await runtime.db.fetchone("SELECT kind,input_json FROM mw_jobs WHERE job_id=?", (job_id,))
        assert details["kind"] == "share.strm"
        # Editing the analyzed identity does not rewrite the already accepted run.
        response = await client.patch(
            url + "/matches/" + leaves[0]["entry_key"],
            json={"expected_revision": current["revision"], "decision": "review"},
            headers={"Idempotency-Key": "unbind"},
        )
        assert response.status_code == 200, response.text
    async with directory() as (client, runtime, binding):
        runtime.share_playback.roots = (tmp_path,)
        done = await advance_job(runtime.runner, runtime.jobs, job_id)
        assert done["state"] == "succeeded", done
        assert done["result"]["generated"] == 1
        assert (tmp_path / "out/Known Film (2022)/Known Film (2022).strm").exists()
        latest = (await client.get("/api/media/share-analyses/latest")).json()["data"]
        assert latest["strm"]["job_id"] == job_id
        # Raw mode can still generate the same source after an identity is unbound.
        current = (await client.get(url)).json()["data"]
        body.update(expected_revision=current["revision"], output_root=str(tmp_path / "cancelled"), mode="raw")
        cancelled = await created(client, "/api/media/share-playback/strm-runs", "cancelled-run", body)
        job = await runtime.jobs.get(cancelled)
        await runtime.jobs.cancel(cancelled, job["revision"])
        assert (await runtime.jobs.get(cancelled))["state"] == "cancelled"
        assert not (tmp_path / "cancelled").exists()


@pytest.mark.parametrize("reissue_before_control", [False, True])
async def test_cancel_review_releases_only_its_unpublished_share_reservation(directory, tmp_path, monkeypatch, reissue_before_control):
    async with directory() as (client, runtime, binding):
        runtime.share_playback.roots = (tmp_path,)
        url = await share(client, runtime, binding)
        current = (await client.get(url)).json()["data"]
        leaves = (await client.get(url + "/files", params={"tmdb_id": 10})).json()["data"]["items"]
        body = {
            "analysis_id": current["analysis_id"],
            "expected_revision": current["revision"],
            "binding_id": binding,
            "entry_keys": [row["entry_key"] for row in leaves],
            "output_root": str(tmp_path / "out"),
            "base_url": "http://test",
        }
        publish = runtime.share_playback._publish

        async def conflict(*args, **kwargs):
            raise MediaWorkflowError("PATH_CONFLICT", "publish unavailable")

        monkeypatch.setattr(runtime.share_playback, "_publish", conflict)
        job_id = await created(client, "/api/media/share-playback/strm-runs", "review-run", body)
        job = await advance_job(runtime.runner, runtime.jobs, job_id)
        assert job["state"] == "waiting_review", job
        source = await runtime.db.fetchone("SELECT * FROM mw_share_play_sources")
        await runtime.jobs.cancel(job_id, job["revision"])
        monkeypatch.setattr(runtime.share_playback, "_publish", publish)
        if reissue_before_control:
            response = await client.post("/api/media/share-playback/grants/" + source["source_id"] + "/reissue", headers={"Idempotency-Key": "reissue"})
            assert response.status_code == 201, response.text
            replacement = response.json()["data"]["items"][0]["source_id"]
        done = await advance_job(runtime.runner, runtime.jobs, job_id)
        assert done["state"] == "cancelled", done
        assert (await runtime.db.fetchone("SELECT revoked_at_ms FROM mw_share_play_sources WHERE source_id=?", (source["source_id"],)))[0] is not None
        if reissue_before_control:
            assert (await runtime.db.fetchone("SELECT revoked_at_ms FROM mw_share_play_sources WHERE source_id=?", (replacement,)))[0] is None
        else:
            again = await created(client, "/api/media/share-playback/strm-runs", "replacement-run", body)
            assert (await advance_job(runtime.runner, runtime.jobs, again))["state"] == "succeeded"
        assert (tmp_path / "out/Known Film (2022)/Known Film (2022).strm").is_file()
