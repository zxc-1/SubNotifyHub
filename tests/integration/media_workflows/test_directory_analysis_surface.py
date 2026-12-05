from types import SimpleNamespace

import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from ports.app_context import bind_ctx, reset_ctx
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio


class Catalog:
    async def search(self, media_type, *, query, year=None):
        if media_type == "movie" and query == "Possible Film":
            return {"results": [{"id": 8, "title": "Possible Film", "release_date": "2019-01-01"}]}
        if media_type == "movie" and query == "Known Film":
            return {"results": [{"id": 10, "title": "Known Film", "release_date": "2022-01-01"}]}
        return {"results": []}

    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        if (media_type, tmdb_id) == ("movie", 10):
            return {"id": 10, "title": "Known Film", "release_date": "2022-01-01"}
        assert (media_type, tmdb_id) == ("movie", 8)
        return {"id": 8, "title": "Possible Film", "release_date": "2019-01-01"}


async def created(client, path, key, body):
    response = await client.post(path, json=body, headers={"Idempotency-Key": key})
    assert response.status_code == 202, response.text
    return response.json()["data"]["job_id"]


async def wait_for_result(client, runtime, job_id):
    assert await runtime.run_once(runtime.jobs.clock())
    result = await client.get(f"/api/media/jobs/{job_id}")
    job = result.json()["data"]
    assert job["state"] == "succeeded", job
    return job["result"]


@pytest.fixture
def directory(tmp_path):
    from contextlib import asynccontextmanager

    path = tmp_path / "directory.db"
    drive = FakeDrive()

    @asynccontextmanager
    async def session(*, authenticated=True):
        if not path.exists():
            await apply_migrations(path)
            MediaSecretVault.initialize(path)
        app = build_test_app(path, enabled=True, authenticated=authenticated, drive_factory=lambda _: drive)
        token = bind_ctx(SimpleNamespace(tmdb_gateway=Catalog()))
        try:
            async with (
                app.router.lifespan_context(app),
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://directory.test") as client,
            ):
                runtime = app.state.media_workflows
                binding = (await runtime.library.list_bindings()) or [(await runtime.library.confirm_binding(None, "principal", "test:account")).public()]
                binding_id = binding[0]["binding_id"]
                if not drive.entries:
                    entries = (
                        ("1", "Example.S02E03.1080p.mkv", False),
                        ("2", "Example.S02E03.2160p.mkv", False),
                        ("3", "Possible.Film.2020.mkv", False),
                        ("4", "Unknown.mkv", False),
                        ("5", "Unknown.nfo", False),
                        ("6", "Known.Film.2022.mkv", False),
                        ("9", "Library", True),
                    )
                    for file_id, name, is_dir in entries:
                        drive.add(CloudEntry(binding_id, file_id, "0", name, is_dir, 0 if is_dir else 10, None, None, None))
                yield client, runtime, binding_id
        finally:
            reset_ctx(token)

    return session


async def start_analysis(client, runtime, binding_id, *, mode="tmdb"):
    scan_id = await created(client, "/api/media/scans", "scan", {"binding_id": binding_id, "root_id": "0"})
    snapshot_id = (await wait_for_result(client, runtime, scan_id))["snapshot_id"]
    analysis_id = await created(client, "/api/media/analyses", "analysis", {"snapshot_id": snapshot_id, "mode": mode})
    assert (await wait_for_result(client, runtime, analysis_id))["analysis_id"] == analysis_id
    return f"/api/media/analyses/{analysis_id}"


@pytest.mark.parametrize(("hint", "file_ids"), [("tv", {"1", "2"}), ("movie", {"3"}), ("unknown", {"4"})])
async def test_unidentified_media_can_be_filtered_by_type_evidence(directory, hint, file_ids):
    async with directory() as (client, runtime, binding_id):
        url = await start_analysis(client, runtime, binding_id)
        params = {"decision": "review", "media_hint": hint}
        response = await client.get(url + "/files", params=params)
        assert response.status_code == 200, response.text
        rows = response.json()["data"]["items"]
        assert {row["file_id"] for row in rows} == file_ids
        assert all(row["media_hint"] == hint and row["media_type"] is None and row["tmdb_id"] is None for row in rows)
        response = await client.get(url + "/groups", params=params)
        assert response.status_code == 200, response.text
        groups = response.json()["data"]["items"]
        assert sum(group["files"] for group in groups) == len(file_ids)
        assert all(group["media_hint"] == hint and group["media_type"] is None for group in groups)


