from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from admin.routes_base import get_admin_user
from admin.routes_media_subscriptions import router as subscription_router
from admin.routes_media_system import router as system_router
from application.usecases.media_workflows.configuration import ConfigurationCommands
from application.usecases.media_workflows.library import LibraryCommands
from application.usecases.media_workflows.native_subscription_backend import NativeSubscriptionBackend
from domain.media_workflows.library import CloudEntry
from integrations.media_workflows.credentials import credential_ref
from services.media_workflows.stores.config import ConfigStore
from services.media_workflows.stores.library import LibraryStore
from tests.integration.media_workflows.test_subscription_api import make_commands, operator, tv
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture
pytestmark = pytest.mark.asyncio
_SUBSCRIPTIONS = "/api/media/subscriptions"
_DEFAULTS = "/api/media/subscription-defaults"
_CONFIG = "/api/media/config"


async def _no_refresh():
    pass


def _client(commands):
    app = FastAPI()
    app.include_router(subscription_router)
    app.include_router(system_router)
    app.dependency_overrides[get_admin_user] = lambda: "test"
    config = ConfigStore(commands.db)
    library = LibraryStore(commands.db, commands.jobs)
    library_commands = LibraryCommands(library, commands.drive, commands.jobs, commands.requests)
    app.state.media_workflows = SimpleNamespace(
        ready=True,
        backend_instance_id="native:test",
        require_ready=lambda: None,
        events=commands.jobs.events,
        subscription_commands=commands,
        config=config,
        config_commands=ConfigurationCommands(config, commands.jobs.events, commands.requests, library_commands=library_commands),
        library_commands=library_commands,
        refresh_limits=_no_refresh,
    )
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def _save_config(client, patch, key):
    revision = (await client.get(_CONFIG)).json()["data"]["revision"]
    return await client.patch(_CONFIG, json={"expected_revision": revision, "patch": patch}, headers={"Idempotency-Key": key})


async def _create(client, payload, key):
    response = await client.post(_SUBSCRIPTIONS, json=payload, headers={"Idempotency-Key": key})
    assert response.status_code == 201, response.text
    return response.json()["data"]["subscription"]


async def test_subscription_creation_inherits_saved_target_when_omitted(strm_db):
    commands = await make_commands(strm_db)
    await commands.db.execute("UPDATE mw_bindings SET credential_ref=? WHERE binding_id='binding'", (credential_ref("fixture-cookie"),))
    body = tv()
    target = body.pop("target")
    async with _client(commands) as client:
        saved = await _save_config(client, {"subscription_defaults": {"target": target}}, "directory")
        assert saved.status_code == 200, saved.text
        defaults = (await client.get(_DEFAULTS)).json()["data"]
        assert defaults["target"] == target
        # 网页新建的订阅和其他入口一样默认按计划运行
        assert defaults["schedule"]["enabled"] is True
        ordinary = await _create(client, body, "ordinary")
        compatibility = NativeSubscriptionBackend(client._transport.app.state.media_workflows)
        compat = (await compatibility.ensure(operator(), {**body, "tmdb_id": 100}, "compatibility"))["subscription"]

        assert ordinary["target"] == compat["target"] == target
        assert ordinary["schedule"]["enabled"] is True
        assert compat["schedule"]["enabled"] is True

        assert (await _create(client, {**body, "tmdb_id": 101, "target": None}, "null-target"))["target"] == target

        explicit = {**target, "root_id": "elsewhere"}
        commands.drive.add(CloudEntry("binding", "elsewhere", "0", "Elsewhere", True, 0, None, None, None))
        assert (await _create(client, {**body, "tmdb_id": 102, "target": explicit}, "explicit"))["target"] == explicit
        changed = await _save_config(client, {"subscription_defaults": {"target": explicit}}, "new-directory")
        assert changed.status_code == 200, changed.text
        replay = await _create(client, body, "ordinary")
        assert replay == ordinary
        assert (await _create(client, {**body, "tmdb_id": 103}, "new-ordinary"))["target"] == explicit


