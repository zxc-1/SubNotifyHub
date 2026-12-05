"""Hotlist automation: TMDB charts, per-round cap, TMDB blacklist, Emby presence and round history."""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from douban_hotlist import automation, backfill_flow, emby_presence, poll_auto_create, resolver, store, store_automation_ops
from douban_hotlist.builtins import get_builtin_lists
from douban_hotlist.poller_flow import run_process_one_list
from douban_hotlist.utils import canonical_list_url
from tests.unit.test_hotlist_pending_reliability import env as _env

env = _env
TMDB_KEY = "tmdb_movie_popular"


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(automation, "_settings_path", lambda: tmp_path / "hotlist" / "automation.json")
    # 这些用例测的是打开热榜自动化（HOTLIST_AUTOMATION_ENABLED）以后的行为；关着时见 test_hotlist_automation_switch.py
    monkeypatch.setattr(automation, "enabled", lambda: True)


class Charts:
    def __init__(self, rows):
        self.rows = rows
        self.paths = []

    async def get_json(self, path, *, params=None):
        self.paths.append((path, dict(params or {})))
        return {"results": self.rows}


def movie(tmdb_id, **fields):
    return {"id": tmdb_id, "title": f"Film {tmdb_id}", "release_date": "2026-01-02", "vote_average": 7.5, **fields}


@pytest.fixture
def charts(env, monkeypatch):
    gateway = Charts([movie(101), movie(102), movie(103)])
    monkeypatch.setattr("ports.app_context.get_ctx_optional", lambda: SimpleNamespace(tmdb_gateway=gateway))
    created = []

    async def ensure(*, tmdbid, type, **_kwargs):
        from forward_bridge.subscription_mutation import before_subscription_mutation

        before_subscription_mutation("create", type, tmdbid)
        created.append((type, tmdbid))
        return True, "ok"

    async def douban_lookup(*_args, **_kwargs):
        raise AssertionError("TMDB charts must not query Douban")

    monkeypatch.setattr("forward_bridge.subscription_api.ensure_mediahelp_subscription", ensure)
    monkeypatch.setattr(poll_auto_create, "resolve_and_subscribe", resolver.resolve_and_subscribe)
    monkeypatch.setattr(backfill_flow, "resolve_and_subscribe", resolver.resolve_and_subscribe)
    monkeypatch.setattr(resolver, "resolve_subject_meta", douban_lookup)
    store.upsert_subscription(chat_id=1, list_key=TMDB_KEY, list_url=canonical_list_url(TMDB_KEY), filters={"auto_rules": {}})
    return SimpleNamespace(gateway=gateway, created=created)


def pending():
    sub = store.get_subscription(chat_id=1, list_key=TMDB_KEY)
    return ((sub["filters"].get("_hotlist_state") or {}).get("pending") or {}) if sub else {}


async def poll():
    await run_process_one_list(list_key=TMDB_KEY, list_url=canonical_list_url(TMDB_KEY))


def test_tmdb_charts_are_builtin_sources_with_public_pages():
    lists = {item["key"]: item for item in get_builtin_lists()}
    assert lists[TMDB_KEY]["url"] == "https://www.themoviedb.org/movie"
    assert {"tmdb_tv_popular", "tmdb_movie_trending_week", "tmdb_tv_airing_today"} <= set(lists)
    assert lists["movie_real_time_hotest"]["url"] == "https://m.douban.com/subject_collection/movie_real_time_hotest/"


@pytest.mark.asyncio
async def test_tmdb_chart_subscribes_by_tmdb_identity_without_douban_lookup(charts):
    await poll()
    assert charts.created == [("movie", 101), ("movie", 102), ("movie", 103)]
    assert charts.gateway.paths[0] == ("/movie/popular", {"page": 1})
    assert pending() == {}


@pytest.mark.asyncio
async def test_round_cap_limits_automatic_creations_and_keeps_the_rest_pending(charts):
    automation.save_settings({"max_create_per_round": 1})
    await poll()
    assert charts.created == [("movie", 101)]
    assert {row["reason"] for row in pending().values()} == {automation.ROUND_LIMIT}
    assert all(row.get("create_attempts", 0) == 0 for row in pending().values())
    await poll()
    assert charts.created == [("movie", 101), ("movie", 102)]
    result = await backfill_flow.run_backfill_next_page(chat_id=1, list_key=TMDB_KEY)
    assert result["ok"]
    assert ("movie", 103) in charts.created, "a requested backfill is not limited by the automatic round cap"


@pytest.mark.asyncio
async def test_blacklist_blocks_automatic_creation_terminally(charts):
    store_automation_ops.add_blacklist(media_type="movie", tmdb_id=102, title="Blocked")
    await poll()
    assert charts.created == [("movie", 101), ("movie", 103)]
    assert pending() == {}
    await poll()
    assert ("movie", 102) not in charts.created
    runs = store_automation_ops.list_runs(list_key=TMDB_KEY)["items"]
    assert runs[-1]["rule_rejected"] == 1 and runs[-1]["created_ok"] == 2
    assert store_automation_ops.remove_blacklist(media_type="movie", tmdb_id=102)
    assert store_automation_ops.list_blacklist() == []


