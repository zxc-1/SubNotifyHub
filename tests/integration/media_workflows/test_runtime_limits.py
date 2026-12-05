import asyncio

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_support import build_test_app

pytestmark = pytest.mark.asyncio


async def test_saved_scan_limit_reserves_workers_for_other_kinds(media_client):
    from tests.unit.media_workflows.test_jobs import command

    jobs = media_client.runtime.jobs
    first = await jobs.create(command("first", priority=99))
    second = await jobs.create(command("second", priority=98))
    other = await jobs.create(command("other", kind="library.analyze"))
    changed = await media_client.patch(
        "/api/media/config", headers={"Idempotency-Key": "one-scan"}, json={"expected_revision": 1, "patch": {"scan_concurrency": 1}}
    )
    assert changed.status_code == 200
    now = jobs.clock()
    assert (await jobs.claim("worker-one", now, 60_000)).job_id == first.job_id
    assert [row["job_id"] for row in (await jobs.list(view="queue"))["items"]] == [other.job_id]
    assert (await jobs.claim("worker-two", now, 60_000)).job_id == other.job_id
    assert await jobs.claim("worker-three", now, 60_000) is None
    changed = await media_client.patch(
        "/api/media/config", headers={"Idempotency-Key": "two-scans"}, json={"expected_revision": 2, "patch": {"scan_concurrency": 2}}
    )
    assert changed.status_code == 200
    assert (await jobs.claim("worker-three", now, 60_000)).job_id == second.job_id


async def test_config_patch_resizes_live_workers_playback_and_scheduler(tmp_path):
    db = tmp_path / "runtime.db"
    await apply_migrations(db)
    MediaSecretVault.initialize(db)
    app = build_test_app(db, enabled=True, background=True)
    runtime = app.state.media_workflows
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        async with runtime.playback.stream_slot():
            response = await client.patch(
                "/api/media/config",
                headers={"Idempotency-Key": "limits"},
                json={"expected_revision": 1, "patch": {"worker_concurrency": 1, "playback": {"max_streams": 1, "max_total_bytes_per_second": 100}}},
            )
            assert response.status_code == 200
            with pytest.raises(MediaWorkflowError, match="并发"):
                async with runtime.playback.stream_slot():
                    pytest.fail("A previously active stream already occupies the new limit")
        async with asyncio.timeout(3):
            while True:
                health = (await client.get("/api/media/health")).json()["data"]
                if health["worker"]["active"] == 2 and health["scheduler_last_tick_at"]:
                    break
                await asyncio.sleep(0.02)
        assert health["scheduler"]["active"] and runtime.playback._rate == 100
        # active 数的是 worker 循环（同时执行上限加一个控制位），同时执行的上限单独给
        assert health["worker"]["capacity"] == 1
        await client.patch("/api/media/config", headers={"Idempotency-Key": "grow"}, json={"expected_revision": 2, "patch": {"worker_concurrency": 4}})
        grown = (await client.get("/api/media/health")).json()["data"]["worker"]
        assert (grown["active"], grown["capacity"]) == (5, 4)
    assert runtime.scheduler_task is None


async def test_schema_checksum_reports_same_diagnostic_through_health_and_capabilities(tmp_path):
    import sqlite3
    from contextlib import closing

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE mw_schema_versions SET checksum='edited' WHERE version=1")
        db.commit()
    app = build_test_app(path, enabled=True)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        health = await client.get("/api/media/health")
        capabilities = (await client.get("/api/media/capabilities")).json()["data"]
        assert health.status_code == 503
        assert capabilities["features"]["tasks"]["reason"] == "MEDIA_SCHEMA_MISMATCH"
        details = health.json()["error"]["details"]
        assert details["backend_ready"] is False and details["backend_reason"] == "MEDIA_SCHEMA_MISMATCH"
        assert details["worker"]["active"] == 0
