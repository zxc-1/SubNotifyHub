"""Subscription artwork: each run records what TMDB returned; views serve it through poster_cache, never redacted."""

import pytest

from tests.integration.media_workflows.test_subscription_api import make_commands, operator, tv
from tests.integration.media_workflows.test_subscription_management_surface import _client, _create
from tests.integration.media_workflows.test_subscription_pipeline import _activate_manual_subscription, _finish_subscription, _wire_manual_subscription
from tests.unit.media_workflows.test_playback_grants import strm_db as _fixture

strm_db = _fixture
pytestmark = pytest.mark.asyncio
_POSTER = "https://image.tmdb.org/t/p/w500/poster.jpg"
_BACKDROP = "https://image.tmdb.org/t/p/w1280/wide.jpg"


class _ArtworkMetadata:
    """The wired TMDB fake plus the artwork fields a real details reply carries."""

    def __init__(self, inner, artwork):
        self.inner, self.artwork = inner, artwork

    async def details(self, media_type, tmdb_id):
        return {**await self.inner.details(media_type, tmdb_id), **self.artwork}

    async def season(self, tmdb_id, season):
        return await self.inner.season(tmdb_id, season)


class _PosterCache:
    def __init__(self, *, fail=False):
        self.fail, self.calls = fail, []

    async def cache_remote_url(self, url):
        self.calls.append(url)
        if self.fail:
            raise OSError("poster cache disk is full")
        return "/poster_cache/" + url.rsplit("/", 1)[-1] + "?v=1"


async def test_each_run_records_the_artwork_tmdb_returned_without_bumping_the_revision(strm_db):
    commands, _, runner, now = await _wire_manual_subscription(strm_db, {"e01": ("Show.S01E01.2160p.mkv", (1,))}, (-1, -1))
    pipeline = runner._registry.handler("subscription.run").__self__
    inner = pipeline.metadata
    actor = operator()
    item = await _activate_manual_subscription(
        commands, actor, {"mode": "explicit", "seasons": [1], "episode_ranges": {"1": {"max_episode": 1}}}, {"quality": {"min_resolution": "2160p"}}
    )
    key = item["subscription_id"]
    assert (item["poster_path"], item["backdrop_path"], item["year"]) == (None, None, None)

    async def run(artwork, request_key):
        pipeline.metadata = _ArtworkMetadata(inner, artwork)
        current = await commands.get(actor, key)
        receipt = await commands.run(actor, key, current["revision"], request_key)
        assert (await _finish_subscription(runner, commands.jobs, receipt.job_id, now))["state"] == "succeeded"
        saved = await commands.get(actor, key)
        assert saved["revision"] == current["revision"]
        return saved["poster_path"], saved["backdrop_path"], saved["year"]

    assert await run({"poster_path": "/first.jpg", "backdrop_path": "/wide.jpg"}, "first") == ("/first.jpg", "/wide.jpg", 2024)
    # TMDB 换了海报、去掉了背景图：照这一轮的写
    assert await run({"poster_path": "/second.jpg", "backdrop_path": None}, "second") == ("/second.jpg", None, 2024)
    # 不是 TMDB 相对路径的值不写进库
    assert await run({"poster_path": "https://image.example/x.jpg", "backdrop_path": "../wide.jpg"}, "third") == (None, None, 2024)


async def test_subscription_views_serve_artwork_from_poster_cache(strm_db):
    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        cache = _PosterCache()
        client._transport.app.state.poster_cache = cache
        created = await _create(client, tv(), "create")
        assert (created["poster_url"], created["backdrop_url"], created["year"]) == (None, None, None)
        await commands.db.execute(
            "UPDATE mw_subscriptions SET poster_path='/poster.jpg',backdrop_path='/wide.jpg',year=2024 WHERE subscription_id=?", (created["subscription_id"],)
        )
        detail = (await client.get(f"/api/media/subscriptions/{created['subscription_id']}")).json()["data"]
        listed = (await client.get("/api/media/subscriptions")).json()["data"]["items"]
    for view in (detail, listed[0]):
        assert (view["poster_url"], view["backdrop_url"], view["year"]) == ("/poster_cache/poster.jpg?v=1", "/poster_cache/wide.jpg?v=1", 2024)
        assert "poster_path" not in view and "backdrop_path" not in view
    assert sorted(set(cache.calls)) == [_BACKDROP, _POSTER]


@pytest.mark.parametrize("cache", [None, _PosterCache(fail=True)], ids=["no-cache", "cache-fails"])
async def test_subscription_views_fall_back_to_tmdb_urls_and_keep_them_unredacted(strm_db, cache):
    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        if cache is not None:
            client._transport.app.state.poster_cache = cache
        created = await _create(client, tv(), "create")
        await commands.db.execute(
            "UPDATE mw_subscriptions SET poster_path='/poster.jpg',backdrop_path='/wide.jpg' WHERE subscription_id=?", (created["subscription_id"],)
        )
        response = await client.get(f"/api/media/subscriptions/{created['subscription_id']}")
    assert response.status_code == 200, response.text
    view = response.json()["data"]
    assert (view["poster_url"], view["backdrop_url"], view["year"]) == (_POSTER, _BACKDROP, None)


async def test_discovery_adds_poster_cache_urls_next_to_the_tmdb_paths(strm_db):
    from types import SimpleNamespace

    from integrations.media_workflows.tmdb import TmdbAdapter

    async def get_json(path, *, params=None):
        return {
            "page": 1,
            "total_pages": 1,
            "results": [
                {"id": 21, "title": "Fixture Film", "media_type": "movie", "poster_path": "/poster.jpg", "backdrop_path": "/wide.jpg"},
                {"id": 22, "name": "Fixture Show", "media_type": "tv"},
            ],
        }

    commands = await make_commands(strm_db)
    async with _client(commands) as client:
        client._transport.app.state.poster_cache = _PosterCache()
        client._transport.app.state.media_workflows.catalog = TmdbAdapter(SimpleNamespace(get_json=get_json))
        response = await client.get("/api/media/subscriptions/discover/trending-mixed")
    assert response.status_code == 200, response.text
    film, show = response.json()["data"]["items"]
    assert (film["poster_path"], film["poster_url"], film["backdrop_path"], film["backdrop_url"]) == (
        "/poster.jpg",
        "/poster_cache/poster.jpg?v=1",
        "/wide.jpg",
        "/poster_cache/wide.jpg?v=1",
    )
    assert (show["poster_url"], show["backdrop_url"]) == (None, None)
