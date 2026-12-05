import httpx
import pytest
import pytest_asyncio

from domain.media_workflows.library import CloudEntry, EpisodeKey
from integrations.media_workflows.pansou import PansouSource
from integrations.media_workflows.secret_vault import MediaSecretVault
from integrations.media_workflows.share_sources import ShareSources
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.subscriptions.inventory import InventoryStore
from tests.media_workflows_fake_drive import FakeDrive
from tests.media_workflows_support import build_test_app

_FILES = ("Show.S01E04.1080p.HDR10.HEVC.WEB-DL.DDP5.1.mkv", "Show.S01E05.mkv")
_QUALITY = {"min_resolution": "2160p", "preferred_hdr": ["hdr10"], "preferred_video_codecs": ["hevc"]}


async def _request(client, method, path, *, status=200, body=None, key=None):
    headers = {"Idempotency-Key": key} if key else None
    response = await client.request(method, "/api/media/" + path, json=body, headers=headers)
    assert response.status_code == status, response.text
    return response.json()["data"]


async def _config(client, key, patch):
    current = await _request(client, "GET", "config")
    return await _request(client, "PATCH", "config", body={"expected_revision": current["revision"], "patch": patch}, key=key)


async def _run(client, runtime, job_id, *, state="succeeded"):
    assert await runtime.run_once(runtime.jobs.clock())
    job = await _request(client, "GET", f"jobs/{job_id}")
    assert job["state"] == state, job
    return job


@pytest_asyncio.fixture
async def analysis_api(tmp_path):
    path = tmp_path / "analysis-quality.db"
    await apply_migrations(path)
    MediaSecretVault.initialize(path)
    drive = FakeDrive()
    app = build_test_app(path, enabled=True, drive_factory=lambda _: drive)
    async with app.router.lifespan_context(app), httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://analysis.test") as client:
        runtime = app.state.media_workflows
        binding = (await runtime.library.confirm_binding(None, "principal", "test:account")).binding_id
        for number, name in enumerate(_FILES, 1):
            drive.add(CloudEntry(binding, str(number), "0", name, False, number * 100, None, None, None))
        target = {"binding_id": binding, "root_id": "0"}
        scan = await _request(client, "POST", "scans", status=202, key="scan", body=target)
        snapshot = (await _run(client, runtime, scan["job_id"]))["result"]["snapshot_id"]
        yield client, runtime, target, {"snapshot_id": snapshot, "mode": "raw"}


async def _quality_decisions(client, analysis_id):
    page = await _request(client, "GET", f"analyses/{analysis_id}/files")
    return {item["relative_path"]: item["evidence"]["quality_decision"] for item in page["items"]}


@pytest.mark.asyncio
async def test_hyphenated_resolution_reaches_episode_inventory_and_search_evidence(analysis_api, monkeypatch):
    from domain.media_workflows.search import SearchQuery
    from services.media_workflows.search.normalizer import build_media_evidence

    client, runtime, target, _ = analysis_api
    name = "Show(2024)-S01E156-4K.WEB-DL.HEVC.mkv"

    async def search(media_type, title, year):
        return [{"id": 42, "name": "Show", "first_air_date": "2024-01-01"}] if (media_type, title, year) == ("tv", "Show", 2024) else []

    async def details(media_type, tmdb_id):
        assert (media_type, tmdb_id) == ("tv", 42)
        return {"id": 42, "name": "Show", "first_air_date": "2024-01-01"}

    monkeypatch.setattr(runtime.catalog, "search", search)
    monkeypatch.setattr(runtime.catalog, "details", details)
    runtime.drive.add(CloudEntry(target["binding_id"], "release", "0", name, False, 100, "a" * 40, None, None))
    scan = await _request(client, "POST", "scans", status=202, key="resolution-scan", body=target)
    snapshot = (await _run(client, runtime, scan["job_id"]))["result"]["snapshot_id"]
    receipt = await _request(client, "POST", "analyses", status=202, key="resolution-analysis", body={"snapshot_id": snapshot, "mode": "tmdb"})
    analysis_id = (await _run(client, runtime, receipt["job_id"]))["result"]["analysis_id"]
    page = await _request(client, "GET", f"analyses/{analysis_id}/files")
    matched = next(row for row in page["items"] if row["file_id"] == "release")
    assert (matched["decision"], matched["media_type"], matched["tmdb_id"]) == ("auto", "tv", 42)
    assert matched["episodes"] == [{"season": 1, "episode": 156}]
    analysis = await _request(client, "GET", f"analyses/{analysis_id}")
    await _request(client, "POST", f"analyses/{analysis_id}/confirm", key="confirm-resolution", body={"expected_revision": analysis["revision"]})
    episode = EpisodeKey("tv", 42, 1, 156)
    subscription = {"target": target, "media_type": "tv", "tmdb_id": 42, "selection": {}, "policy": {"quality": {"min_resolution": "2160p"}}}
    inventory = await InventoryStore(runtime.db).inspect(subscription, drive=runtime.drive)
    assert inventory.satisfying[episode]["file_id"] == "release"
    query = SearchQuery("tv", 42, "Show", None, 2024, (1,), (episode,), (), (), (), ("magnet",), False)
    evidence = build_media_evidence(name, query, None, None)
    assert evidence.episodes == (episode,)
    assert evidence.quality["resolution"] == "2160p"


