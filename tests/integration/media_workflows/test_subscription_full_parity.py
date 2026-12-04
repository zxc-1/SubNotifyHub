"""Subscription controls keep their meaning across configuration and lifecycle changes."""

import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from application.usecases.media_workflows.subscription_lifecycle import SubscriptionLifecycle
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.stores.config import ConfigStore
from tests.integration.media_workflows.test_subscription_api import make_commands, operator, tv
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture


async def job_input(commands, job_id):
    return json.loads((await commands.db.fetchone("SELECT input_json FROM mw_jobs WHERE job_id=?", (job_id,)))[0])


async def change_defaults(commands, patch):
    store = ConfigStore(commands.db)
    current = await store.get()
    async with commands.db.transaction() as tx:
        return await store.update_in(tx, current["revision"], {"subscription_defaults": patch}, "admin:test")


@pytest.mark.asyncio
async def test_inherited_policy_resolves_each_run_and_explicit_overrides_survive(strm_db):
    commands = await make_commands(strm_db)
    actor = operator()
    await change_defaults(
        commands,
        {
            "quality": {"min_resolution": "1080p"},
            "file_filter": {"extensions": ["mkv"], "min_bytes": 10},
            "search_sources": ["crawler"],
            "validation_budget": {"max_attempted": 2},
        },
    )
    created = (await commands.create(actor, {**tv(), "policy": {"file_filter": {"min_bytes": 5}}}, "create"))["subscription"]
    first = await commands.run(actor, created["subscription_id"], 1, "first")
    await change_defaults(
        commands,
        {
            "quality": {"min_resolution": "2160p"},
            "file_filter": {"extensions": ["mp4"], "min_bytes": 20},
            "search_sources": [],
            "validation_budget": {"max_attempted": 7},
        },
    )
    saved = await commands.get(actor, created["subscription_id"])
    assert saved["policy"]["quality"]["min_resolution"] == "2160p"
    assert saved["policy"]["file_filter"] == {"extensions": [".mp4"], "min_bytes": 5, "max_bytes": None}
    assert saved["policy"]["validation_budget"]["max_attempted"] == 7
    assert saved["effective_sources"] == []
    frozen = (await job_input(commands, first.job_id))["subscription"]["policy"]
    assert frozen["quality"]["min_resolution"] == "1080p"
    assert frozen["file_filter"]["extensions"] == [".mkv"]
    assert frozen["validation_budget"]["max_attempted"] == 2
    await commands.jobs.cancel(
        first.job_id, (await commands.jobs.get(first.job_id))["revision"], owner_key="library:default", context=await commands._context(actor, None)
    )
    await change_defaults(commands, {"search_sources": ["crawler"]})
    second = await commands.run(actor, created["subscription_id"], 1, "second")
    assert (await job_input(commands, second.job_id))["subscription"]["policy"] == saved["policy"] | {"search_sources": ["crawler"], "organize": False}


@pytest.mark.asyncio
async def test_quality_and_file_filter_can_return_to_global_inheritance_over_http(strm_db):
    from admin.routes_base import get_admin_user
    from admin.routes_media_subscriptions import router

    commands = await make_commands(strm_db)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(backend_instance_id="native:test", require_ready=lambda: None, subscription_commands=commands)
    await change_defaults(commands, {"quality": {"min_resolution": "1080p"}, "file_filter": {"extensions": ["mkv"]}})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/media/subscriptions",
            json={**tv(), "policy": {"quality": {"min_resolution": "2160p"}, "file_filter": {"extensions": ["mp4"]}}},
            headers={"Idempotency-Key": "create"},
        )
        assert response.status_code == 201, response.text
        row = response.json()["data"]["subscription"]
        path = "/api/media/subscriptions/" + row["subscription_id"]
        response = await client.patch(
            path, json={"expected_revision": 1, "policy": {"quality": None, "file_filter": None}}, headers={"Idempotency-Key": "inherit"}
        )
        assert response.status_code == 200, response.text
        assert response.json()["data"]["policy"]["quality"]["min_resolution"] == "1080p"
        await change_defaults(commands, {"quality": {"min_resolution": "720p"}, "file_filter": {"extensions": ["avi"]}})
        response = await client.get(path)
        assert response.json()["data"]["policy"]["quality"]["min_resolution"] == "720p"
        assert response.json()["data"]["policy"]["file_filter"]["extensions"] == [".avi"]