async def test_organization_state_change_rejects_stale_filtered_cursor_and_selection(directory):
    async with directory() as (client, runtime, binding_id):
        url = await start_analysis(client, runtime, binding_id, mode="raw")
        filters = {"organization_state": "pending"}
        response = await client.get(url + "/files", params=filters)
        first = response.json()["data"]["items"][0]
        async with runtime.db.transaction() as tx:
            await runtime.analysis.record_organization_in(tx, first["analysis_id"], first["match_id"], "failed")
        page = (await client.get(url + "/files", params={**filters, "limit": 1})).json()["data"]
        assert page["items"][0]["file_id"] != first["file_id"]
        assert page.get("organization_revision") == 1
        async with runtime.db.transaction() as tx:
            await runtime.analysis.record_organization_in(tx, first["analysis_id"], first["match_id"], "pending")
        response = await client.get(url + "/files", params={**filters, "limit": 1, "cursor": page["next_cursor"]})
        assert response.status_code == 422, response.text
        preview = {
            "analysis_id": first["analysis_id"],
            "analysis_revision": page["revision"],
            "selection": {"filter": filters, "organization_revision": page["organization_revision"]},
            "target_root_id": "9",
            "operation_mode": "copy",
        }
        response = await client.post("/api/media/organization-plans", json=preview, headers={"Idempotency-Key": "stale"})
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "PLAN_STALE"
        response = await client.patch(
            url + "/matches",
            json={"expected_revision": page["revision"], "decision": "review", "selection": preview["selection"]},
            headers={"Idempotency-Key": "stale-correction"},
        )
        assert response.status_code == 409 and response.json()["error"]["code"] == "PLAN_STALE"
        current = (await client.get(url + "/files", params=filters)).json()["data"]
        assert current["revision"] == page["revision"] and current["organization_revision"] == 2
        assert current["items"][0]["file_id"] == first["file_id"]
        preview["selection"]["organization_revision"] = current["organization_revision"]
        await created(client, "/api/media/organization-plans", "fresh", preview)


async def test_reopen_latest_manual_scan_analysis_and_organization_plan(directory):
    latest_path = "/api/media/analyses/latest"
    async with directory() as (client, runtime, binding_id):
        empty = await client.get(latest_path)
        assert empty.status_code == 200, empty.text
        assert empty.json()["data"] == {"scan": None, "analysis": None, "organization": None}
        url = await start_analysis(client, runtime, binding_id)
        analysis_id = url.rsplit("/", 1)[-1]
        plan_job_id = await created(
            client,
            "/api/media/organization-plans",
            "plan",
            {
                "analysis_id": analysis_id,
                "analysis_revision": 1,
                "selection": {"filter": {"decision": "auto"}},
                "operation_mode": "copy",
                "target_root_id": "9",
            },
        )
    async with directory(authenticated=False) as (client, _, _):
        assert (await client.get(latest_path)).status_code == 401
    async with directory() as (client, runtime, binding_id):
        data = (await client.get(latest_path)).json()["data"]
        assert data["scan"]["binding_id"] == binding_id and data["scan"]["root_id"] == "0"
        assert data["scan"]["state"] == "succeeded"
        assert data["analysis"]["analysis_id"] == analysis_id and data["analysis"]["mode"] == "tmdb"
        assert data["analysis"]["snapshot_id"] == data["scan"]["snapshot_id"]
        assert data["organization"]["job_id"] == plan_job_id and data["organization"]["state"] == "queued"
        assert data["organization"]["target_root_id"] == "9" and data["organization"]["plan_id"] is None
        plan_id = (await wait_for_result(client, runtime, plan_job_id))["plan_id"]
        plan_url = f"/api/media/plans/{plan_id}"
        plan = (await client.get(plan_url)).json()["data"]
        execution_id = await created(client, plan_url + "/execute", "execute", {"expected_revision": plan["revision"], "digest": plan["digest"]})
    async with directory() as (client, runtime, _):
        queued = (await client.get(latest_path)).json()["data"]["organization"]
        assert queued["plan_id"] == plan_id and queued["plan_state"] == "executing"
        assert queued["execution_job_id"] == execution_id and queued["execution_state"] == "queued"
        assert (await wait_for_result(client, runtime, execution_id))["counts"]["confirmed_files"] == 1
        data = (await client.get(latest_path)).json()["data"]
        assert data["organization"]["plan_state"] == "complete"
        assert data["organization"]["execution_state"] == "succeeded"