@pytest.mark.asyncio
async def test_movie_encoding_suffixes_reach_confirmed_quality_inventory(analysis_api, monkeypatch):
    client, runtime, target, _ = analysis_api

    async def search(media_type, title, year):
        return [{"id": 71, "title": "Film", "release_date": "2026-01-01"}] if (media_type, title, year) == ("movie", "Film", 2026) else []

    async def details(media_type, tmdb_id):
        assert (media_type, tmdb_id) == ("movie", 71)
        return {"id": 71, "title": "Film", "release_date": "2026-01-01"}

    monkeypatch.setattr(runtime.catalog, "search", search)
    monkeypatch.setattr(runtime.catalog, "details", details)
    files = {"low": "Film.2026.1080p.H264.2.0.mkv", "high": "Film.2026.2160p.DV.WEB-DL.H265(1).mkv"}
    for file_id, name in files.items():
        runtime.drive.add(CloudEntry(target["binding_id"], file_id, "0", name, False, 100, "a" * 40, None, None))
    scan = await _request(client, "POST", "scans", status=202, key="scan-films", body=target)
    snapshot = (await _run(client, runtime, scan["job_id"]))["result"]["snapshot_id"]
    receipt = await _request(client, "POST", "analyses", status=202, key="films", body={"snapshot_id": snapshot, "mode": "tmdb"})
    analysis_id = (await _run(client, runtime, receipt["job_id"]))["result"]["analysis_id"]
    page = await _request(client, "GET", f"analyses/{analysis_id}/files")
    observed = [row for row in page["items"] if row["file_id"] in files]
    assert [(row["decision"], row["media_type"], row["tmdb_id"]) for row in observed] == [("auto", "movie", 71)] * 2
    analysis = await _request(client, "GET", f"analyses/{analysis_id}")
    await _request(client, "POST", f"analyses/{analysis_id}/confirm", key="confirm-films", body={"expected_revision": analysis["revision"]})
    subscription = {"target": target, "media_type": "movie", "tmdb_id": 71, "selection": {}, "policy": {"quality": {"min_resolution": "2160p"}}}
    view = await InventoryStore(runtime.db).inspect(subscription, drive=runtime.drive)
    episode = EpisodeKey("movie", 71, -1, -1)
    assert view.satisfying[episode]["file_id"] == "high"
    assert [row["file_id"] for row in view.other_versions[episode]] == ["low"]
    assert not view.unknown
    assert (await runtime.db.fetchone("SELECT COUNT(*) FROM mw_operation_receipts"))[0] == 0