@pytest.mark.asyncio
async def test_manual_sources_precede_discovery_even_without_manual_in_config(strm_db):
    commands = await make_commands(strm_db)
    actor = operator()
    await change_defaults(commands, {"search_sources": ["crawler"]})
    row = (await commands.create(actor, tv(), "create"))["subscription"]
    added = await commands.add_source(actor, row["subscription_id"], 1, "https://115.com/s/synthetic", None, "add")
    assert added["run_exclusion"] is None
    item = await commands.get(actor, row["subscription_id"])
    assert item["effective_sources"] == ["manual", "crawler"]
    receipt = await commands.run(actor, row["subscription_id"], added["revision"], "run")
    assert (await job_input(commands, receipt.job_id))["effective_sources"] == ["manual", "crawler"]


@pytest.mark.asyncio
async def test_archived_subscription_can_be_recreated_and_keeps_old_receipts(strm_db):
    commands = await make_commands(strm_db)
    actor = operator()
    original = await commands.create(actor, tv(), "create")
    row = original["subscription"]
    archived = await commands.archive(actor, row["subscription_id"], 1, "archive")
    recreated = (await commands.create(actor, {**tv(), "display_name": "Returned"}, "recreate"))["subscription"]
    assert recreated["subscription_id"] == row["subscription_id"]
    assert recreated["revision"] > archived["revision"]
    assert recreated["lifecycle"] == "active" and recreated["display_name"] == "Returned"
    assert await commands.create(actor, tv(), "create") == original


@pytest.mark.asyncio
async def test_new_never_saved_subscription_expires_but_unknown_import_watermark_survives(strm_db):
    commands = await make_commands(strm_db)
    actor = operator()
    now = [100_000]
    commands.jobs.clock = lambda: now[0]
    await change_defaults(commands, {"cleanup": {"inactive_days": 2}})
    local = (await commands.create(actor, {**tv(), "lifecycle": "paused"}, "local"))["subscription"]
    imported = (await commands.create(actor, {**tv(), "tmdb_id": 100, "lifecycle": "paused"}, "import"))["subscription"]
    await commands.db.execute("UPDATE mw_subscriptions SET created_origin='import' WHERE subscription_id=?", (imported["subscription_id"],))
    now[0] += 3 * 86_400_000
    service = SubscriptionLifecycle(commands, None, None, None)
    assert await service.expire_inactive(now[0]) == 1
    assert (await commands.get(actor, local["subscription_id"]))["lifecycle"] == "archived"
    assert (await commands.get(actor, imported["subscription_id"]))["lifecycle"] == "paused"


@pytest.mark.asyncio
@pytest.mark.parametrize("media_type,scope", [("movie", None), ("tv", {"seasons": [1, 2], "episodes": {"1": "all", "2": [1, 3]}})])
async def test_refetch_accepts_movie_and_multiple_season_episode_scopes(strm_db, media_type, scope):
    from admin.routes_base import get_admin_user
    from admin.routes_media_subscription_lifecycle import router

    commands = await make_commands(strm_db)
    row = (await commands.create(operator(), {**tv(), "media_type": media_type, "selection": {"mode": "all"}, "lifecycle": "paused"}, "create"))["subscription"]
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    app.state.media_workflows = SimpleNamespace(
        backend_instance_id="native:test", require_ready=lambda: None, subscription_lifecycle=SubscriptionLifecycle(commands, None, None, None)
    )
    body = {"expected_revision": 1, **({"seasons_episodes": scope} if scope else {})}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        result = await client.post(f"/api/media/subscriptions/{row['subscription_id']}/refetch", json=body, headers={"Idempotency-Key": "refetch"})
        assert result.status_code == 202, result.text
        replay = await client.post(f"/api/media/subscriptions/{row['subscription_id']}/refetch", json=body, headers={"Idempotency-Key": "refetch"})
        assert replay.json()["data"] == result.json()["data"]
    frozen = await job_input(commands, result.json()["data"]["job_id"])
    assert frozen["refetch"]["replace_existing"] is True
    if media_type == "tv":
        assert frozen["subscription"]["selection"]["seasons"] == [1, 2]
        assert frozen["subscription"]["selection"]["episode_ranges"]["2"] == {"min_episode": 1, "max_episode": 3, "exclude_episodes": [2]}
    assert (await commands.get(operator(), row["subscription_id"]))["selection"] == row["selection"]


