"""The approved share receive plan compares only identified media versions."""

import json
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from ports.app_context import bind_ctx, reset_ctx
from services.media_workflows.migrations import apply_migrations
from tests.integration.media_workflows.test_directory_analysis_surface import Catalog, created, directory, wait_for_result
from tests.integration.media_workflows.test_share_analysis_surface import Source, share
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

__all__ = ["directory"]
pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("external_edit", [False, True])
async def test_share_quality_replacement_only_removes_owned_strm(tmp_path, monkeypatch, external_edit):
    class HigherQuality:
        async def page(self, credential, parent_id, cursor):
            return [{"id": "source", "name": "Known.Film.2022.2160p.mkv", "is_dir": False, "size": 200}], None, True

    output = tmp_path / "strm"
    output.mkdir()
    db = tmp_path / "runtime.db"
    await apply_migrations(db)
    MediaSecretVault.initialize(db)
    drive = FakeDrive()
    app = build_test_app(db, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])
    token = bind_ctx(SimpleNamespace(tmdb_gateway=Catalog()))
    try:
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            runtime = app.state.media_workflows
            binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
            drive.add(CloudEntry(binding, "library", "0", "Library", True, 0, None, None, None))
            drive.add(CloudEntry(binding, "movie", "library", "Known Film (2022)", True, 0, None, None, None))
            old = CloudEntry(binding, "old", "movie", "Known.Film.2022.720p.mkv", False, 50, "a" * 40, "old-pickcode", None)
            drive.add(old)
            profile_response = await client.post(
                "/api/media/strm-profiles",
                json={
                    "name": "Library",
                    "binding_id": binding,
                    "cloud_root_id": "movie",
                    "output_root": str(output),
                    "base_url": "http://test",
                    "mode": "raw",
                    "play_mode": "redirect",
                },
                headers={"Idempotency-Key": "profile"},
            )
            assert profile_response.status_code == 201, profile_response.text
            profile = profile_response.json()["data"]
            queued = await created(
                client,
                f"/api/media/strm-profiles/{profile['profile_id']}/runs",
                "first-strm",
                {"expected_revision": profile["revision"], "mode": "full"},
            )
            scan = await advance_job(runtime.runner, runtime.jobs, queued)
            result = await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"])
            assert result["state"] == "succeeded", result
            (local,) = list(output.glob("*.strm"))
            playback_url = local.read_text().strip()

            async def validate_redirect(url):
                return url

            monkeypatch.setattr(runtime.playback.http, "validate_redirect", validate_redirect)
            playback = await client.get(playback_url)
            assert playback.status_code == 302
            assert playback.headers["location"] == "https://cdn.example.test/media"
            artifact = await runtime.db.fetchone("SELECT artifact_id FROM mw_artifacts WHERE binding_id=? AND file_id=?", (binding, old.file_id))
            artifact_id = artifact["artifact_id"]
            drive.add(CloudEntry(binding, "episode", "movie", "Known.Film.2022.S01E01.720p.mkv", False, 50, "b" * 40, None, None))
            drive.add(CloudEntry(binding, "dated", "movie", "Known.Film.2022.12.10.720p.mkv", False, 50, "c" * 40, None, None))
            runtime.share_workbench.sources = HigherQuality()
            analysis_id = await created(
                client,
                "/api/media/share-analyses",
                "analysis",
                {"url": "https://115.com/s/fixture", "password": "private-code", "binding_id": binding, "mode": "tmdb"},
            )
            await wait_for_result(client, runtime, analysis_id)
            url = "/api/media/share-analyses/" + analysis_id
            analysis = (await client.get(url)).json()["data"]
            (leaf,) = (await client.get(url + "/files")).json()["data"]["items"]
            queued = await created(
                client,
                url + "/receive-plans",
                "replacement-plan",
                {
                    "expected_revision": analysis["revision"],
                    "binding_id": binding,
                    "target_root_id": "library",
                    "selection": {"entry_keys": [leaf["entry_key"]]},
                },
            )
            plan_id = (await wait_for_result(client, runtime, queued))["plan_id"]
            plan = await runtime.plans.get(plan_id)
            (action,) = (await runtime.plans.actions(plan_id))["items"]
            assert [item["file_id"] for item in action["after"]["replacement"]["old_files"]] == [old.file_id]
            (frozen,) = plan["inputs"]["replacement_artifacts"][leaf["entry_key"]]
            assert frozen["before"]["artifact_id"] == artifact_id

            recorded = []

            async def receive(binding_id, code, password, file_id, parent):
                recorded.append("receive")
                drive.add(CloudEntry(binding_id, "new", parent, leaf["name"], False, leaf["size"], None, None, None))

            async def delete(binding_id, file_id, key):
                recorded.append("delete")
                assert file_id == old.file_id and not local.exists()
                del drive.entries[binding_id, file_id]

            monkeypatch.setattr(drive, "receive_share_file", receive, raising=False)
            monkeypatch.setattr(drive, "delete", delete, raising=False)
            if external_edit:
                local.write_text("edited outside SubNotifyHub")
            accepted = await created(
                client, f"/api/media/plans/{plan_id}/execute", "replace", {"expected_revision": plan["revision"], "digest": plan["digest"]}
            )
            result = await advance_job(runtime.runner, runtime.jobs, accepted)
            artifact_state = await runtime.db.fetchone("SELECT state FROM mw_artifacts WHERE artifact_id=?", (artifact_id,))
            grant = await runtime.db.fetchone("SELECT revoked_at_ms FROM mw_playback_grants WHERE artifact_id=?", (artifact_id,))
            cloud_file = await runtime.db.fetchone("SELECT state FROM mw_cloud_files WHERE binding_id=? AND file_id=?", (binding, old.file_id))
            if external_edit:
                assert result["state"] == "failed" and result["error"]["code"] == "PLAN_STALE", result
                assert not recorded
                assert drive.entries[binding, old.file_id] == old
                assert local.read_text() == "edited outside SubNotifyHub"
                assert artifact_state["state"] == "committed" and cloud_file["state"] == "present"
                assert grant["revoked_at_ms"] is None
            else:
                assert result["state"] == "succeeded", result
                assert recorded == ["receive", "delete"] and not local.exists()
                assert (binding, old.file_id) not in drive.entries and cloud_file["state"] == "missing"
                assert {"episode", "dated"} <= {entry.file_id for entry in drive.entries.values()}
                assert drive.entries[binding, "new"].name == "Known Film (2022).mkv"
                assert artifact_state["state"] == "revoked" and grant["revoked_at_ms"] is not None
                assert (await client.get(playback_url)).status_code == 403
    finally:
        reset_ctx(token)


