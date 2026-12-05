import json
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.library import CloudEntry
from domain.media_workflows.models import CommandContext, JobCommand
from integrations.media_workflows.secret_vault import MediaSecretVault
from ports.app_context import bind_ctx, reset_ctx
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from tests.integration.media_workflows.test_directory_analysis_surface import directory, start_analysis
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app

__all__ = ["directory"]


async def seed(db, jobs):
    context = CommandContext("admin:test", "admin_api", "r", "trace", "native:test")
    scan = await jobs.create(JobCommand("library.scan", "0", "scan", {}, 1, "library:default", context))
    await db.execute("INSERT INTO mw_bindings VALUES ('b','pan115','fixture','fixture',1,'verified',1,1)")
    await db.execute(
        "INSERT INTO mw_snapshots (snapshot_id,job_id,binding_id,root_id,scope_json,state,created_at_ms) VALUES ('s',?,'b','0','{}','complete',1)",
        (scan.job_id,),
    )
    for index, (name, size) in enumerate((("Example.S02E03.1080p.mkv", 100), ("Example.S02E03.2160p.mkv", 200), ("Unknown.mkv", 70)), 1):
        await db.execute(
            "INSERT INTO mw_cloud_files (binding_id,file_id,parent_id,name,is_dir,size,verified_at_ms) VALUES ('b',?,'0',?,0,?,1)",
            (str(index), name, size),
        )
        data = {"binding_id": "b", "file_id": str(index), "parent_id": "0", "name": name, "size": size, "is_dir": False, "sha1": None, "modified_at_ms": None}
        await db.execute("INSERT INTO mw_snapshot_entries VALUES ('s','b',?,?,?)", (str(index), name, json.dumps(data)))
    return context


