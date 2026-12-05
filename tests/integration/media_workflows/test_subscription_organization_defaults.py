import httpx
import pytest

from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.tmdb import TmdbAdapter
from services.media_workflows.migrations import apply_migrations
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app


class CatalogGateway:
    def __init__(self):
        self.calls = []

    async def search(self, media_type, *, query, year):
        return {"results": [{"id": 42, "name": "Show Hero"}]} if media_type == "tv" else {"results": []}

    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        self.calls.append(append_to_response)
        return {
            "id": tmdb_id,
            "name": "Show Hero",
            "original_name": "Original Hero",
            "first_air_date": "2019-06-01",
            "genres": [{"id": 18}],
            "production_countries": [{"iso_3166_1": "US"}],
            "origin_country": ["GB"],
            "original_language": "en",
            "seasons": [{"season_number": 2, "episode_count": 9, "air_date": "2023-06-01"}],
            "keywords": {"results": [{"id": 123, "name": "space opera"}]} if "keywords" in append_to_response else None,
        }


async def _write(client, path, key, body, *, verb="post", status=202):
    operation = getattr(client, verb)
    response = await operation("/api/media/" + path, json=body, headers={"Idempotency-Key": key})
    assert response.status_code == status, response.text
    return response.json()["data"]


async def _read(client, path):
    response = await client.get("/api/media/" + path)
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_saved_organization_defaults_apply_to_frozen_preview(tmp_path):
    db = tmp_path / "media.db"
    await apply_migrations(db)
    MediaSecretVault.initialize(db)
    drive = FakeDrive()
    app = build_test_app(db, enabled=True, drive_factory=lambda _: drive)
    gateway = CatalogGateway()

    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        runtime = app.state.media_workflows
        runtime.catalog._gateway = gateway
        binding = (await runtime.library.confirm_binding(None, "fixture-principal", "fixture:account")).binding_id
        drive.add(CloudEntry(binding, "10", "0", "Inbound", True, 0, None, None, None))
        drive.add(CloudEntry(binding, "20", "0", "Library", True, 0, None, None, None))
        for key, episode, size in (("1", "01", 20), ("2", "02", 9)):
            drive.add(CloudEntry(binding, key, "10", f"Show Hero.S02E{episode}.1080p.mkv", False, size, None, None, None))

        async def finish(receipt):
            assert await runtime.run_once(runtime.jobs.clock())
            job = await _read(client, "jobs/" + receipt["job_id"])
            assert job["state"] == "succeeded", job
            return job["result"]

        scan = await finish(await _write(client, "scans", "scan", {"binding_id": binding, "root_id": "10"}))
        analysis = await finish(await _write(client, "analyses", "analyze", {"snapshot_id": scan["snapshot_id"], "mode": "tmdb"}))
        rows = (await _read(client, f"analyses/{analysis['analysis_id']}/files"))["items"]

        target = {
            "rule_id": "matching",
            "priority": 10,
            "media_type": "tv",
            "include": {
                "genre_ids": [18],
                "languages": ["en"],
                "production_countries": ["us"],
                "origin_countries": ["gb"],
                "release_years": [{"min_year": 2019, "max_year": 2020}],
                "title_keywords": ["Original Hero"],
                "tmdb_keywords": [123, "Space Opera"],
            },
            "exclude": {"title_keywords": ["space opera"], "tmdb_keywords": ["hero"], "release_years": [{"min_year": 2023, "max_year": 2023}]},
            "min_file_bytes": 20,
            "max_file_bytes": 20,
            "category_template": "Collections/Sci-fi",
            "title_template": "{title} ({year})",
            "file_template": "{title}.{year}.{episode_span}{extension}",
        }
        wrong = [
            {**target, "rule_id": "wrong-country", "priority": 50, "include": {"origin_countries": ["US"]}},
            {**target, "rule_id": "wrong-id", "priority": 49, "include": {"tmdb_keywords": [42]}},
            {**target, "rule_id": "wrong-tmdb-text", "priority": 48, "include": {"tmdb_keywords": ["hero"]}},
            {**target, "rule_id": "wrong-title", "priority": 47, "include": {"title_keywords": ["space opera"]}},
            {**target, "rule_id": "excluded", "priority": 46, "exclude": {"tmdb_keywords": [123]}},
        ]
        version = (await _read(client, "config"))["revision"]
        config = await _write(
            client,
            "config",
            "season-config",
            {
                "expected_revision": version,
                "patch": {
                    "organization": {
                        "year_strategy": "season_year",
                        "season_directory_format": "chinese_season",
                        "rules": [*wrong, target],
                    }
                },
            },
            verb="patch",
            status=200,
        )
        body = {
            "analysis_id": analysis["analysis_id"],
            "analysis_revision": rows[0]["revision"],
            "selection": {"match_ids": [row["match_id"] for row in rows]},
            "target_root_id": "20",
            "rename": True,
            "operation_mode": "copy",
        }
        old = await _write(client, "organization-plans", "frozen", body)
        await _write(
            client,
            "config",
            "first-air-config",
            {
                "expected_revision": config["revision"],
                "patch": {"organization": {"year_strategy": "first_air_date", "season_directory_format": "short_padded"}},
            },
            verb="patch",
            status=200,
        )
        assert await _write(client, "organization-plans", "frozen", body) == old

        async def preview_paths(receipt):
            planned = await finish(receipt)
            rows = (await _read(client, f"plans/{planned['plan_id']}/actions"))["items"]
            return {row["file_ref"]["file_id"]: row["after"]["relative_path"] for row in rows if row["kind"] == "copy"}

        assert await preview_paths(old) == {
            "1": "Collections/Sci-fi/Show Hero (2023)/第2季/Show Hero.2023.S02E01.mkv",
            "2": "Show Hero (2023)/第2季/Show Hero.S02E02.mkv",
        }
        new = await _write(client, "organization-plans", "fresh", body)
        assert await preview_paths(new) == {
            "1": "Collections/Sci-fi/Show Hero (2019)/S02/Show Hero.2019.S02E01.mkv",
            "2": "Show Hero (2019)/S02/Show Hero.S02E02.mkv",
        }
        assert all("keywords" in fields.split(",") for fields in gateway.calls)
        assert not {call[0] for call in drive.calls} & {"copy", "move", "rename", "mkdir"}