@pytest.mark.asyncio
async def test_analysis_and_subscription_preview_apply_the_same_quality_defaults(analysis_api, monkeypatch):
    client, runtime, target, request = analysis_api

    async def search(url, params, timeout):
        assert params["kw"] == "Show"
        rows = [{"note": name, "url": "magnet:?xt=urn:btih:" + digest * 40} for name, digest in zip(_FILES, "ab", strict=True)]
        return httpx.Response(200, json={"code": 0, "data": {"total": len(rows), "merged_by_type": {"magnet": rows}}})

    monkeypatch.setattr(PansouSource, "_get", staticmethod(search))
    config = await _config(
        client,
        "quality",
        {
            "search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://fixture.invalid"}},
            "subscription_defaults": {"quality": _QUALITY},
        },
    )
    analysis = await _request(client, "POST", "analyses", status=202, key="analyze", body=request)
    analysis_id = (await _run(client, runtime, analysis["job_id"]))["result"]["analysis_id"]
    decisions = await _quality_decisions(client, analysis_id)
    assert decisions[_FILES[0]] == {
        "allowed": False,
        "reason_codes": ["QUALITY_RESOLUTION_BELOW_MINIMUM"],
        "rank_components": {"resolution": 1080, "hdr": 1, "video_codec": 1, "release_source": 16, "audio_codec": 5},
        "policy_revision": config["revision"],
    }
    assert decisions[_FILES[1]] == {
        "allowed": False,
        "reason_codes": ["QUALITY_RESOLUTION_UNKNOWN"],
        "rank_components": {"resolution": None, "hdr": None, "video_codec": None, "release_source": None, "audio_codec": None},
        "policy_revision": config["revision"],
    }

    defaults = await _request(client, "GET", "subscription-defaults")
    body = {"media_type": "tv", "tmdb_id": 42, "title": "Show", "target": target, "lifecycle": "paused"}
    created = (await _request(client, "POST", "subscriptions", status=201, key="create", body=body))["subscription"]
    assert created["policy"]["quality"] == defaults["policy"]["quality"] == {**_QUALITY, "excluded_keywords": [], "legacy_scoring": None}
    preview = await _request(
        client, "POST", f"subscriptions/{created['subscription_id']}/search", status=202, key="preview", body={"expected_revision": created["revision"]}
    )
    await _run(client, runtime, preview["job_id"], state="partial_success")
    page = await _request(client, "GET", f"search-results/{preview['job_id']}/candidates")
    candidate_decisions = {item["media"]["episodes"][0]["episode"]: item["quality_decision"] for item in page["items"]}
    assert len(page["items"]) == len(_FILES)
    assert candidate_decisions == {episode: {**decisions[name], "policy_revision": created["revision"]} for episode, name in enumerate(_FILES, 4)}

    variant = {**body, "variant": "override", "policy": {"quality": {"min_resolution": "720p"}}}
    overridden = (await _request(client, "POST", "subscriptions", status=201, key="override", body=variant))["subscription"]
    assert overridden["policy"]["quality"] == {**created["policy"]["quality"], "min_resolution": "720p"}