@pytest.mark.asyncio
async def test_group_correction_rebuilds_confirmed_seasons_and_preserves_unselected_files(tmp_path):
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.analyzer import Analyzer
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.stores.analysis import AnalysisStore

    path = tmp_path / "analysis.db"
    await apply_migrations(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    store = AnalysisStore(db, jobs)

    async def search(media_type, title, year):
        return [{"id": 32, "name": "Example", "first_air_date": "2024-02-14"}] if title == "Example" else []

    async def details(media_type, tmdb_id):
        return {"id": tmdb_id, "name": "Example", "first_air_date": "2024-02-14"}

    try:
        context = await seed(db, jobs)
        scan = (await jobs.list(kind="library.scan"))["items"][0]
        claim = await jobs.claim("fixture", 100, 1000)
        await jobs.finish(claim, "succeeded", {"snapshot_id": "s"})
        assert claim.job_id == scan["job_id"]
        job = await jobs.create(JobCommand("library.analyze", "s", "analyze", {"snapshot_id": "s", "mode": "tmdb"}, 1, "library:default", context))
        registry = JobRegistry()
        registry.register("library.analyze", Analyzer(store, MediaMatcher(SimpleNamespace(search=search, details=details))).handle)
        await JobRunner(jobs, registry, worker_id="analyst", lease_ms=1000, heartbeat_ms=100).run_once()
        analysis_id = (await jobs.get(job.job_id))["result"]["analysis_id"]
        previous = await store.get(analysis_id)
        assert previous["summary"]["unique_episodes"] == 1
        assert previous["summary"]["version_files"] == 2
        assert previous["summary"]["total_bytes"] == 370
        first = await store.list_files(analysis_id, filters={"tmdb_id": 32}, limit=1)
        second = await store.list_files(analysis_id, filters={"tmdb_id": 32}, limit=1, cursor=first["next_cursor"])
        frozen = await store.freeze_selection(analysis_id, previous["revision"], {"filter": {"tmdb_id": 32}})
        assert {row["match_id"] for row in frozen} == {first["items"][0]["match_id"], second["items"][0]["match_id"]}
        async with db.transaction() as tx:
            await store.confirm_in(tx, analysis_id, previous["revision"])
        published = await store.confirmed_matches(analysis_id, previous["revision"], binding_id="b", file_ids=["1", "2"])
        assert len(published) == 2
        episodes = {row["match_id"]: [{"season": 1, "episode": 15}] for row in frozen}
        async with db.transaction() as tx:
            changed = await store.correct_in(
                tx,
                analysis_id,
                previous["revision"],
                {"group_keys": [frozen[0]["group_key"]]},
                decision="manual",
                canonical={"media_type": "tv", "tmdb_id": 32, "title": "Example", "year": 2024},
                episode_map=episodes,
            )
        current = await store.get(analysis_id)
        assert current["revision"] == previous["revision"] + 1 and current["confirmed_revision"] is None
        assert all(row["episodes"] == [{"season": 1, "episode": 15}] for row in changed["items"])
        reread = await store.list_groups(analysis_id, filters={"tmdb_id": 32})
        assert reread["items"][0]["seasons"] == [1]
        assert all(row["evidence"]["original"]["episodes"] == [{"season": 2, "episode": 3}] for row in changed["items"])
        assert [(row["season"], row["episode"]) for row in await db.fetchall("SELECT * FROM mw_episode_files ORDER BY file_id")] == [(1, 15), (1, 15)]
        with pytest.raises(MediaWorkflowError) as exc:
            await store.confirmed_matches(analysis_id, previous["revision"], binding_id="b")
        assert exc.value.code == "ANALYSIS_REVIEW_REQUIRED"
        assert (await store.list_files(analysis_id, filters={"decision": "review"}))["items"][0]["file_id"] == "3"
    finally:
        await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("batch", [False, True])
@pytest.mark.parametrize(("decision", "identity"), [("ignored", {}), ("review", {}), ("manual", {"media_type": "movie", "tmdb_id": 10})])
async def test_video_corrections_preserve_explicit_subtitles_and_update_untouched_subtitles(directory, batch, decision, identity):
    from domain.media_workflows.library import CloudEntry

    async with directory() as (client, runtime, binding):
        for file_id, name in [("10", "Known.Film.2022.srt"), ("11", "Known.Film.2022.chs.srt")]:
            runtime.drive.add(CloudEntry(binding, file_id, "0", name, False, 10, None, None, None))
        url = await start_analysis(client, runtime, binding)
        page = (await client.get(url + "/files")).json()["data"]
        files = {entry["file_id"]: entry for entry in page["items"]}
        video, manual, companion = (files[file_id] for file_id in ("6", "10", "11"))
        assert {item["evidence"]["companion_match_id"] for item in (manual, companion)} == {video["match_id"]}
        correction = await client.patch(
            url + "/matches/" + manual["match_id"],
            json={"expected_revision": manual["revision"], "decision": decision, **identity},
            headers={"Idempotency-Key": "subtitle-correction"},
        )
        assert correction.status_code == 200, correction.text
        analysis_revision = correction.json()["data"]["analysis_revision"]
        for index, tmdb_id in enumerate((8, 10), 1):
            request = {"decision": "manual", "media_type": "movie", "tmdb_id": tmdb_id}
            endpoint = url + "/matches"
            if batch:
                request.update(expected_revision=analysis_revision, selection={"match_ids": [video["match_id"]]})
            else:
                endpoint += "/" + video["match_id"]
                request["expected_revision"] = video["revision"]
            changed = await client.patch(endpoint, json=request, headers={"Idempotency-Key": f"video-correction-{index}"})
            assert changed.status_code == 200, changed.text
            page = (await client.get(url + "/files")).json()["data"]
            files = {entry["file_id"]: entry for entry in page["items"]}
            video = files["6"]
            analysis_revision = page["revision"]
            assert video["tmdb_id"] == files["11"]["tmdb_id"] == tmdb_id
            assert files["10"]["decision"] == decision
            assert files["10"]["tmdb_id"] == identity.get("tmdb_id")
            assert files["10"]["revision"] == correction.json()["data"]["revision"]


@pytest.mark.asyncio
async def test_catalog_http_models_match_sparse_search_movie_tv_and_season_payloads():
    import httpx
    from fastapi import FastAPI
    from pydantic import BaseModel

    from admin.routes_base import get_admin_user
    from admin.routes_media_analysis import router
    from integrations.media_workflows.tmdb import TmdbAdapter

    movie = {
        "id": 6,
        "title": "Movie",
        "original_title": "映画",
        "release_date": "",
        "genres": [{"id": 16, "name": "Animation"}],
        "production_countries": [{"iso_3166_1": "JP", "name": "Japan"}],
        "original_language": "ja",
        "poster_path": None,
        "overview": "Synopsis",
        "vote_average": 9.2,
        "backdrop_path": "/movie-background.jpg",
        "status": "Released",
        "alternative_titles": {"titles": [{"iso_3166_1": "US", "title": "Film"}]},
        "translations": {"translations": [{"iso_639_1": "en", "data": {"title": "Film", "runtime": 89}}]},
        "aliases": ["Film"],
    }
    tv = {
        "id": 34,
        "name": "Show",
        "original_name": "The Show",
        "first_air_date": None,
        "origin_country": ["GB"],
        "in_production": False,
        "number_of_episodes": 4,
        "seasons": [{"season_number": 0, "episode_count": 1, "air_date": None, "vote_average": 7.0}],
        "alternative_titles": {"results": [{"title": "Series"}]},
    }

    class Gateway:
        async def search(self, media_type, *, query, year):
            assert query == "Test" and year is None
            return {
                "results": [
                    {
                        "id": {"movie": 6, "tv": 34}[media_type],
                        "genre_ids": [16],
                        "vote_average": 8.5,
                        "backdrop_path": "/search-background.jpg",
                        "unpublished": True,
                    }
                ]
            }

        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            assert append_to_response == "alternative_titles,translations,keywords"
            row = {"movie": movie, "tv": tv}[media_type]
            assert tmdb_id == row["id"]
            return {**row, "unpublished": True}

        async def get_json(self, path):
            assert path == "/tv/34/season/0"
            return {"season_number": 0, "episodes": [{"episode_number": 1, "name": "Pilot", "unpublished": True}]}

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "tester"
    app.state.media_workflows = SimpleNamespace(require_ready=lambda: None, analysis_commands=SimpleNamespace(catalog=TmdbAdapter(Gateway())))
    routes = {r.path: r.response_model for r in router.routes}
    root = "/api/media/catalog"
    detail_model = routes[root + "/{media_type}/{tmdb_id}"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://analysis.test") as client:
        for media_type, row in (("movie", movie), ("tv", tv)):
            search = await client.get(root + "/search", params={"media_type": media_type, "query": "Test"})
            expected = {
                "id": row["id"],
                "genre_ids": [16],
                "media_type": media_type,
                "vote_average": 8.5,
                "backdrop_path": "/search-background.jpg",
                # 这个应用没挂 poster_cache：图片地址是 TMDB 原图
                "poster_url": None,
                "backdrop_url": "https://image.tmdb.org/t/p/w1280/search-background.jpg",
            }
            assert search.status_code == 200 and search.json()["data"] == {"items": [expected], "next_cursor": None, "total": None}
            item = routes[root + "/search"].model_validate(search.json(), strict=True).data.items[0]
            assert isinstance(item, BaseModel) and item.model_dump(exclude_unset=True) == expected
            detail = await client.get(f"{root}/{media_type}/{row['id']}")
            images = {"poster_url": None, "backdrop_url": "https://image.tmdb.org/t/p/w1280/movie-background.jpg" if media_type == "movie" else None}
            assert detail.status_code == 200 and detail.json()["data"] == {**row, "media_type": media_type, **images}
            model = detail_model.model_validate(detail.json(), strict=True).data
            assert type(model) is type(item) and model.model_dump(exclude_unset=True) == detail.json()["data"]

        season = await client.get(root + "/tv/34", params={"season": 0})
        episode = {"episode_number": 1, "name": "Pilot", "air_date": None, "overview": None}
        expected = {"tmdb_id": 34, "season_number": 0, "name": None, "episodes": [episode]}
        assert season.status_code == 200 and season.json()["data"] == expected
        model = detail_model.model_validate(season.json(), strict=True).data
        assert isinstance(model, BaseModel) and model.model_dump(exclude_unset=True) == expected
        assert isinstance(model.episodes[0], BaseModel)
        assert (await client.get(root + "/movie/6", params={"season": 0})).status_code == 422


@pytest.mark.asyncio
async def test_admin_routes_reclassify_and_clear_with_stale_plan_and_verified_copy(tmp_path):
    import httpx
    from fastapi import FastAPI, HTTPException

    from admin.routes_base import get_admin_user
    from admin.routes_media_analysis import router
    from application.usecases.media_workflows.analysis import AnalysisCommands
    from integrations.media_workflows.secret_vault import MediaSecretVault
    from integrations.media_workflows.tmdb import TmdbAdapter
    from services.media_workflows.jobs.registry import JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.library.analyzer import Analyzer
    from services.media_workflows.library.matcher import MediaMatcher
    from services.media_workflows.stores.analysis import AnalysisStore
    from services.media_workflows.stores.events import EventStore
    from services.media_workflows.stores.idempotency import IdempotencyStore

    class Gateway:
        async def search(self, media_type, *, query, year=None):
            return {"results": []}

        async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
            if media_type == "movie":
                return {"id": tmdb_id, "title": "Correct Movie", "release_date": "2020-01-01"}
            return {"id": tmdb_id, "name": "Correct TV", "first_air_date": "2023-01-01"}

        async def get_json(self, path):
            assert path == "/tv/34/season/0"
            return {"season_number": 0, "name": "Specials", "episodes": [{"episode_number": 1, "name": "Pilot"}]}

    path = tmp_path / "api.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    store = AnalysisStore(db, jobs)
    catalog = TmdbAdapter(Gateway())
    app = FastAPI()
    app.include_router(router)

    def unavailable_user():
        raise HTTPException(401)

    app.dependency_overrides[get_admin_user] = unavailable_user
    app.state.media_workflows = SimpleNamespace(
        require_ready=lambda: None,
        backend_instance_id="native:analysis",
        analysis_commands=AnalysisCommands(store, catalog, jobs, IdempotencyStore(db, vault), EventStore(db)),
    )
    try:
        context = await seed(db, jobs)
        scan = await jobs.claim("fixture", 100, 1000)
        await jobs.finish(scan, "succeeded", {"snapshot_id": "s"})
        registry = JobRegistry()
        registry.register("library.analyze", Analyzer(store, MediaMatcher(catalog)).handle)
        runner = JobRunner(jobs, registry, worker_id="analyst", lease_ms=1000, heartbeat_ms=100)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://analysis.test") as client:
            assert (await client.get("/api/media/catalog/search", params={"query": "Example", "media_type": "tv"})).status_code == 401
            app.dependency_overrides[get_admin_user] = lambda: "tester"
            created = await client.post("/api/media/analyses", json={"snapshot_id": "s", "mode": "raw"}, headers={"Idempotency-Key": "begin"})
            assert created.status_code == 202
            assert await runner.run_once()
            analysis_id = created.json()["data"]["job_id"]
            url = f"/api/media/analyses/{analysis_id}"
            season = await client.get("/api/media/catalog/tv/34", params={"season": 0})
            assert season.status_code == 200 and season.json()["data"]["episodes"][0]["episode_number"] == 1
            page = (await client.get(url + "/files", params={"decision": "review", "limit": 1})).json()["data"]
            first = page["items"][0]
            match_id = first["match_id"]
            match_url = url + f"/matches/{match_id}"
            movie = await client.patch(
                match_url,
                json={
                    "expected_revision": 1,
                    "decision": "manual",
                    "media_type": "movie",
                    "tmdb_id": 6,
                    "episodes": [],
                },
                headers={"Idempotency-Key": "movie"},
            )
            assert movie.status_code == 200 and movie.json()["data"]["group_key"] == "movie:6"
            assert (await db.fetchone("SELECT season,episode FROM mw_episode_files WHERE match_id=?", (match_id,)))[:] == (-1, -1)
            tv = await client.patch(
                url + "/matches",
                json={
                    "expected_revision": 2,
                    "decision": "manual",
                    "media_type": "tv",
                    "tmdb_id": 34,
                    "selection": {"match_ids": [match_id]},
                    "episode_map": {match_id: [{"season": 0, "episode": 1}, {"season": 0, "episode": 2}]},
                },
                headers={"Idempotency-Key": "tv"},
            )
            assert tv.status_code == 200
            assert tv.json()["data"]["items"][0]["episodes"] == [{"season": 0, "episode": 1}, {"season": 0, "episode": 2}]
            confirmed = await client.post(url + "/confirm", json={"expected_revision": 3}, headers={"Idempotency-Key": "publish"})
            assert confirmed.json()["data"]["confirmed_revision"] == 3
            build = await jobs.create(JobCommand("plan.build", analysis_id, "old-plan", {}, 1, "library:default", context))
            await db.execute(
                """INSERT INTO mw_plans (plan_id,kind,job_id,analysis_id,snapshot_id,binding_id,config_revision,
                        input_json,digest,state,expires_at_ms,created_at_ms)
                   VALUES ('p','organize',?,?,'s','b',1,'{"analysis_revision":3}','fixture','ready',1000,100)""",
                (build.job_id, analysis_id),
            )
            target = {
                "binding_id": "b",
                "file_id": "99",
                "parent_id": "8",
                "name": "organized.mkv",
                "size": first["metadata"]["size"],
                "sha1": None,
                "relative_path": "TV/organized.mkv",
            }
            async with db.transaction() as tx:
                await store.record_organization_in(tx, analysis_id, match_id, "partial", {**target, "file_id": "98"})
            with pytest.raises(MediaWorkflowError):
                await store.confirmed_matches(analysis_id, 3, file_ids=["98"])
            async with db.transaction() as tx:
                await tx.execute(
                    "INSERT INTO mw_cloud_files (binding_id,file_id,parent_id,name,is_dir,size,verified_at_ms) VALUES ('b','99','8',?,0,?,100)",
                    (target["name"], target["size"]),
                )
                await store.record_organization_in(tx, analysis_id, match_id, "confirmed", target)
            assert {row["file_id"] for row in await store.inventory("b", "tv", 34)} == {"99"}
            assert (await client.get(url + "/files", params={"organization_state": "confirmed"})).json()["data"]["items"][0]["organization_target"] == target
            clear = await client.patch(
                url + "/matches",
                json={
                    "expected_revision": 3,
                    "decision": "review",
                    "selection": {"group_keys": ["tv:34"]},
                },
                headers={"Idempotency-Key": "clear"},
            )
            assert clear.status_code == 200, clear.text
            assert clear.json()["data"]["items"][0]["media_type"] is None
            plan = await db.fetchone("SELECT state,revision FROM mw_plans WHERE plan_id='p'")
            assert tuple(plan) == ("stale", 2)
            assert await store.inventory("b", "tv", 34) == []
            assert (await client.get(url)).json()["data"]["confirmed_revision"] is None
    finally:
        await db.close()


class _ReopenGateway:
    shows = {
        18: {"id": 18, "name": "Example", "first_air_date": "2018-01-01"},
        24: {"id": 24, "name": "Example", "first_air_date": "2024-01-01"},
        57: {"id": 57, "name": "Corrected Example", "first_air_date": "2024-01-01"},
        72: {"id": 72, "name": "Another", "first_air_date": "2024-01-01"},
    }

    async def search(self, media_type, *, query, year=None):
        assert media_type == "tv"
        return {"results": [item for item in self.shows.values() if item["name"] == query]}

    async def fetch_detail(self, media_type, tmdb_id, *, append_to_response):
        assert media_type == "tv"
        return self.shows[tmdb_id]


@asynccontextmanager
async def _reopen_session(path, drive):
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    token = bind_ctx(SimpleNamespace(tmdb_gateway=_ReopenGateway()))
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://analysis.test") as client,
        ):
            yield client, app.state.media_workflows
    finally:
        reset_ctx(token)


async def _read(client, route, **params):
    response = await client.get(route, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _write(client, method, route, key, body, *, status):
    response = await client.request(method, route, json=body, headers={"Idempotency-Key": key})
    assert response.status_code == status, response.text
    return response.json()["data"]


async def _run_job(client, runtime, route, key, body, *, state="succeeded"):
    receipt = await _write(client, "POST", route, key, body, status=202)
    assert await runtime.run_once(runtime.jobs.clock())
    job = await _read(client, f"/api/media/jobs/{receipt['job_id']}")
    assert job["state"] == state, job
    return job["result"]


def _add_reopen_versions(drive, binding):
    files = {
        "1": ("Example.2024.S02E03.1080p.mkv", 100),
        "2": ("Example.2024.S02E03.mkv", 150),
        "3": ("Example.2018.S02E03.720p.mkv", 75),
        "4": ("Another.2024.S02E03.2160p.mkv", 300),
        "5": ("Example.2024.S02E04.720p.mkv", 80),
    }
    for file_id, (name, size) in files.items():
        drive.add(CloudEntry(binding, file_id, "0", name, False, size, f"{int(file_id):040x}", None, None))
    drive.add(CloudEntry(binding, "9", "0", "Organized", True, 0, None, None, None))


async def _analyze_reopen_versions(client, runtime, binding):
    scan = await _run_job(client, runtime, "/api/media/scans", "scan", {"binding_id": binding, "root_id": "0"})
    analysis = await _run_job(
        client,
        runtime,
        "/api/media/analyses",
        "analyze",
        {"snapshot_id": scan["snapshot_id"], "mode": "tmdb"},
    )
    analysis_id = analysis["analysis_id"]
    url = f"/api/media/analyses/{analysis_id}"
    summary = (await _read(client, url))["summary"]
    assert (summary["unique_episodes"], summary["version_files"], summary["total_bytes"]) == (4, 5, 705)
    assert summary["quality_distributions"]["resolution"] == {"720p": 2, "1080p": 1, "2160p": 1, "unknown": 1}
    return analysis_id, url


async def _page_filtered_versions(client, url):
    homonyms = (await _read(client, url + "/groups", title="Example", media_type="tv"))["items"]
    assert {(row["title"], row["year"], row["tmdb_id"]) for row in homonyms} == {
        ("Example", 2018, 18),
        ("Example", 2024, 24),
    }
    filters = {"title": "Example", "year": 2024, "media_type": "tv", "decision": "auto"}
    groups = (await _read(client, url + "/groups", **filters))["items"]
    assert [(row["tmdb_id"], row["version_files"], row["total_bytes"]) for row in groups] == [(24, 3, 330)]
    first = await _read(client, url + "/files", limit=1, **filters)
    second = await _read(client, url + "/files", limit=1, cursor=first["next_cursor"], **filters)
    third = await _read(client, url + "/files", limit=1, cursor=second["next_cursor"], **filters)
    selected = {row["file_id"]: row["match_id"] for row in first["items"] + second["items"] + third["items"]}
    assert set(selected) == {"1", "2", "5"}
    assert first["revision"] == second["revision"] == third["revision"] == 1 and third["next_cursor"] is None
    return filters, first, selected


async def _organize_then_retry_failed_copy(client, runtime, drive, binding, analysis_id, url, filters, selected):
    organization = {
        "analysis_id": analysis_id,
        "analysis_revision": 1,
        "selection": {"filter": filters},
        "target_root_id": "9",
        "operation_mode": "copy",
    }
    initial = await _run_job(client, runtime, "/api/media/organization-plans", "preview", organization)
    initial_url = f"/api/media/plans/{initial['plan_id']}"
    initial_plan = await _read(client, initial_url)
    assert not initial_plan["conflicts"]
    actions = (await _read(client, initial_url + "/actions"))["items"]
    copies = {row["file_ref"]["match_id"]: row for row in actions if row["kind"] == "copy"}
    assert copies.keys() == {selected["1"], selected["5"]}
    (skipped,) = [row for row in actions if row["kind"] == "skip"]
    assert skipped["file_ref"]["file_id"] == "2" and skipped["after"]["reason_code"] == "QUALITY_BATCH_DUPLICATE"
    assert not {call[0] for call in drive.calls} & {"copy", "move", "rename", "mkdir"}

    stage_id = copies[selected["5"]]["after"]["parent_action_id"]
    stage = next(row for row in actions if row["action_id"] == stage_id)
    blocker = CloudEntry(binding, "8", "9", stage["after"]["name"], True, 0, None, None, None)
    drive.add(blocker)
    partial = await _run_job(
        client,
        runtime,
        initial_url + "/execute",
        "execute-partial",
        {"expected_revision": initial_plan["revision"], "digest": initial_plan["digest"]},
        state="partial_success",
    )
    assert partial["counts"]["confirmed_files"] == 1 and partial["counts"]["failed_actions"] > 0
    failure_filters = {**filters, "organization_state": "failed"}
    rejected = (await _read(client, url + "/files", **failure_filters))["items"]
    assert [row["match_id"] for row in rejected] == [selected["5"]]
    assert rejected[0]["organization_target"] is None

    del drive.entries[binding, blocker.file_id]
    retry = await _run_job(
        client,
        runtime,
        "/api/media/organization-plans",
        "retry-preview",
        {**organization, "selection": {"filter": failure_filters}},
    )
    retry_url = f"/api/media/plans/{retry['plan_id']}"
    retry_plan = await _read(client, retry_url)
    assert not retry_plan["conflicts"]
    actions = (await _read(client, retry_url + "/actions"))["items"]
    assert {row["file_ref"]["match_id"] for row in actions if row["kind"] == "copy"} == {selected["5"]}
    await _run_job(
        client,
        runtime,
        retry_url + "/execute",
        "execute-copy",
        {"expected_revision": retry_plan["revision"], "digest": retry_plan["digest"]},
    )
    organized = (await _read(client, url + "/files", organization_state="confirmed"))["items"]
    assert {row["file_id"] for row in organized} == {"1", "5"}
    assert all(row["organization_target"]["file_id"] != row["file_id"] for row in organized)
    assert [call[2] for call in drive.calls if call[0] == "copy"] == ["1", "5"]


async def _reclassify_filtered_versions(client, url, first, filters, selected):
    episode_map = {
        selected["1"]: [{"season": 1, "episode": 15}],
        selected["2"]: [{"season": 1, "episode": 16}],
        selected["5"]: [{"season": 1, "episode": 17}],
    }
    reclassified = await _write(
        client,
        "PATCH",
        url + "/matches",
        "reclassify",
        {
            "expected_revision": first["revision"],
            "selection": {"filter": filters},
            "decision": "manual",
            "media_type": "tv",
            "tmdb_id": 57,
            "episode_map": episode_map,
        },
        status=200,
    )
    assert {row["match_id"] for row in reclassified["items"]} == set(selected.values())
    return episode_map


async def _clear_reclassified_matches(client, runtime, binding, url, episode_map, selected):
    reclassified_groups = (await _read(client, url + "/groups", tmdb_id=57))["items"]
    assert [(row["title"], row["seasons"], row["files"]) for row in reclassified_groups] == [("Corrected Example", [1], 3)]
    current = await _read(client, url + "/files", tmdb_id=57)
    assert {row["match_id"]: row["episodes"] for row in current["items"]} == episode_map
    assert {row["file_id"]: row["evidence"]["original"]["episodes"] for row in current["items"]} == {
        file_id: [{"season": 2, "episode": 4 if file_id == "5" else 3}] for file_id in selected
    }
    assert [row["file_id"] for row in (await _read(client, url + "/files", tmdb_id=18))["items"]] == ["3"]
    match = next(row for row in current["items"] if row["file_id"] == "1")
    match_url = f"{url}/matches/{match['match_id']}"
    clear_one = await _write(
        client,
        "PATCH",
        match_url,
        "clear-one",
        {"expected_revision": match["revision"], "decision": "review"},
        status=200,
    )
    clear_rest = await _write(
        client,
        "PATCH",
        url + "/matches",
        "clear-rest",
        {"expected_revision": clear_one["analysis_revision"], "decision": "review", "selection": {"group_keys": ["tv:57"]}},
        status=200,
    )
    assert {row["match_id"] for row in clear_rest["items"]} == {selected["2"], selected["5"]}
    assert await runtime.analysis.inventory(binding, "tv", 57) == []
    pending = await _read(client, url + "/files", title="Example", year=2024, decision="review")
    assert {row["match_id"] for row in pending["items"]} == set(selected.values())
    assert all(row["tmdb_id"] is None and row["episodes"] == [] for row in pending["items"])
    return match_url, clear_one


async def _rebind_cleared_matches(client, url, match_url, clear_one, episode_map, selected):
    rebound = await _write(
        client,
        "PATCH",
        match_url,
        "bind-one",
        {
            "expected_revision": clear_one["revision"],
            "decision": "manual",
            "media_type": "tv",
            "tmdb_id": 57,
            "episodes": episode_map[selected["1"]],
        },
        status=200,
    )
    batch = await _write(
        client,
        "PATCH",
        url + "/matches",
        "bind-rest",
        {
            "expected_revision": rebound["analysis_revision"],
            "decision": "manual",
            "media_type": "tv",
            "tmdb_id": 57,
            "selection": {"filter": {"title": "Example", "year": 2024, "decision": "review"}},
            "episode_map": {selected[file_id]: episode_map[selected[file_id]] for file_id in ("2", "5")},
        },
        status=200,
    )
    assert {row["match_id"] for row in batch["items"]} == {selected["2"], selected["5"]}
    restored = await _read(client, url + "/files", tmdb_id=57)
    assert {row["match_id"]: row["episodes"] for row in restored["items"]} == episode_map


@pytest.mark.asyncio
async def test_analysis_reopens_filtered_versions_and_can_rebind_cleared_matches(tmp_path):
    path = tmp_path / "analysis-reopen.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()

    async with _reopen_session(path, drive) as (client, runtime):
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        _add_reopen_versions(drive, binding)
        analysis_id, url = await _analyze_reopen_versions(client, runtime, binding)
        filters, first, selected = await _page_filtered_versions(client, url)
        await _organize_then_retry_failed_copy(client, runtime, drive, binding, analysis_id, url, filters, selected)
        episode_map = await _reclassify_filtered_versions(client, url, first, filters, selected)

    async with _reopen_session(path, drive) as (client, runtime):
        match_url, clear_one = await _clear_reclassified_matches(client, runtime, binding, url, episode_map, selected)
        await _rebind_cleared_matches(client, url, match_url, clear_one, episode_map, selected)