async def test_saved_defaults_and_edited_policy_control_the_next_run(strm_db):
    commands, drive, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1,))
    actor = operator()
    drive.free_bytes = 1024
    async with _client(commands) as client:
        defaults = {
            "validation_budget": {"max_attempted": 1, "max_valid_discovered": 1, "interval_seconds": 1.5},
            "file_filter": {"extensions": ["MKV"]},
            "space_guard": {"enabled": True, "min_free_bytes": 1024},
        }
        saved = await _save_config(client, {"cron": "5 */6 * * *", "subscription_defaults": defaults}, "defaults")
        assert saved.status_code == 200, saved.text
        displayed = (await client.get(_DEFAULTS)).json()["data"]
        assert displayed["schedule"]["cron"] == "5 */6 * * *"
        assert displayed["policy"]["validation_budget"] == defaults["validation_budget"]
        assert displayed["policy"]["file_filter"]["extensions"] == [".mkv"]

        compatibility = NativeSubscriptionBackend(client._transport.app.state.media_workflows)
        compat = (await compatibility.ensure(actor, {**tv(), "tmdb_id": 100, "lifecycle": "paused"}, "compatibility"))["subscription"]
        assert compat["policy"]["validation_budget"] == defaults["validation_budget"]
        item = await _activate_manual_subscription(commands, actor, {"mode": "explicit", "seasons": [1]}, {})
        ref = f"{_SUBSCRIPTIONS}/{item['subscription_id']}"
        assert item["policy"]["validation_budget"] == defaults["validation_budget"]
        assert item["policy"]["space_guard"] == defaults["space_guard"]
        assert item["schedule"]["cron"] == displayed["schedule"]["cron"]
        await commands.add_source(actor, item["subscription_id"], item["revision"], "https://115.com/s/second-fixture", None, "second-source")
        saved_item = (await client.get(ref)).json()["data"]

        response = await client.patch(
            ref,
            json={
                "expected_revision": saved_item["revision"],
                "display_name": "Fixture subscription",
                "policy": {"file_filter": {"extensions": ["MP4"]}},
            },
            headers={"Idempotency-Key": "edit"},
        )
        assert response.status_code == 200, response.text
        updated = response.json()["data"]
        assert updated["policy"]["validation_budget"] == defaults["validation_budget"]
        assert updated["policy"]["file_filter"]["extensions"] == [".mp4"]

        response = await client.post(ref + "/run", json={"expected_revision": updated["revision"]}, headers={"Idempotency-Key": "run"})
        assert response.status_code == 202, response.text
        result = (await _finish_subscription(runner, commands.jobs, response.json()["data"]["job_id"], now))["result"]
        assert result["counts"]["verified"] == 0
        reasons = {candidate["reason_code"] for candidate in result["search"]["candidates"]}
        assert reasons == {"FILE_EXTENSION_FILTERED"}
        (manual,) = result["search"]["source_outcomes"]
        assert manual["source_id"] == "manual" and manual["requests"] == 1 and manual["truncated"]
        assert not any(call[0] in {"receive", "mkdir", "move"} for call in drive.calls)