class _ReplacingDrive:
    """Receives the better copy, deletes the old one, and can lose the delete or final rename reply once."""

    def __init__(self, drive, binding, old_id, leaf, case):
        self.drive, self.binding, self.old_id, self.leaf, self.case = drive, binding, old_id, leaf, case
        self.original_stat, self.original_rename = drive.stat, drive.rename
        self.recorded = []
        self.hide = False

    async def receive(self, binding_id, code, password, file_id, parent):
        self.recorded.append("receive")
        assert (self.binding, self.old_id) in self.drive.entries
        self.drive.add(CloudEntry(binding_id, "new-quality", parent, self.leaf["name"], False, self.leaf["size"], None, None, None))

    async def delete(self, binding_id, file_id, key):
        assert file_id == self.old_id
        assert self.drive.entries[self.binding, "new-quality"].parent_id == "movie-folder"
        self.recorded.append("delete")
        del self.drive.entries[binding_id, file_id]
        if self.case == "lost-delete":
            self.hide = True
            raise OSError("lost delete response")

    async def stat(self, binding_id, file_id):
        hidden_id = self.old_id if self.case == "lost-delete" else "new-quality"
        if file_id == hidden_id and self.hide:
            self.hide = False
            raise MediaWorkflowError("UPSTREAM_ERROR", "temporarily unavailable")
        return await self.original_stat(binding_id, file_id)

    async def rename(self, binding_id, file_id, name, operation_key):
        moved = await self.original_rename(binding_id, file_id, name, operation_key)
        if self.case == "lost-rename" and operation_key.endswith(":final-name"):
            self.hide = True
            raise OSError("lost final rename response")
        return moved