@pytest.mark.asyncio
async def test_analysis_retries_with_its_original_quality_snapshot_after_config_updates(analysis_api):
    client, runtime, _, body = analysis_api
    original = await _config(client, "strict", {"subscription_defaults": {"quality": _QUALITY}})
    analysis = await _request(client, "POST", "analyses", status=202, key="original-analysis", body=body)
    job_id = analysis["job_id"]

    await runtime.db.execute(
        """CREATE TRIGGER fixture_quality_interruption BEFORE INSERT ON mw_media_matches
           BEGIN SELECT RAISE(ABORT, 'fixture interrupts analysis persistence'); END"""
    )
    failed = await _run(client, runtime, job_id, state="failed")
    assert failed["error"]["code"] == "JOB_HANDLER_FAILED"
    await runtime.db.execute("DROP TRIGGER fixture_quality_interruption")

    updated = await _config(client, "lenient", {"subscription_defaults": {"quality": {"min_resolution": "720p"}}})
    retry = await _request(client, "POST", f"jobs/{job_id}/retry", status=202, key="retry-analysis", body={"expected_revision": failed["revision"]})
    assert retry["job_id"] == job_id
    await _run(client, runtime, job_id)
    previous = (await _quality_decisions(client, job_id))[_FILES[0]]
    assert (previous["allowed"], previous["reason_codes"], previous["policy_revision"]) == (
        False,
        ["QUALITY_RESOLUTION_BELOW_MINIMUM"],
        original["revision"],
    )

    new_analysis = await _request(client, "POST", "analyses", status=202, key="new-analysis", body=body)
    await _run(client, runtime, new_analysis["job_id"])
    current = (await _quality_decisions(client, new_analysis["job_id"]))[_FILES[0]]
    assert (current["allowed"], current["reason_codes"], current["policy_revision"]) == (True, [], updated["revision"])
    assert (await _quality_decisions(client, job_id))[_FILES[0]] == previous


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "label"),
    [
        ("exclude_resolution", "1080p"),
        ("exclude_resolutions", "1080p"),
        ("exclude_hdr", "HDR10"),
        ("exclude_hdr_types", "HDR10"),
        ("exclude_video_codec", "x265"),
        ("exclude_codecs", "H.265"),
    ],
)
async def test_imported_flat_quality_exclusions_reach_analysis_share_selection_and_inventory(analysis_api, monkeypatch, field, label):
    client, runtime, target, request = analysis_api

    async def search(url, params, timeout):
        row = {"note": "Show.S01E04", "url": "https://115.com/s/fixture123"}
        return httpx.Response(200, json={"code": 0, "data": {"total": 1, "merged_by_type": {"115": [row]}}})

    async def page(self, credential, parent, cursor):
        assert (parent, cursor) == ("0", None)
        return ([{"id": "41", "name": _FILES[0], "is_dir": False, "size": 100}], None, True)

    monkeypatch.setattr(PansouSource, "_get", staticmethod(search))
    monkeypatch.setattr(ShareSources, "page", page)
    await _config(
        client,
        "pansou",
        {"search": {"sources": [{"id": "pansou", "enabled": True}], "pansou": {"base_url": "https://fixture.invalid"}}},
    )
    source = {
        "id": "show",
        "media_type": "tv",
        "tmdb_id": 42,
        "title": "Show",
        "cloud_account_id": "old",
        "root_id": "0",
        field: [label],
    }
    preview = await _request(
        client,
        "POST",
        "imports/mediahelp/preview",
        status=202,
        key="import-preview",
        body={"source_instance_id": "legacy", "binding_mapping": {"old": target["binding_id"]}, "subscriptions": [source]},
    )
    import_id = (await _run(client, runtime, preview["job_id"]))["result"]["import_id"]
    route = f"imports/{import_id}"
    report = await _request(client, "GET", route)
    assert report["conflicts"] == []
    assert report["definitions"][0]["field_report"][field] == {
        "status": "converted",
        "target": "policy.quality.excluded_keywords",
        "value": [label],
    }
    commit = await _request(
        client,
        "POST",
        route + "/commit",
        status=202,
        key="import",
        body={"digest": report["digest"], "expected_revision": report["revision"]},
    )
    (mapping,) = (await _run(client, runtime, commit["job_id"]))["result"]["mappings"]
    subscription_route = f"subscriptions/{mapping['local_id']}"
    item = await _request(client, "GET", subscription_route)
    policy = item["policy"]["quality"]
    await _config(client, "analysis-policy", {"subscription_defaults": {"quality": policy}})
    analysis = await _request(client, "POST", "analyses", status=202, key="analyze", body=request)
    analysis_id = (await _run(client, runtime, analysis["job_id"]))["result"]["analysis_id"]
    decisions = await _quality_decisions(client, analysis_id)
    assert not decisions[_FILES[0]]["allowed"]
    assert decisions[_FILES[0]]["reason_codes"] == ["QUALITY_EXCLUDED_KEYWORD"]
    assert decisions[_FILES[1]]["allowed"]

    search_job = await _request(client, "POST", subscription_route + "/search", status=202, key="search", body={"expected_revision": item["revision"]})
    await _run(client, runtime, search_job["job_id"])
    (candidate,) = (await _request(client, "GET", f"search-results/{search_job['job_id']}/candidates"))["items"]
    assert (candidate["media"]["title"], candidate["decision"], candidate["reason_code"]) == ("Show", "rejected", "QUALITY_EXCLUDED_KEYWORD")

    await runtime.db.execute(
        """INSERT INTO mw_episode_files(binding_id,file_id,media_type,tmdb_id,season,episode,verified_at_ms)
           SELECT binding_id,file_id,'tv',42,1,4,verified_at_ms FROM mw_cloud_files WHERE binding_id=? AND file_id='1'""",
        (target["binding_id"],),
    )
    episode = EpisodeKey("tv", 42, 1, 4)
    inventory = await InventoryStore(runtime.db).inspect(item)
    assert episode not in inventory.satisfying
    assert [file["name"] for file in inventory.other_versions[episode]] == [_FILES[0]]