@pytest.mark.asyncio
async def test_tmdb_freezes_keyword_evidence_for_movies_and_season_air_date():
    from services.media_workflows.library.matcher import canonical_media

    class Gateway:
        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            return {"id": 42, "title": "Feature", "keywords": {"keywords": [{"id": 7, "name": "slapstick"}]}}

        async def get_json(self, path):
            return {"season_number": 2, "air_date": "2024-01-09", "episodes": []}

    catalog = TmdbAdapter(Gateway())
    canonical = canonical_media("movie", await catalog.details("movie", 42))
    assert canonical["tmdb_keywords"] == [{"id": 7, "name": "slapstick"}]
    assert (await catalog.season(42, 2))["air_date"] == "2024-01-09"


@pytest.mark.asyncio
async def test_subscription_uses_season_details_when_series_summary_has_no_year(tmp_path):
    class Gateway(CatalogGateway):
        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            row = await super().fetch_detail(media_type, tmdb_id, append_to_response=append_to_response)
            row["seasons"] = [{"season_number": 2, "episode_count": 1}]
            return row

        async def get_json(self, path):
            assert path == "/tv/42/season/2"
            return {"season_number": 2, "air_date": "2023-05-01", "episodes": [{"episode_number": 1, "air_date": "2023-05-01"}]}

    path = tmp_path / "metadata.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    app = build_test_app(path, enabled=True, drive_factory=lambda _: FakeDrive())
    async with app.router.lifespan_context(app):
        runtime = app.state.media_workflows
        runtime.catalog._gateway = Gateway()
        item = {"media_type": "tv", "tmdb_id": 42, "selection": {"mode": "explicit", "seasons": [2]}}
        metadata = await runtime.pipeline._metadata(item)
        assert metadata["canonical"]["season_years"] == {"2": 2023}
