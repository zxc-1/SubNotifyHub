from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import advance_job, build_test_app

pytestmark = pytest.mark.asyncio

RULE = {
    "tmdb_id": 42,
    "title": "Series",
    "enabled": True,
    "notes": "Numbering by release",
    "mappings": [{"resource_season": 2, "resource_episodes_range": [1, 2], "tmdb_season": 1, "tmdb_episodes_range": [13, 14]}],
}
SOURCE = {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://search.invalid"}}}
EPISODE = {"season": 1, "episode": 13}


class Catalog:
    async def search(self, media_type, title, year):
        rows = {"Series": [42], "Homonym": [43, 44]}
        return [await self.details(media_type, tmdb_id) for tmdb_id in rows.get(title, ()) if media_type == "tv"]

    async def details(self, media_type, tmdb_id):
        assert media_type == "tv"
        return {
            "id": tmdb_id,
            "name": "Series" if tmdb_id == 42 else "Homonym",
            "first_air_date": "2024-01-01",
            "status": "Ended",
            "seasons": [{"season_number": 1, "episode_count": 14, "air_date": "2024-01-01"}],
        }

    async def season(self, tmdb_id, season):
        return {"season_number": season, "episodes": [{"episode_number": episode, "air_date": "2024-01-01"} for episode in range(1, 15)]}


class MappingDrive(FakeDrive):
    def __init__(self):
        super().__init__()
        self.downloads = []

    async def offline_submit(self, binding_id, magnet, parent_id):
        self.downloads.append(parent_id)
        self.add(CloudEntry(binding_id, "downloaded", parent_id, "Series.2024.S02E01.1080p.mkv", False, 100, "a" * 40, None, None))

    async def offline_page(self, binding_id, page):
        return {
            "page": page,
            "page_count": 1,
            "tasks": [{"info_hash": "a" * 40, "status": 2, "wp_path_id": stage} for stage in self.downloads],
        }


@pytest.fixture
def session(tmp_path, monkeypatch):
    path = tmp_path / "season-mappings.db"
    drive = MappingDrive()
    catalog = Catalog()

    async def search(url, params, timeout):
        assert url == "https://search.invalid/api/search"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {
                    "total": 1,
                    "merged_by_type": {
                        "magnet": [
                            {
                                "note": "Series.2024.S02E01.1080p",
                                "url": "magnet:?xt=urn:btih:" + "a" * 40,
                            }
                        ]
                    },
                },
            },
        )

    monkeypatch.setattr(PansouSource, "_get", staticmethod(search))

    @asynccontextmanager
    async def opened():
        if not path.exists():
            await apply_migrations(path)
            MediaSecretVault.initialize(path)
        app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
        async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mapping.test") as client:
            runtime = app.state.media_workflows
            for method in ("search", "details", "season"):
                monkeypatch.setattr(runtime.catalog, method, getattr(catalog, method))
            bound = await runtime.library.list_bindings()
            binding = bound[0]["binding_id"] if bound else (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
            yield client, runtime, binding

    return opened


async def request(client, method, path, *, body=None, key=None, status=200):
    response = await client.request(method, f"/api/media/{path}", json=body, headers={"Idempotency-Key": key} if key else None)
    assert response.status_code == status, response.text
    return response.json().get("data")


async def configure(client, key, rules, *, status=200):
    current = await request(client, "GET", "config")
    return await request(
        client,
        "PATCH",
        "config",
        body={"expected_revision": current["revision"], "patch": {**SOURCE, "season_mappings": rules}},
        key=key,
        status=status,
    )


@pytest.mark.parametrize(
    "rules",
    [
        [RULE, RULE],
        [{**RULE, "mappings": [RULE["mappings"][0], {**RULE["mappings"][0], "tmdb_season": 3}]}],
        [{**RULE, "mappings": [{**RULE["mappings"][0], "tmdb_episodes_range": [13, 15]}]}],
        [{**RULE, "mappings": [{**RULE["mappings"][0], "resource_episodes_range": [2, 1]}]}],
        [
            {
                **RULE,
                "mappings": [
                    RULE["mappings"][0],
                    {
                        "resource_season": 1,
                        "resource_episodes_range": [13, 13],
                        "tmdb_season": 1,
                        "tmdb_episodes_range": [15, 15],
                    },
                ],
            }
        ],
    ],
)
async def test_conflicting_season_mapping_configuration_is_atomic(session, rules):
    async with session() as (client, _, _):
        valid = await configure(client, "valid", [RULE])
        assert valid["values"]["season_mappings"] == [RULE]
        await configure(client, "invalid", rules, status=422)
        current = await request(client, "GET", "config")
        assert current["revision"] == valid["revision"] and current["values"]["season_mappings"] == [RULE]


async def submit(client, path, key, body):
    return (await request(client, "POST", path, body=body, key=key, status=202))["job_id"]


async def finish(runtime, job_id):
    job = await advance_job(runtime.runner, runtime.jobs, job_id)
    assert job["state"] == "succeeded", job
    return job["result"]


async def test_directory_mapping_is_frozen_on_claim_and_does_not_change_catalog_numbering(session):
    async with session() as (client, runtime, binding):
        await configure(client, "on", [RULE])
        for file_id, filename in (
            ("release", "Series.2024.S02E01.mkv"),
            ("catalog", "Series.2024.S01E13.mkv"),
            ("other", "Other.2024.S02E01.mkv"),
        ):
            runtime.drive.add(CloudEntry(binding, file_id, "0", filename, False, 100, "a" * 40, None, None))
        job_id = await submit(client, "scans", "scan", {"binding_id": binding, "root_id": "0"})
        snapshot_id = (await finish(runtime, job_id))["snapshot_id"]
        analysis = await submit(client, "analyses", "with-mapping", {"snapshot_id": snapshot_id, "mode": "tmdb"})
        await configure(client, "off", [{**RULE, "enabled": False}])
    async with session() as (client, runtime, _):
        config = await request(client, "GET", "config")
        assert config["values"]["season_mappings"][0]["enabled"] is False
        await finish(runtime, analysis)
        rows = (await request(client, "GET", f"analyses/{analysis}/files"))["items"]
        items = {row["file_id"]: row for row in rows}
        assert items["release"]["episodes"] == [EPISODE]
        assert items["release"]["evidence"]["original"]["episodes"] == [{"season": 2, "episode": 1}]
        assert "EPISODE_MAPPING_APPLIED" in items["release"]["evidence"]["reasons"]
        assert items["catalog"]["episodes"] == [EPISODE]
        assert "EPISODE_MAPPING_APPLIED" not in items["catalog"]["evidence"]["reasons"]
        assert items["other"]["decision"] == "review" and items["other"]["episodes"] == []
        analysis = await submit(client, "analyses", "without-mapping", {"snapshot_id": snapshot_id, "mode": "tmdb"})
        await finish(runtime, analysis)
        rows = (await request(client, "GET", f"analyses/{analysis}/files"))["items"]
        assert next(row for row in rows if row["file_id"] == "release")["episodes"] == [{"season": 2, "episode": 1}]
        cleared = await configure(client, "clear", [])
        assert cleared["values"]["season_mappings"] == []


async def test_subscription_preview_selects_mapped_release_and_a_run_uses_it_as_confirmed_inventory(session):
    async with session() as (client, runtime, binding):
        await configure(client, "on", [RULE])
        item = await request(
            client,
            "POST",
            "subscriptions",
            body={
                "media_type": "tv",
                "tmdb_id": 42,
                "title": "Series",
                "target": {"binding_id": binding, "root_id": "0"},
                "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 13, "max_episode": 13}}},
                "policy": {"organize": False, "generate_strm": False},
            },
            key="sub",
            status=201,
        )
        item = item["subscription"]
        subscription = item["subscription_id"]
        preview = await submit(client, f"subscriptions/{subscription}/search", "preview", {"expected_revision": item["revision"]})
        await finish(runtime, preview)
        entries = (await request(client, "GET", f"search-results/{preview}/candidates"))["items"]
        assert [(entry["decision"], entry["media"]["episodes"]) for entry in entries] == [("accepted", [{"media_type": "tv", "tmdb_id": 42, **EPISODE}])]

        runtime.drive.add(CloudEntry(binding, "verified", "0", "Series.2024.S02E01.mkv", False, 100, "a" * 40, None, None))
        run = await submit(client, f"subscriptions/{subscription}/run", "run", {"expected_revision": item["revision"]})
        await finish(runtime, run)
        stored = await runtime.db.fetchone("SELECT season,episode FROM mw_episode_files WHERE file_id='verified'")
        assert tuple(stored) == (1, 13)
        assert not any(call[0] in {"move", "copy", "rename"} for call in runtime.drive.calls)


async def test_downloaded_resource_mapping_survives_reopen_without_another_transfer(session):
    async with session() as (client, runtime, binding):
        await configure(client, "on", [RULE])
        result = await request(
            client,
            "POST",
            "subscriptions",
            body={
                "media_type": "tv",
                "tmdb_id": 42,
                "title": "Series",
                "target": {"binding_id": binding, "root_id": "0"},
                "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"min_episode": 13, "max_episode": 13}}},
                "policy": {"organize": False, "generate_strm": False},
                "run_immediately": True,
            },
            key="subscribe",
            status=201,
        )
        subscription = result["subscription"]["subscription_id"]
        run_id = result["initial_job"]["job_id"]
        await finish(runtime, run_id)
        assert len(runtime.drive.downloads) == 1
        rows = await runtime.db.fetchall("SELECT file_id,season,episode FROM mw_episode_files")
        assert [tuple(row) for row in rows] == [("downloaded", 1, 13)]
    async with session() as (client, runtime, _):
        item = await request(client, "GET", f"subscriptions/{subscription}")
        item = await request(client, "POST", f"subscriptions/{subscription}/resume", key="resume", body={"expected_revision": item["revision"]})
        run_id = await submit(client, f"subscriptions/{subscription}/run", "second-run", {"expected_revision": item["revision"]})
        await finish(runtime, run_id)
        assert len(runtime.drive.downloads) == 1
        rows = await runtime.db.fetchall("SELECT file_id,season,episode FROM mw_episode_files")
        assert [tuple(row) for row in rows] == [("downloaded", 1, 13)]


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Series.2024.S02E01-E02.1080p", ((1, 13), (1, 14))),
        ("Series.2024.S01E13.1080p", ((1, 13),)),
        ("Series.2024.S00E01.1080p", ((0, 1),)),
        ("Unrelated.2024.S02E01.1080p", ()),
        ("Series.2024.S02E01.tmdb-43.1080p", ()),
        ("Series.2024.S02.Complete.1080p", ((1, 13), (1, 14))),
    ],
)
async def test_search_evidence_maps_source_coordinates_once_after_identity_validation(title, expected):
    from domain.media_workflows.search import SearchQuery
    from services.media_workflows.search.normalizer import _magnet_evidence

    query = SearchQuery("tv", 42, "Series", None, 2024, (1,), (), (), (), (), ("magnet",), False, episode_mappings=tuple(RULE["mappings"]))
    evidence, _ = _magnet_evidence(title, query, None, None)
    assert tuple((episode.season, episode.episode) for episode in evidence.episodes) == expected


async def test_catalog_api_preserves_classification_keywords_and_season_air_date():
    from admin.routes_base import get_admin_user
    from admin.routes_media_analysis import router

    class Metadata:
        async def details(self, media_type, tmdb_id):
            return {"id": tmdb_id, "media_type": media_type, "name": "Series", "keywords": {"results": [{"id": 16, "name": "anime"}]}}

        async def season(self, tmdb_id, season):
            return {"tmdb_id": tmdb_id, "season_number": season, "name": "Season 2", "air_date": "2025-01-02", "episodes": []}

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(require_ready=lambda: None, analysis_commands=SimpleNamespace(catalog=Metadata()))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://metadata.test") as client:
        title = await request(client, "GET", "catalog/tv/42")
        season = await request(client, "GET", "catalog/tv/42?season=2")
        assert title.get("keywords") == {"results": [{"id": 16, "name": "anime"}]}
        assert season.get("air_date") == "2025-01-02"
        schema = app.openapi()["components"]["schemas"]
        assert "keywords" in schema["CatalogTitle"]["properties"]
        assert "air_date" in schema["CatalogSeason"]["properties"]