async def _assert_replaced(client, runtime, url, binding, old_id, finished, recorded):
    drive = runtime.drive
    assert finished["state"] == "succeeded", finished
    assert recorded == ["receive", "delete"]
    assert drive.entries[binding, "new-quality"].name == "Known Film (2022).mkv"
    assert finished["result"]["targets"][0]["name"] == "Known Film (2022).mkv"
    organized = (await client.get(url + "/files", params={"organization_state": "confirmed"})).json()["data"]["items"]
    assert [item["organization_target"]["name"] for item in organized] == ["Known Film (2022).mkv"]
    assert sum(call[0] == "rename" and call[-1].endswith(":final-name") for call in drive.calls) == 1
    assert not any(entry.name.startswith("_mw_staging_") for entry in drive.entries.values())
    persisted = await runtime.db.fetchone("SELECT state FROM mw_cloud_files WHERE binding_id=? AND file_id=?", (binding, old_id))
    assert persisted["state"] == "missing"


async def _assert_later_lower_quality_skipped(client, runtime, url, analysis, analysis_id, manifest, leaf, binding):
    async with runtime.db.transaction() as tx:
        for item in manifest["entries"]:
            if item["entry_key"] == leaf["entry_key"]:
                item["quality"] = {"resolution": "1080p"}
        await tx.execute("UPDATE mw_job_steps SET checkpoint_json=? WHERE job_id=? AND step_key='share_manifest'", (json.dumps(manifest), analysis_id))
    next_plan = await created(
        client,
        url + "/receive-plans",
        "later-lower-quality",
        {
            "expected_revision": analysis["revision"],
            "binding_id": binding,
            "target_root_id": "9",
            "selection": {"entry_keys": [leaf["entry_key"]]},
        },
    )
    next_id = (await wait_for_result(client, runtime, next_plan))["plan_id"]
    (new_action,) = (await runtime.plans.actions(next_id))["items"]
    assert new_action["kind"] == "skip" and new_action["after"]["reason_code"] == "QUALITY_NOT_BETTER"


