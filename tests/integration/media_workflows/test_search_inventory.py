from dataclasses import replace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import httpx
import pytest

from application.usecases.media_workflows.transfer_jobs import record_inventory_file
from domain.media_workflows.library import CloudEntry, EpisodeKey
from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app


@pytest.mark.asyncio
async def test_preview_rechecks_quality_and_freezes_shared_inventory_across_restart(tmp_path, monkeypatch):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    catalog = {"title": "Fixture Film", "original_title": "Fixture Film", "release_date": "2024-01-01"}

    async def command(client, method, route, key, body, status=200):
        response = await client.request(method, route, json=body, headers={"Idempotency-Key": key})
        assert response.status_code == status, response.text
        return response.json()["data"]

    async def candidates(runtime, client, receipt):
        assert await runtime.run_once(runtime.jobs.clock())
        job = (await client.get("jobs/" + receipt["job_id"])).json()["data"]
        assert job["state"] == "succeeded", job
        rows = (await client.get(f"search-results/{receipt['job_id']}/candidates")).json()["data"]["items"]
        return sorted((row["decision"], row["reason_code"] or "") for row in rows)

    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/media/") as client:
        runtime = app.state.media_workflows
        monkeypatch.setattr(runtime.catalog, "details", AsyncMock(return_value=catalog))
        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
        await command(client, "PATCH", "config", "manual", {"expected_revision": 1, "patch": {"search": {"sources": [{"id": "manual", "enabled": True}]}}})
        created = await command(
            client,
            "POST",
            "subscriptions",
            "create",
            {
                "media_type": "movie",
                "tmdb_id": 9,
                "title": "Fixture Film",
                "target": {"binding_id": binding.binding_id, "root_id": "0"},
                "lifecycle": "paused",
                "run_immediately": False,
                "policy": {"search_sources": ["manual"], "quality": {"min_resolution": "1080p"}},
            },
            201,
        )
        subscription = created["subscription"]
        subscription_id = subscription["subscription_id"]
        route = "subscriptions/" + subscription_id
        revision = subscription["revision"]
        for resolution, hash_char in (("1080p", "1"), ("2160p", "2")):
            magnet = "magnet:?" + urlencode({"xt": "urn:btih:" + hash_char * 40, "dn": f"Fixture.Film.2024.{resolution}.mkv"})
            added = await command(client, "POST", route + "/sources", resolution, {"expected_revision": revision, "url": magnet})
            revision = added["revision"]
        episode = EpisodeKey("movie", 9, -1, -1)
        low = CloudEntry(binding.binding_id, "low", "0", "Fixture.Film.2024.1080p.mkv", False, 100, "a" * 40, "pick-low", 1)
        drive.add(low)
        async with runtime.db.transaction() as tx:
            await record_inventory_file(tx, low, (episode,), 1)
            await tx.execute(
                """INSERT INTO mw_subscription_items(subscription_id,season,episode,acquisition_state,artifact_state,binding_id,file_id,verified_at_ms)
                   VALUES(?,-1,-1,'verified','not_requested',?,'low',1)""",
                (subscription_id, binding.binding_id),
            )
        baseline = await command(client, "POST", route + "/search", "baseline", {"expected_revision": revision}, 202)
        assert await candidates(runtime, client, baseline) == [("rejected", "ALREADY_VERIFIED")] * 2
        changed = await command(client, "PATCH", route, "upgrade", {"expected_revision": revision, "policy": {"quality": {"min_resolution": "2160p"}}})
        revision = changed["revision"]
        frozen = await command(client, "POST", route + "/search", "upgrade-preview", {"expected_revision": revision}, 202)
        high = replace(low, file_id="high", name="Fixture.Film.2024.2160p.mkv", sha1="b" * 40, pickcode="pick-high")
        drive.add(high)
        async with runtime.db.transaction() as tx:
            await record_inventory_file(tx, high, (episode,), 2)

    reopened = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with (
        reopened.router.lifespan_context(reopened),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=reopened), base_url="http://test/api/media/") as client,
    ):
        runtime = reopened.state.media_workflows
        monkeypatch.setattr(runtime.catalog, "details", AsyncMock(return_value=catalog))
        replay = await command(client, "POST", route + "/search", "upgrade-preview", {"expected_revision": revision}, 202)
        assert replay["job_id"] == frozen["job_id"]
        assert await candidates(runtime, client, replay) == [("accepted", ""), ("rejected", "QUALITY_RESOLUTION_BELOW_MINIMUM")]
        current = await command(client, "POST", route + "/search", "new-inventory-preview", {"expected_revision": revision}, 202)
        assert await candidates(runtime, client, current) == [("rejected", "ALREADY_VERIFIED"), ("rejected", "QUALITY_RESOLUTION_BELOW_MINIMUM")]
        rows = await runtime.db.fetchall("SELECT file_id FROM mw_episode_files ORDER BY file_id")
        assert [row[0] for row in rows] == ["high", "low"]
        old_status = await runtime.db.fetchone("SELECT file_id,acquisition_state FROM mw_subscription_items WHERE subscription_id=?", (subscription_id,))
        assert tuple(old_status) == ("low", "verified")
        assert (await runtime.db.fetchone("SELECT COUNT(*) FROM mw_operation_receipts"))[0] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("selection", "expected_names"),
    [
        ({"mode": "all"}, ("正篇", "续篇")),
        ({"mode": "all", "include_specials": True}, ("特别篇", "正篇", "续篇")),
        ({"mode": "explicit", "seasons": [0]}, ("特别篇",)),
        ({"mode": "explicit", "seasons": [2]}, ("续篇",)),
    ],
)
async def test_preview_and_run_use_the_same_selected_season_keywords(tmp_path, monkeypatch, selection, expected_names):
    from domain.media_workflows.search import SourceOutcome

    path = tmp_path / "selected-seasons.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    seasons = [{"season_number": number, "name": name, "episode_count": 1} for number, name in enumerate(("特别篇", "正篇", "续篇"))]
    catalog = {"id": 9, "name": "剧名", "original_name": "Original", "first_air_date": "2024-01-01", "seasons": seasons, "status": "Returning Series"}
    observed = []

    class Source:
        async def discover(self, query, words, deadline_ms):
            observed.append((query.season_names, words))
            return SourceOutcome("pansou", "success", (), 1, 1, False, None, None, {})

    async def adapters(config, normalizer):
        return {"pansou": Source()}

    async def season(tmdb_id, number):
        assert tmdb_id == 9
        return {**seasons[number], "episodes": [{"episode_number": 1, "air_date": "2024-01-01"}]}

    async def command(client, method, route, key, body, status=200):
        response = await client.request(method, route, json=body, headers={"Idempotency-Key": key})
        assert response.status_code == status, response.text
        return response.json()["data"]

    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/media/") as client:
        runtime = app.state.media_workflows
        monkeypatch.setattr(runtime.catalog, "details", AsyncMock(return_value=catalog))
        monkeypatch.setattr(runtime.catalog, "season", season)
        runtime.search.extra_source_factory = adapters
        binding = await runtime.library.confirm_binding(None, "fixture", credential_ref("fixture-only"))
        await command(
            client,
            "PATCH",
            "config",
            "pansou",
            {"expected_revision": 1, "patch": {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "http://pansou.invalid"}}}},
        )
        created = await command(
            client,
            "POST",
            "subscriptions",
            "create",
            {
                "media_type": "tv",
                "tmdb_id": 9,
                "title": "剧名",
                "target": {"binding_id": binding.binding_id, "root_id": "0"},
                "lifecycle": "active",
                "run_immediately": False,
                "selection": selection,
                "policy": {"search_sources": ["pansou"]},
            },
            201,
        )
        item = created["subscription"]
        route = "subscriptions/" + item["subscription_id"]
        for suffix in ("search", "run"):
            receipt = await command(client, "POST", route + "/" + suffix, suffix, {"expected_revision": item["revision"]}, 202)
            await runtime.stop()
            await runtime.start()
            runtime.require_ready()
            monkeypatch.setattr(runtime.catalog, "details", AsyncMock(return_value=catalog))
            monkeypatch.setattr(runtime.catalog, "season", season)
            runtime.search.extra_source_factory = adapters
            await advance_job(runtime.runner, runtime.jobs, receipt["job_id"])
            job = (await client.get("jobs/" + receipt["job_id"])).json()["data"]
            assert job["state"] in {"succeeded", "partial_success"}, job
        assert observed == [(expected_names, ("剧名", "Original", *expected_names))] * 2