async def test_subscription_progress_filters_before_pagination_and_lists_only_its_completed_runs(strm_db):
    commands, _, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1,))
    actor = operator()
    item = await _activate_manual_subscription(
        commands, actor, {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 1}}}, {"pause_when_complete": False}
    )
    subscription_id = item["subscription_id"]
    other = (await commands.create(actor, {**tv(), "tmdb_id": 101, "lifecycle": "paused"}, "other"))["subscription"]
    first = await commands.run(actor, subscription_id, item["revision"], "first-run")
    assert (await _finish_subscription(runner, commands.jobs, first.job_id, now))["state"] == "succeeded"
    now[0] += 1000
    second = await commands.run(actor, subscription_id, item["revision"], "second-run")
    assert (await _finish_subscription(runner, commands.jobs, second.job_id, now))["state"] == "succeeded"
    now[0] += 1000
    third = await commands.run(actor, subscription_id, item["revision"], "third-run")
    async with _client(commands) as client:
        ref = f"{_SUBSCRIPTIONS}/{subscription_id}/runs"
        first_page = await client.get(ref, params={"limit": 1})
        assert first_page.status_code == 200, first_page.text
        page = first_page.json()["data"]
        assert [(row["job_id"], row["state"]) for row in page["items"]] == [(second.job_id, "succeeded")]
        assert all(row["job_id"] != third.job_id and "input" not in row for row in page["items"])
        cursor = page["next_cursor"]
        assert cursor
        page = (await client.get(ref, params={"cursor": cursor, "limit": 1})).json()["data"]
        assert [row["job_id"] for row in page["items"]] == [first.job_id]
        assert page["next_cursor"] is None
        response = await client.get(f"{_SUBSCRIPTIONS}/{other['subscription_id']}/runs", params={"cursor": cursor})
        assert response.status_code == 422 and response.json()["error"]["code"] == "VALIDATION_ERROR", response.text
        missing = await client.get(f"{_SUBSCRIPTIONS}/no-subscription/runs")
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND", missing.text

        response = await client.get(_SUBSCRIPTIONS, params={"progress": "complete", "limit": 1})
        assert response.status_code == 200, response.text
        complete = response.json()["data"]
        assert complete["total"] == 1
        assert complete["items"][0]["subscription_id"] == subscription_id
        assert complete["items"][0]["latest_job_state"] == "queued"
        assert complete["items"][0]["completion"] == "incomplete"
        assert complete["next_cursor"] is None
        incomplete = (await client.get(_SUBSCRIPTIONS, params={"progress": "incomplete"})).json()["data"]
        assert [row["subscription_id"] for row in incomplete["items"]] == [other["subscription_id"]]


async def test_subscription_discovery_reuses_tmdb_gateway_and_lists_supported_extensions(strm_db):
    from integrations.media_workflows.tmdb import TmdbAdapter
    from services.media_workflows.library.parser import VIDEO_EXTENSIONS

    calls = []

    async def get_json(path, *, params=None):
        calls.append((path, params))
        return {
            "page": params["page"],
            "total_pages": 3,
            "results": [
                {"id": 21, "title": "Fixture Film", "media_type": "movie", "poster_path": "/movie.jpg", "vote_average": 7.5, "hidden": "fixture"},
                {"id": 22, "name": "Fixture Show", "media_type": "tv"},
                {"id": 23, "name": "Fixture Performer", "media_type": "person"},
                {"id": True, "name": "Invalid", "media_type": "tv"},
            ]
            if path.startswith("/trending")
            else [{"id": 7, "title": "Fixture Film"} if path.startswith("/movie") else {"id": 8, "name": "Fixture Show"}],
        }

    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        client._transport.app.state.media_workflows.catalog = TmdbAdapter(SimpleNamespace(get_json=get_json))
        for collection, expected, page in (
            ("popular-movies", [(7, "movie")], 2),
            ("popular-tv", [(8, "tv")], 3),
            ("trending-mixed", [(21, "movie"), (22, "tv")], 1),
        ):
            response = await client.get(f"{_SUBSCRIPTIONS}/discover/{collection}", params={"page": page})
            assert response.status_code == 200, response.text
            data = response.json()["data"]
            assert [(row["id"], row["media_type"]) for row in data["items"]] == expected
            assert data["next_page"] == (page + 1 if page < 3 else None)
            assert "hidden" not in data["items"][0]
            if collection == "trending-mixed":
                assert data["items"][0]["vote_average"] == 7.5

        assert calls == [("/movie/popular", {"page": 2}), ("/tv/popular", {"page": 3}), ("/trending/all/day", {"page": 1})]
        extensions = await client.get(f"{_SUBSCRIPTIONS}/video-extensions")
        assert extensions.status_code == 200, extensions.text
        assert extensions.json()["data"] == ["." + ext for ext in sorted(VIDEO_EXTENSIONS)]


async def test_create_response_can_replay_an_existing_receipt_without_latest_job_state(strm_db):
    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        created = await _create(client, tv(), "historical")
        await commands.db.execute(
            """UPDATE mw_idempotency
               SET response_json=json_remove(response_json,'$.subscription.latest_job_state')
               WHERE operation='subscription.create' AND request_key='historical'"""
        )
        assert await _create(client, tv(), "historical") == created
