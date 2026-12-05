import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("external_edit", [False, True])
async def test_full_sync_removes_only_owned_missing_source_artifacts(tmp_path, external_edit):
    path = tmp_path / "runtime.db"
    output = tmp_path / "strm"
    output.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[output])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        drive.add(CloudEntry(binding, "file", "0", "Film.mkv", False, 20, None, "pick", None))
        response = await client.post(
            "/api/media/strm-profiles",
            json={"name": "电影", "binding_id": binding, "cloud_root_id": "0", "output_root": str(output), "base_url": "http://test"},
            headers={"Idempotency-Key": "profile"},
        )
        assert response.status_code == 201, response.text
        profile = response.json()["data"]

        async def run(key):
            response = await client.post(
                "/api/media/strm-profiles/" + profile["profile_id"] + "/runs",
                json={"expected_revision": profile["revision"], "mode": "full"},
                headers={"Idempotency-Key": key},
            )
            assert response.status_code == 202, response.text
            scan = await advance_job(runtime.runner, runtime.jobs, response.json()["data"]["job_id"])
            return await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"])

        assert (await run("first"))["state"] == "succeeded"
        local = output / "Film.strm"
        assert local.is_file()
        del drive.entries[binding, "file"]
        original = local.read_text()
        if external_edit:
            local.write_text("external edit")
        result = await run("second")
        if external_edit:
            assert result["state"] == "waiting_review"
            assert local.read_text() == "external edit"
            local.write_text(original)
            response = await client.post(
                "/api/media/jobs/" + result["job_id"] + "/resume",
                json={"expected_revision": result["revision"], "reason": "restored managed content"},
                headers={"Idempotency-Key": "resume-cleanup"},
            )
            assert response.status_code == 202, response.text
            resumed = await advance_job(runtime.runner, runtime.jobs, result["job_id"])
            assert resumed["state"] == "succeeded", resumed
            assert not local.exists()
        else:
            assert result["state"] == "succeeded", result
            assert not local.exists()
            assert result["result"]["removed"] == 1
            artifact = await runtime.db.fetchone("SELECT state FROM mw_artifacts")
            assert artifact["state"] == "revoked"
            assert (await runtime.db.fetchone("SELECT revoked_at_ms FROM mw_playback_grants"))[0] is not None


async def test_existing_mapping_can_change_output_and_relocate_owned_artifact(tmp_path):
    path = tmp_path / "runtime.db"
    output = tmp_path / "old"
    target = tmp_path / "new"
    output.mkdir()
    target.mkdir()
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive, allowed_roots=[tmp_path])
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "fixture")).binding_id
        drive.add(CloudEntry(binding, "file", "0", "Film.mkv", False, 20, None, "pick", None))
        response = await client.post(
            "/api/media/strm-profiles",
            json={"name": "电影", "binding_id": binding, "cloud_root_id": "0", "output_root": str(output), "base_url": "http://test"},
            headers={"Idempotency-Key": "profile"},
        )
        profile = response.json()["data"]
        route = "/api/media/strm-profiles/" + profile["profile_id"]

        async def run(key, revision):
            response = await client.post(route + "/runs", json={"expected_revision": revision, "mode": "full"}, headers={"Idempotency-Key": key})
            assert response.status_code == 202, response.text
            scan = await advance_job(runtime.runner, runtime.jobs, response.json()["data"]["job_id"])
            return await advance_job(runtime.runner, runtime.jobs, scan["result"]["strm_job_id"])

        assert (await run("first", 1))["state"] == "succeeded"
        original = (output / "Film.strm").read_text()
        response = await client.patch(route, json={"expected_revision": 1, "output_root": str(target)}, headers={"Idempotency-Key": "move-output"})
        assert response.status_code == 200, response.text
        assert (await run("second", 2))["state"] == "succeeded"
        assert not (output / "Film.strm").exists()
        assert (target / "Film.strm").read_text() == original
        assert (await runtime.db.fetchone("SELECT absolute_path FROM mw_artifacts"))[0] == str(target / "Film.strm")
