import json

import httpx
import pytest

from tests.integration.media_workflows.test_public_site_sources import site_app
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


@pytest.mark.asyncio
async def test_legacy_scoring_survives_http_search_and_restart(tmp_path):
    async with site_app(tmp_path, "web", sources=("dian115",)) as (runtime, client, sub, _):

        async def web(url, timeout):
            body = "".join(
                f'<article><h2>Film.2024.{quality}</h2><a href="magnet:?xt=urn:btih:{digit * 40}">磁力</a></article>'
                for quality, digit in (("2160p.AAC", "1"), ("1080p.Atmos", "2"))
            )
            return httpx.Response(200, text=body, headers={"Content-Type": "text/html"})

        runtime.search_sites.web_fetch = web
        changed = await client.patch(
            f"/api/media/subscriptions/{sub}",
            headers={"Idempotency-Key": "legacy-quality"},
            json={
                "expected_revision": 1,
                "policy": {"quality": {"legacy_scoring": {"scoring_factors": {"audio": True}}}},
            },
        )
        assert changed.status_code == 200, changed.text
        revision = changed.json()["data"]["revision"]
        request = {"expected_revision": revision}
        endpoint = f"/api/media/subscriptions/{sub}/search"
        created = await client.post(endpoint, headers={"Idempotency-Key": "quality-preview"}, json=request)
        assert created.status_code == 202, created.text
        job = created.json()["data"]["job_id"]
        assert await runtime.run_once(runtime.jobs.clock())
        url = f"/api/media/search-results/{job}/candidates"
        response = await client.get(url)
        assert response.status_code == 200, response.text
        candidates = response.json()["data"]["items"]
        assert [row["quality_decision"]["rank_components"]["legacy_score"] for row in candidates] == [0.1, 0.03]
        assert all(row["decision"] == "accepted" for row in candidates)
        assert not await runtime.db.fetchall("SELECT 1 FROM mw_operation_receipts")

    app = build_test_app(tmp_path / "sites.db", enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        replay = await client.post(endpoint, headers={"Idempotency-Key": "quality-preview"}, json=request)
        assert replay.status_code == 202 and replay.json()["data"]["job_id"] == job
        assert (await client.get(url)).json()["data"]["items"] == candidates
        assert not await app.state.media_workflows.run_once(app.state.media_workflows.jobs.clock())


@pytest.mark.asyncio
async def test_subscription_run_uses_its_frozen_legacy_ranking_after_restart(tmp_path):
    async with site_app(tmp_path, "web", sources=("dian115",)) as (runtime, client, sub, _):
        catalog = runtime.catalog._gateway
        endpoint = f"/api/media/subscriptions/{sub}"
        changed = await client.patch(
            endpoint,
            headers={"Idempotency-Key": "legacy-quality"},
            json={"expected_revision": 1, "policy": {"quality": {"legacy_scoring": {"scoring_factors": {"audio": True}}}}},
        )
        assert changed.status_code == 200, changed.text
        revision = changed.json()["data"]["revision"]
        request = {"expected_revision": revision}
        created = await client.post(endpoint + "/run", headers={"Idempotency-Key": "legacy-run"}, json=request)
        assert created.status_code == 202, created.text
        job_id = created.json()["data"]["job_id"]
        changed = await client.patch(
            endpoint,
            headers={"Idempotency-Key": "new-quality"},
            json={"expected_revision": revision, "policy": {"quality": {"legacy_scoring": None}}},
        )
        assert changed.status_code == 200, changed.text

    async def web(url, timeout):
        body = "".join(
            f'<article><h2>Film.2024.{quality}</h2><a href="magnet:?xt=urn:btih:{digit * 40}">磁力</a></article>'
            for quality, digit in (("2160p.AAC", "1"), ("1080p.Atmos", "2"))
        )
        return httpx.Response(200, text=body, headers={"Content-Type": "text/html"})

    app = build_test_app(tmp_path / "sites.db", enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://media.test") as client:
        runtime = app.state.media_workflows
        runtime.catalog._gateway = catalog
        runtime.search_sites.web_fetch = web
        now = [runtime.jobs.clock()]
        runtime.jobs.clock = lambda: now[0]
        runtime.runner._clock = lambda: now[0]
        for _ in range(30):
            worked = await runtime.run_once(now[0])
            row = await runtime.db.fetchone("SELECT checkpoint_json FROM mw_job_steps WHERE job_id=? AND step_key='select'", (job_id,))
            if row:
                break
            if not worked:
                now[0] += 5000
        assert row is not None, [dict(entry) for entry in await runtime.db.fetchall("SELECT kind,state,error_code,result_json FROM mw_jobs")]
        job = (await client.get(f"/api/media/jobs/{job_id}")).json()["data"]
        assert job["state"] == "waiting_external", job
        selected = json.loads(row[0])["candidates"]
        assert [item["source"]["infohash"] for item in selected] == ["2" * 40, "1" * 40]
        (child_id,) = job["result"]["dependency_job_ids"]
        child = await runtime.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (child_id,))
        assert json.loads(child[0])["infohash"] == "2" * 40
        replay = await client.post(endpoint + "/run", headers={"Idempotency-Key": "legacy-run"}, json=request)
        assert replay.status_code == 202 and replay.json()["data"]["job_id"] == job_id
        assert not await runtime.db.fetchall("SELECT 1 FROM mw_operation_receipts")
