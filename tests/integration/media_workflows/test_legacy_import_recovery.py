import asyncio
import multiprocessing
import os
from contextlib import asynccontextmanager

import httpx
import pytest

from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


@asynccontextmanager
async def session(path):
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://legacy.test") as client:
        yield client, app.state.media_workflows


def stop_after_first_imported_row(path):
    async def run():
        async with session(path) as (_, runtime):
            inserted = committed = False

            def trace(statement):
                nonlocal inserted, committed
                if statement.lstrip().startswith("INSERT INTO mw_legacy_links"):
                    inserted = True
                elif inserted and statement == "COMMIT":
                    committed = True
                elif committed:
                    # The first row and its link reached SQLite. Stop this child before the next statement.
                    os._exit(42)

            await runtime.db._conn.set_trace_callback(trace)
            await runtime.run_once(runtime.jobs.clock())

    asyncio.run(run())


@pytest.mark.asyncio
async def test_import_resumes_after_a_committed_row_and_rejects_stale_confirmations(tmp_path):
    path = tmp_path / "import.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    async with session(path) as (client, runtime):
        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture"))
        payload = {
            "source_instance_id": "legacy",
            "source_timezone": "UTC",
            "binding_mapping": {"old": binding.binding_id},
            "subscriptions": [
                {"id": key, "media_type": "movie", "tmdb_id": number, "title": key, "cloud_account_id": "old", "root_id": "100", "enabled": True}
                for number, key in enumerate(("first-film", "second-film"), start=1)
            ],
            "search_config": {"sources": ["pansou"]},
        }
        response = await client.post("/api/media/imports/mediahelp/preview", json=payload, headers={"Idempotency-Key": "preview"})
        assert response.status_code == 202, response.text
        url = "/api/media/imports/" + response.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        preview = (await client.get(url)).json()["data"]
        assert preview["can_import"] == 2 and not preview["conflicts"]
        confirmation = {"digest": preview["digest"], "expected_revision": preview["revision"]}
        stale = await client.post(url + "/commit", json={**confirmation, "digest": "different"}, headers={"Idempotency-Key": "stale"})
        assert stale.status_code == 409 and stale.json()["error"]["code"] == "PLAN_STALE"
        response = await client.post(url + "/commit", json=confirmation, headers={"Idempotency-Key": "confirm"})
        assert response.status_code == 202, response.text
        commit_id = response.json()["data"]["job_id"]

    child = multiprocessing.get_context("spawn").Process(target=stop_after_first_imported_row, args=(path,))
    child.start()
    try:
        await asyncio.to_thread(child.join, 20)
        assert child.exitcode == 42
    finally:
        if child.is_alive():
            child.kill()
            child.join()
        child.close()

    async with session(path) as (client, runtime):
        partial = (await client.get(url)).json()["data"]
        assert [row["external_id"] for row in partial["mappings"]] == ["first-film"]
        job = await runtime.db.fetchone("SELECT state,lease_until_ms FROM mw_jobs WHERE job_id=?", (commit_id,))
        assert job["state"] == "running"
        config_revision = (await runtime.config.get())["revision"]
        recovery_time = job["lease_until_ms"] + 1
        runtime.jobs.clock = lambda: recovery_time
        assert await runtime.run_once(recovery_time)
        assert (await client.get("/api/media/jobs/" + commit_id)).json()["data"]["state"] == "succeeded"
        complete = (await client.get(url)).json()["data"]
        ids = {r["external_id"]: r["local_id"] for r in complete["mappings"]}
        assert ids.keys() == {"first-film", "second-film"} and ids["first-film"] == partial["mappings"][0]["local_id"]
        rows = await runtime.db.fetchall("SELECT subscription_id,lifecycle FROM mw_subscriptions")
        assert sorted(tuple(r) for r in rows) == sorted((local_id, "paused") for local_id in ids.values())
        assert (await runtime.config.get())["revision"] == config_revision
        replay = await client.post(url + "/commit", json=confirmation, headers={"Idempotency-Key": "confirm"})
        assert replay.json()["data"]["job_id"] == commit_id
        runtime.jobs.clock = lambda: recovery_time + 24 * 60 * 60 * 1000
        expired = await client.post(url + "/commit", json=confirmation, headers={"Idempotency-Key": "expired"})
        assert expired.status_code == 409 and expired.json()["error"]["code"] == "PLAN_STALE"
        assert (await runtime.db.fetchone("SELECT count(*) FROM mw_jobs WHERE kind='legacy.import'"))[0] == 1