@pytest.mark.asyncio
@pytest.mark.parametrize("same_name,lost_reply", [(False, False), (True, False), (True, True)])
async def test_refetch_replaces_same_quality_after_verified_delivery_and_preserves_other_episodes(strm_db, monkeypatch, same_name, lost_reply):
    from domain.media_workflows.library import CloudEntry
    from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    sources = {"old1": ("Show.S01E01.2160p.mkv", (1,)), "old2": ("Show.S01E02.2160p.mkv", (2,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1, -1))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    sources.pop("old1")
    sources["new1"] = ("Show.S01E01.2160p.mkv" if same_name else "Show.S01E01.2160p.New.mkv", (1,))
    drive.sources["new1"] = CloudEntry("binding", "received-new1", "source", sources["new1"][0], False, 5, "a" * 40, None, None)
    renames = []
    hidden = [False]
    original_rename, original_stat = drive.rename, drive.stat

    async def rename(binding, file_id, name, key):
        renames.append(name)
        result = await original_rename(binding, file_id, name, key)
        if lost_reply:
            hidden[0] = True
            raise OSError("reply lost")
        return result

    async def stat(binding, file_id):
        if file_id == "received-new1" and hidden[0]:
            hidden[0] = False
            raise OSError("temporarily unavailable")
        return await original_stat(binding, file_id)

    monkeypatch.setattr(drive, "rename", rename)
    monkeypatch.setattr(drive, "stat", stat)
    _, accepted = await service.refetch(await commands._context(actor, None), "refetch", item["subscription_id"], item["revision"], season=1, episode=1)
    assert ("binding", "received-old1") in drive.entries
    result = await _finish_subscription(runner, commands.jobs, accepted["job_id"], now)
    assert result["state"] == "succeeded", result
    cleanup = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE parent_job_id=? AND kind='subscription.cleanup'", (accepted["job_id"],))
    assert cleanup is not None
    assert ("binding", "received-new1") in drive.entries
    deleted = []

    async def delete(binding, file_id, key):
        deleted.append(file_id)
        del drive.entries[binding, file_id]

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    assert (await _finish_subscription(runner, commands.jobs, cleanup[0], now))["state"] == "succeeded"
    assert deleted == ["received-old1"]
    assert drive.entries["binding", "received-new1"].name == sources["new1"][0]
    assert len(renames) == (2 if same_name else 0)
    assert ("binding", "received-old2") in drive.entries
    items = (await commands.items(actor, item["subscription_id"]))["items"]
    assert {row["episode"]: row["file_id"] for row in items} == {1: "received-new1", 2: "received-old2"}


@pytest.mark.asyncio
async def test_search_preview_uses_current_inherited_policy_and_manual_priority(strm_db):
    from application.usecases.media_workflows.search import SearchUsecase
    from integrations.media_workflows.search_sources import BuiltinSearchSources

    commands = await make_commands(strm_db)
    actor = operator()
    await change_defaults(commands, {"search_sources": ["crawler"], "quality": {"min_resolution": "1080p"}})
    item = (await commands.create(actor, tv(), "create"))["subscription"]
    added = await commands.add_source(actor, item["subscription_id"], 1, "https://115.com/s/synthetic", None, "source")
    await change_defaults(commands, {"quality": {"min_resolution": "2160p"}})
    search = SearchUsecase(ConfigStore(commands.db), commands.jobs, commands.requests, commands.secrets, builtin_sources=BuiltinSearchSources(commands.secrets))
    _, receipt = await search.preview(await commands._context(actor, None), "preview", item["subscription_id"], added["revision"])
    frozen = await job_input(commands, receipt["job_id"])
    assert frozen["policy"]["quality"]["min_resolution"] == "2160p"
    assert frozen["policy"]["search_sources"] == ["manual", "crawler"]


@pytest.mark.asyncio
async def test_failed_refetch_preserves_old_files_and_progress(strm_db, monkeypatch):
    from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    sources = {"old1": ("Show.S01E01.2160p.mkv", (1,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    item = await _activate_manual_subscription(commands, operator(), {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(operator(), item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    before = (await commands.items(operator(), item["subscription_id"]))["items"]
    sources.clear()
    _, accepted = await service.refetch(await commands._context(operator(), None), "refetch", item["subscription_id"], item["revision"], season=1)
    await _finish_subscription(runner, commands.jobs, accepted["job_id"], now)
    assert ("binding", "received-old1") in drive.entries
    assert (await commands.items(operator(), item["subscription_id"]))["items"] == before
    assert not await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE parent_job_id=? AND kind='subscription.cleanup'", (accepted["job_id"],))


@pytest.mark.asyncio
async def test_archived_subscription_waits_for_cleanup_before_recreation(strm_db, monkeypatch):
    from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"old": ("Show.S01E01.2160p.mkv", (1,))}, (-1,))
    install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    await change_defaults(commands, {"cleanup": {"archive_cloud": True}})
    await commands.archive(actor, item["subscription_id"], item["revision"], "archive")
    with pytest.raises(MediaWorkflowError) as rejected:
        await commands.create(actor, {**tv(), "lifecycle": "paused"}, "recreate")
    assert rejected.value.code == "JOB_ALREADY_ACTIVE"
    cleanup = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND subject_ref=?", (item["subscription_id"],))

    async def delete(binding, file_id, key):
        del drive.entries[binding, file_id]

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    assert (await _finish_subscription(runner, commands.jobs, cleanup[0], now))["state"] == "succeeded"
    restored = (await commands.create(actor, {**tv(), "lifecycle": "paused"}, "recreate"))["subscription"]
    assert restored["subscription_id"] == item["subscription_id"] and restored["lifecycle"] == "paused"


@pytest.mark.asyncio
async def test_inheritance_survives_database_reopen_and_legacy_explicit_records(strm_db):
    from services.media_workflows.db import Db
    from services.media_workflows.stores.subscriptions import SubscriptionStore

    commands = await make_commands(strm_db)
    actor = operator()
    await change_defaults(commands, {"quality": {"min_resolution": "1080p"}})
    inherited = (await commands.create(actor, tv(), "inherited"))["subscription"]
    explicit = (await commands.create(actor, {**tv(), "variant": "explicit", "policy": {"quality": {"min_resolution": "720p"}}}, "explicit"))["subscription"]
    await commands.db.execute(
        "UPDATE mw_subscriptions SET policy_json=json_remove(policy_json,'$.inherit_defaults') WHERE subscription_id=?", (explicit["subscription_id"],)
    )
    await change_defaults(commands, {"quality": {"min_resolution": "2160p"}})
    reopened = await Db.open(strm_db[2])
    try:
        commands.db = reopened
        commands.store = SubscriptionStore(reopened)
        assert (await commands.get(actor, inherited["subscription_id"]))["policy"]["quality"]["min_resolution"] == "2160p"
        assert (await commands.get(actor, explicit["subscription_id"]))["policy"]["quality"]["min_resolution"] == "720p"
    finally:
        await reopened.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("same_name", [False, True])
@pytest.mark.parametrize("mode", ["raw", "organized"])
async def test_refetch_removes_old_strm_only_after_new_strm_is_committed(strm_db, tmp_path, monkeypatch, same_name, mode):
    from dataclasses import replace
    from pathlib import Path

    from tests.integration.media_workflows.test_subscription_account_upgrade_defaults import _enable_strm
    from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    sources = {"old": ("Show.S01E01.2160p.mkv", (1,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,))
    cleanup_service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    item = await _enable_strm(commands, drive, runner, cleanup_service, tmp_path, item)
    if mode == "organized":
        from services.media_workflows.stores.strm import StrmProfile, StrmStore

        profiles = StrmStore(commands.db)
        profile = await profiles.get(item["strm_profile_id"])
        spec = StrmProfile.model_validate({key: value for key, value in profile.items() if key in StrmProfile.model_fields} | {"mode": mode})
        async with commands.db.transaction() as tx:
            await profiles.update(item["strm_profile_id"], spec, profile["revision"], tx=tx)
    first = await commands.run(actor, item["subscription_id"], item["revision"], "first")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    old_path = Path((await commands.db.fetchone("SELECT absolute_path FROM mw_artifacts WHERE file_id='received-old'"))[0])
    sources.pop("old")
    sources["new"] = ("Show.S01E01.2160p.mkv" if same_name else "Show.S01E01.2160p.New.mkv", (1,))
    drive.sources["new"] = replace(drive.sources["old"], file_id="received-new", name=sources["new"][0], sha1="a" * 40)
    _, receipt = await cleanup_service.refetch(await commands._context(actor, None), "refetch", item["subscription_id"], item["revision"], season=1)
    assert old_path.is_file()
    assert (await _finish_subscription(runner, commands.jobs, receipt["job_id"], now))["state"] == "succeeded"
    new_path = Path((await commands.db.fetchone("SELECT absolute_path FROM mw_artifacts WHERE file_id='received-new'"))[0])
    assert new_path.is_file() and old_path.is_file()
    cleanup = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (receipt["job_id"],))
    assert cleanup

    async def delete(binding, file_id, key):
        del drive.entries[binding, file_id]

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    assert (await _finish_subscription(runner, commands.jobs, cleanup[0], now))["state"] == "succeeded"
    restored_old_path = same_name or mode == "organized"
    assert (old_path if restored_old_path else new_path).is_file()
    assert (not new_path.exists()) if restored_old_path else (not old_path.exists())
    from services.media_workflows.subscriptions.inventory import InventoryStore

    current = await commands.get(actor, item["subscription_id"])
    inventory = await InventoryStore(commands.db).inspect(current, drive=drive)
    assert {file["file_id"] for file in inventory.satisfying.values()} == {"received-new"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scope",
    [
        {"seasons": [1, 2], "episodes": {"1": "all"}},
        {"seasons": [1, 1], "episodes": {"1": "all"}},
        {"seasons": [0], "episodes": {"0": "all"}},
        {"seasons": [1], "episodes": {"1": [4]}},
    ],
)
async def test_refetch_rejects_incomplete_duplicate_or_outside_episode_scope(strm_db, scope):
    commands = await make_commands(strm_db)
    actor = operator()
    item = (await commands.create(actor, {**tv(), "selection": {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 3}}}}, "create"))[
        "subscription"
    ]
    service = SubscriptionLifecycle(commands, None, None, None)
    with pytest.raises(MediaWorkflowError) as rejected:
        await service.refetch(await commands._context(actor, None), "refetch", item["subscription_id"], item["revision"], seasons_episodes=scope)
    assert rejected.value.code == "VALIDATION_ERROR"
    assert not await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.run'")


@pytest.mark.asyncio
@pytest.mark.parametrize("media_type", ["movie", "tv"])
async def test_refetch_executes_movie_and_multiple_season_replacements(strm_db, monkeypatch, media_type):
    from dataclasses import replace

    from domain.media_workflows.library import EpisodeKey
    from services.media_workflows.library.parser import parse_media_name
    from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
    from tests.integration.media_workflows.test_subscription_pipeline import _finish_subscription, _wire_manual_subscription

    names = (
        ["Film.2024.2160p.mkv"]
        if media_type == "movie"
        else ["Show.S01E01.2160p.mkv", "Show.S02E01.2160p.mkv", "Show.S02E02.2160p.mkv", "Show.S02E03.2160p.mkv"]
    )
    sources = {str(index): (name, (1,)) for index, name in enumerate(names)}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    pipeline = runner._registry.handler("subscription.run").__self__
    original_expand = pipeline.search.expand_share

    async def details(kind, tmdb_id):
        return {
            "id": tmdb_id,
            "name": "Show",
            "title": "Film",
            "first_air_date": "2024-01-01",
            "release_date": "2024-01-01",
            "status": "Ended",
            "seasons": [{"season_number": 1, "episode_count": 1}, {"season_number": 2, "episode_count": 3}],
        }

    async def season(tmdb_id, season):
        return {"episodes": [{"episode_number": number, "air_date": "2024-01-01"} for number in range(1, 2 if season == 1 else 4)]}

    async def expand(*args, **kwargs):
        result = await original_expand(*args, **kwargs)
        candidates = []
        for candidate in result.candidates:
            parsed = parse_media_name(candidate.source_ref["name"])
            episodes = (EpisodeKey("movie", 99, -1, -1),) if media_type == "movie" else tuple(EpisodeKey("tv", 99, *pair) for pair in parsed.season_episodes)
            candidates.append(replace(candidate, evidence=replace(candidate.evidence, title="Film" if media_type == "movie" else "Show", episodes=episodes)))
        return replace(result, candidates=tuple(candidates))

    monkeypatch.setattr(pipeline.metadata, "details", details)
    monkeypatch.setattr(pipeline.metadata, "season", season)
    pipeline.search.expand_share = expand
    actor = operator()
    item = (
        await commands.create(
            actor,
            {
                **tv(),
                "title": "Film" if media_type == "movie" else "Show",
                "media_type": media_type,
                "selection": {"mode": "all"},
                "lifecycle": "paused",
                "policy": {"search_sources": ["manual"]},
            },
            "create",
        )
    )["subscription"]
    await commands.add_source(actor, item["subscription_id"], item["revision"], "https://115.com/s/synthetic", None, "source")
    item = await commands.resume(actor, item["subscription_id"], 2, "resume")
    initial = await commands.run(actor, item["subscription_id"], item["revision"], "initial")
    initial_done = await _finish_subscription(runner, commands.jobs, initial.job_id, now)
    assert initial_done["state"] == "succeeded", initial_done
    selected = ["0"] if media_type == "movie" else ["0", "1", "3"]
    for key in selected:
        name, episodes = sources.pop(key)
        name = name.replace(".mkv", ".New.mkv")
        sources[key + "new"] = name, episodes
        drive.sources[key + "new"] = replace(drive.sources[key], file_id="received-" + key + "new", name=name, sha1=key * 40)
    current = await commands.get(actor, item["subscription_id"])
    scope = None if media_type == "movie" else {"seasons": [1, 2], "episodes": {"1": "all", "2": [1, 3]}}
    _, receipt = await service.refetch(await commands._context(actor, None), "refetch", item["subscription_id"], current["revision"], seasons_episodes=scope)
    result = await _finish_subscription(runner, commands.jobs, receipt["job_id"], now)
    assert result["state"] == "succeeded", result
    cleanup = await commands.db.fetchone("SELECT job_id FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (receipt["job_id"],))
    assert cleanup
    deleted = []

    async def delete(binding, file_id, key):
        deleted.append(file_id)
        del drive.entries[binding, file_id]

    monkeypatch.setattr(drive, "delete", delete, raising=False)
    assert (await _finish_subscription(runner, commands.jobs, cleanup[0], now))["state"] == "succeeded"
    assert sorted(deleted) == ["received-" + key for key in selected]
    assert all(("binding", "received-" + key + "new") in drive.entries for key in selected)
    if media_type == "tv":
        assert ("binding", "received-2") in drive.entries


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [False, True])
async def test_same_name_refetch_preserves_old_file_on_identity_drift_or_cancellation(strm_db, monkeypatch, cancel):
    from dataclasses import replace

    from tests.integration.media_workflows.test_subscription_lifecycle import install_cleanup
    from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription

    sources = {"old": ("Show.S01E01.2160p.mkv", (1,))}
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, sources, (-1,))
    service = install_cleanup(commands, drive, runner, monkeypatch)
    actor = operator()
    item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
    initial = await commands.run(actor, item["subscription_id"], item["revision"], "initial")
    assert (await _finish_subscription(runner, commands.jobs, initial.job_id, now))["state"] == "succeeded"
    sources["new"] = sources.pop("old")
    drive.sources["new"] = replace(drive.sources["old"], file_id="received-new", sha1="a" * 40)
    _, accepted = await service.refetch(await commands._context(actor, None), "refetch", item["subscription_id"], item["revision"], season=1)
    if cancel:
        original_rename = drive.rename

        async def rename(binding, file_id, name, key):
            result = await original_rename(binding, file_id, name, key)
            job = await commands.jobs.get(accepted["job_id"])
            await commands.jobs.cancel(job["job_id"], job["revision"], owner_key="library:default", context=await commands._context(actor, None))
            return result

        monkeypatch.setattr(drive, "rename", rename)
    else:
        drive.add(replace(drive.entries["binding", "received-old"], sha1="b" * 40))
    result = await _finish_subscription(runner, commands.jobs, accepted["job_id"], now)
    assert result["state"] == ("cancelled" if cancel else "failed")
    assert ("binding", "received-old") in drive.entries
    assert not await commands.db.fetchone("SELECT 1 FROM mw_jobs WHERE kind='subscription.cleanup' AND parent_job_id=?", (accepted["job_id"],))