@pytest.mark.asyncio
async def test_existing_emby_title_is_skipped_and_unreachable_emby_defers(charts, monkeypatch):
    automation.save_settings({"skip_existing_emby": True})
    answers = {101: True, 102: None, 103: False}

    async def exists(*, media_type, tmdb_id):
        return answers[tmdb_id]

    monkeypatch.setattr(emby_presence, "exists", exists)
    await poll()
    assert charts.created == [("movie", 103)]
    assert set(pending()) == {"tmdb-movie-102"}
    assert pending()["tmdb-movie-102"]["reason"] == automation.EMBY_UNAVAILABLE

    answers[102] = False
    from douban_hotlist import pending_store

    monkeypatch.setattr(pending_store, "_now", lambda: 10**12)
    await poll()
    assert charts.created == [("movie", 103), ("movie", 102)]
    assert ("movie", 101) not in charts.created


@pytest.mark.asyncio
async def test_round_history_keeps_counts_reasons_and_the_newest_rounds(charts, monkeypatch):
    monkeypatch.setattr(store_automation_ops, "RUN_HISTORY_LIMIT", 2)
    automation.save_settings({"max_create_per_round": 2})
    for _ in range(3):
        await poll()
    history = store_automation_ops.list_runs(list_key=TMDB_KEY)
    assert history["total"] == 2
    newest, older = history["items"]
    assert newest["completed_ts"] >= older["completed_ts"] and newest["source"] == "poll"
    assert (older["created_ok"], newest["created_ok"]) == (1, 0)
    assert all(run["started_ts"] <= run["completed_ts"] for run in history["items"])


@pytest.mark.asyncio
async def test_admin_api_manages_settings_blacklist_and_history(env):
    from fastapi import FastAPI

    from admin.routes_base import get_admin_user
    from admin.routes_hotlist_automation import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_admin_user] = lambda: "admin"
    base = "/admin/api/hotlist/automation"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(base)).json() == {"settings": {"max_create_per_round": 0, "skip_existing_emby": False}, "blacklist_total": 0}
        saved = await client.put(base, json={"max_create_per_round": 3, "skip_existing_emby": True})
        assert saved.status_code == 200 and saved.json()["settings"] == {"max_create_per_round": 3, "skip_existing_emby": True}
        assert (await client.put(base, json={"max_create_per_round": -1})).status_code == 422
        added = await client.post(base + "/blacklist", json={"media_type": "tv", "tmdb_id": 7, "title": "Show"})
        assert added.status_code == 201 and added.json()["tmdb_id"] == 7
        assert [row["tmdb_id"] for row in (await client.get(base + "/blacklist")).json()["items"]] == [7]
        assert (await client.post(base + "/blacklist", json={"media_type": "book", "tmdb_id": 7})).status_code == 422
        assert (await client.delete(base + "/blacklist/tv/7")).status_code == 200
        assert (await client.delete(base + "/blacklist/tv/7")).status_code == 404
        store_automation_ops.record_run(
            {"run_id": "r1", "chat_id": 1, "list_key": TMDB_KEY, "source": "poll", "started_ts": 1.0, "completed_ts": 2.0, "created_ok": 1, "reason": ""}
        )
        runs = (await client.get(base + "/runs", params={"list_key": TMDB_KEY})).json()
        assert runs["total"] == 1 and runs["items"][0]["created_ok"] == 1
        assert (await client.get(base + "/runs", params={"limit": 0})).status_code == 422


def test_settings_validation_keeps_previous_defaults(env):
    assert automation.load_settings() == {"max_create_per_round": 0, "skip_existing_emby": False}
    for invalid in ({"max_create_per_round": -1}, {"max_create_per_round": "2"}, {"skip_existing_emby": 1}, {"other": True}):
        with pytest.raises(automation.AutomationSettingsError):
            automation.save_settings(invalid)
    assert automation.save_settings({"max_create_per_round": 5}) == {"max_create_per_round": 5, "skip_existing_emby": False}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(200, json={"Items": [{"Type": "Movie", "ProviderIds": {"Tmdb": "101"}}], "TotalRecordCount": 1}), True),
        (httpx.Response(200, json={"Items": [], "TotalRecordCount": 0}), False),
        (httpx.Response(200, json={"Items": [{"Type": "Movie", "ProviderIds": {"Tmdb": "9"}}], "TotalRecordCount": 4000}), False),
        (httpx.Response(503), None),
    ],
)
async def test_emby_presence_reads_integration_settings_and_verifies_provider_ids(response, expected):
    seen = []

    def respond(request):
        seen.append(request)
        return response

    settings = SimpleNamespace(EMBY_BASE_URL="http://emby/", EMBY_API_KEY="fixture-key")
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        assert await emby_presence.exists(media_type="movie", tmdb_id=101, settings=settings, http=http) is expected
    assert seen[0].url.path == "/Items" and seen[0].url.params["AnyProviderIdEquals"] == "tmdb.101"
    assert seen[0].headers["X-Emby-Token"] == "fixture-key"
    assert await emby_presence.exists(media_type="movie", tmdb_id=101, settings=SimpleNamespace(EMBY_BASE_URL="", EMBY_API_KEY="")) is None