@pytest.mark.parametrize("case", ["higher", "lower", "same", "drift", "lost-delete", "lost-rename"])
async def test_tmdb_share_quality_plans_and_executes_with_preflight(directory, monkeypatch, case):
    async with directory() as (client, runtime, binding):
        drive = runtime.drive
        drive.add(CloudEntry(binding, "movie-folder", "9", "Known Film (2022)", True, 0, None, None, None))
        old_name = "Known.Film.2022.2160p.mkv" if case in {"lower", "same"} else "Known Film (2022).mkv"
        old_id = "old-quality"
        drive.add(CloudEntry(binding, old_id, "movie-folder", old_name, False, 50, "a" * 40, None, None))
        await runtime.db.execute(
            """INSERT INTO mw_cloud_files(binding_id,file_id,parent_id,name,is_dir,size,sha1,state,verified_at_ms)
               VALUES (?,?,'movie-folder',?,0,50,?,'present',0)""",
            (binding, old_id, old_name, "a" * 40),
        )
        url = await share(client, runtime, binding)
        analysis_id = url.rsplit("/", 1)[-1]
        async with runtime.db.transaction() as tx:
            row = await tx.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='share_manifest'", (analysis_id,))
            manifest = json.loads(row[0])
            for entry in manifest["entries"]:
                if entry.get("tmdb_id") == 10 and entry["kind"] == "video":
                    entry["quality"] = {"resolution": "720p" if case == "lower" else "2160p"}
            await tx.execute("UPDATE mw_job_steps SET checkpoint_json=? WHERE job_id=? AND step_key='share_manifest'", (json.dumps(manifest), analysis_id))
        analysis = (await client.get(url)).json()["data"]
        leaf = (await client.get(url + "/files", params={"decision": "auto"})).json()["data"]["items"][0]
        receive_plan = await created(
            client,
            url + "/receive-plans",
            "quality-plan",
            {
                "expected_revision": analysis["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [leaf["entry_key"]]},
            },
        )
        plan_id = (await wait_for_result(client, runtime, receive_plan))["plan_id"]
        plan = await runtime.plans.get(plan_id)
        actions = (await runtime.plans.actions(plan_id))["items"]
        assert len(actions) == 1 and not plan["conflicts"], plan
        action = actions[0]
        if case in {"lower", "same"}:
            assert action["kind"] == "skip" and action["after"]["reason_code"] == "QUALITY_NOT_BETTER"
        else:
            assert action["after"]["replacement"]["old_files"][0]["file_id"] == old_id
        replacing = _ReplacingDrive(drive, binding, old_id, leaf, case)
        recorded = replacing.recorded
        monkeypatch.setattr(drive, "receive_share_file", replacing.receive, raising=False)
        monkeypatch.setattr(drive, "delete", replacing.delete, raising=False)
        monkeypatch.setattr(drive, "stat", replacing.stat)
        monkeypatch.setattr(drive, "rename", replacing.rename)
        if case == "drift":
            drive.add(replace(drive.entries[binding, old_id], sha1="b" * 40))
        accepted = await created(
            client, "/api/media/plans/" + plan_id + "/execute", "quality-execute", {"expected_revision": plan["revision"], "digest": plan["digest"]}
        )
        finished = await advance_job(runtime.runner, runtime.jobs, accepted, now=[runtime.jobs.clock()])
        if case in {"lower", "same"}:
            assert finished["state"] == "succeeded" and not recorded
            assert finished["result"]["skipped"][0]["code"] == "QUALITY_NOT_BETTER"
        elif case == "drift":
            assert finished["state"] == "failed" and "delete" not in recorded
        else:
            await _assert_replaced(client, runtime, url, binding, old_id, finished, recorded)
            if case == "higher":
                await _assert_later_lower_quality_skipped(client, runtime, url, analysis, analysis_id, manifest, leaf, binding)
        assert ((binding, old_id) in drive.entries) is (case in {"lower", "same", "drift"})


async def test_tmdb_share_batch_keeps_best_version_and_its_subtitles(directory):
    class MixedQuality:
        async def page(self, credential, parent_id, cursor):
            names = ["Known.Film.2022.720p.mkv", "Known.Film.2022.720p.chs.srt", "Known.Film.2022.2160p.mkv", "Known.Film.2022.2160p.chs.srt"]
            return [{"id": str(i), "name": name, "is_dir": False, "size": 10 + i} for i, name in enumerate(names, 1)], None, True

    async with directory() as (client, runtime, binding):
        runtime.share_workbench.sources = MixedQuality()
        analysis_id = await created(
            client,
            "/api/media/share-analyses",
            "batch-analysis",
            {"url": "https://115.com/s/fixture", "password": "private-code", "binding_id": binding, "mode": "tmdb"},
        )
        await wait_for_result(client, runtime, analysis_id)
        url = "/api/media/share-analyses/" + analysis_id
        analysis = (await client.get(url)).json()["data"]
        files = (await client.get(url + "/files")).json()["data"]["items"]
        assert len(files) == 4
        queued = await created(
            client,
            url + "/receive-plans",
            "batch-plan",
            {
                "expected_revision": analysis["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [file["entry_key"] for file in files]},
            },
        )
        plan_id = (await wait_for_result(client, runtime, queued))["plan_id"]
        plan = await runtime.plans.get(plan_id)
        actions = (await runtime.plans.actions(plan_id))["items"]
        assert not plan["conflicts"], plan
        assert {action["file_ref"]["entry_key"]: action["after"].get("reason_code") for action in actions} == {
            file["entry_key"]: (("QUALITY_BATCH_DUPLICATE" if file["kind"] == "video" else "QUALITY_PRIMARY_SKIPPED") if "720p" in file["name"] else None)
            for file in files
        }


async def test_raw_share_exact_target_conflict_preserves_existing_file(directory, monkeypatch):
    async with directory() as (client, runtime, binding):
        drive = runtime.drive
        target = CloudEntry(binding, "old", "9", "Known.Film.2022.mkv", False, 50, "a" * 40, None, None)
        drive.add(target)
        runtime.share_workbench.sources = Source()
        analysis_id = await created(
            client,
            "/api/media/share-analyses",
            "raw-analysis",
            {
                "url": "https://115.com/s/fixture",
                "password": "private-code",
                "binding_id": binding,
                "mode": "raw",
            },
        )
        await wait_for_result(client, runtime, analysis_id)
        url = "/api/media/share-analyses/" + analysis_id
        analysis = (await client.get(url)).json()["data"]
        file = (await client.get(url + "/files")).json()["data"]["items"][0]
        queued = await created(
            client,
            url + "/receive-plans",
            "raw-plan",
            {
                "expected_revision": analysis["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [file["entry_key"]]},
            },
        )
        plan_id = (await wait_for_result(client, runtime, queued))["plan_id"]
        plan = await runtime.plans.get(plan_id)
        (action,) = (await runtime.plans.actions(plan_id))["items"]
        assert action["kind"] == "receive" and action["after"]["relative_path"] == target.name

        async def unexpected(*args):
            pytest.fail("a raw path conflict must be reported before a cloud write")

        monkeypatch.setattr(drive, "receive_share_file", unexpected, raising=False)
        monkeypatch.setattr(drive, "delete", unexpected, raising=False)
        response = await created(
            client,
            "/api/media/plans/" + plan_id + "/execute",
            "raw-run",
            {
                "expected_revision": plan["revision"],
                "digest": plan["digest"],
            },
        )
        job = await advance_job(runtime.runner, runtime.jobs, response)
        assert job["state"] == "failed" and job["error"]["code"] == "PATH_CONFLICT"
        assert drive.entries[binding, target.file_id] == target


@pytest.mark.parametrize("old_name", ["Unrelated.S02E03.720p.mkv", "S02E03.720p.mkv"])
@pytest.mark.parametrize("tagged_folder", [False, True])
async def test_share_tv_replacement_checks_program_identity_as_well_as_episode(directory, old_name, tagged_folder):
    async with directory() as (client, runtime, binding):

        async def search(media_type, title, year):
            return [{"id": 90, "name": "Example", "first_air_date": "2024-01-01"}] if media_type == "tv" and title == "Example" else []

        async def details(media_type, tmdb_id):
            return {"id": tmdb_id, "name": "Example", "first_air_date": "2024-01-01"}

        runtime.catalog.search, runtime.catalog.details = search, details
        folder = "Example (2024) tmdb-90" if tagged_folder else "Example (2024)"
        if tagged_folder:
            config = await runtime.config.get()
            saved = await client.patch(
                "/api/media/config",
                headers={"Idempotency-Key": "tagged-folder"},
                json={
                    "expected_revision": config["revision"],
                    "patch": {"organization": {"rules": [{"rule_id": "tv", "media_type": "tv", "title_template": folder}]}},
                },
            )
            assert saved.status_code == 200, saved.text
        runtime.drive.add(CloudEntry(binding, "show", "9", folder, True, 0, None, None, None))
        runtime.drive.add(CloudEntry(binding, "season", "show", "Season 02", True, 0, None, None, None))
        runtime.drive.add(CloudEntry(binding, "old", "season", old_name, False, 50, "a" * 40, None, None))
        url = await share(client, runtime, binding)
        analysis = (await client.get(url)).json()["data"]
        (file,) = (await client.get(url + "/files", params={"tmdb_id": 90})).json()["data"]["items"]
        queued = await created(
            client,
            url + "/receive-plans",
            "tv-plan",
            {
                "expected_revision": analysis["revision"],
                "binding_id": binding,
                "target_root_id": "9",
                "selection": {"entry_keys": [file["entry_key"]]},
            },
        )
        plan_id = (await wait_for_result(client, runtime, queued))["plan_id"]
        (action,) = (await runtime.plans.actions(plan_id))["items"]
        assert action["kind"] == "receive"
        assert ("replacement" in action["after"]) == old_name.startswith("S02E03")
