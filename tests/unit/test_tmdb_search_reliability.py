from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio

from core.cache import persist_cache
from core.db.pool_manager import remove_sync_pool
from core.storage.blob_store import AsyncSQLiteKVStore
from douban_hotlist import resolver, resolver_context_ops, resolver_tmdb_ops
from integrations.tmdb_match import client as tmdb_client
from integrations.tmdb_match import search, tmdb_match_api
from integrations.tmdb_match.runtime_config import TmdbMatchRuntimeConfig

SEARCHERS = [
    tmdb_match_api.search_candidates_movie_via_tmdb,
    tmdb_match_api.search_candidates_tv_via_tmdb,
    tmdb_match_api.search_candidates_multi_via_tmdb,
]
FAILURES = [
    (401, "authentication_failed", 401),
    (429, "rate_limited", 429),
    (503, "service_unavailable", 503),
    ("invalid_json", "invalid_response", 200),
    ("missing_results", "invalid_response", 200),
    ("invalid_results", "invalid_response", 200),
    ("network", "network_error", None),
]


class OfflineTmdb:
    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.failure: int | str | None = None
        self.partial: str | None = None
        self.empty = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        language = request.url.params["language"]
        page = int(request.url.params["page"])
        failure = self.failure
        if self.partial == "language" and language == "en-US":
            failure = 503
        if self.partial == "page" and page == 2:
            failure = 503
        if isinstance(failure, int):
            return httpx.Response(failure, json={"status_message": "offline failure"})
        if failure == "network":
            raise httpx.ConnectError("offline connection failure", request=request)
        if failure == "invalid_json":
            return httpx.Response(200, text="not json")
        if failure == "missing_results":
            return httpx.Response(200, json={})
        if failure == "invalid_results":
            return httpx.Response(200, json={"results": {}})
        kind = "movie" if request.url.path.endswith("/movie") else "tv"
        items = (
            []
            if self.empty or page > 1
            else [
                {"id": 101, "media_type": kind, "title": "Unseen Orchid", "name": "Unseen Orchid", "release_date": "2026-01-01", "first_air_date": "2026-01-01"}
            ]
        )
        return httpx.Response(200, json={"results": items})


@pytest_asyncio.fixture
async def offline(monkeypatch: pytest.MonkeyPatch, tmp_path):
    network = OfflineTmdb()
    settings = SimpleNamespace(
        TMDB_API_KEY="offline-token",
        TMDB_LANGUAGE="zh-CN",
        TMDB_ENABLE_DUAL_LANGUAGE_SEARCH=False,
        TMDB_SEARCH_MAX_PAGES=1,
        TMDB_SEARCH_FETCH_N=20,
        TMDB_SEARCH_CACHE_TTL=900,
        TMDB_NEGATIVE_CACHE_TTL=180,
        TMDB_HTTP_CONCURRENCY=1,
    )
    db_path = str(tmp_path / "tmdb-cache.db")
    store = AsyncSQLiteKVStore(strict=True)
    monkeypatch.setattr(persist_cache, "_db_path", lambda: db_path)
    monkeypatch.setattr(search, "get_settings", lambda: settings)
    monkeypatch.setattr(tmdb_client, "get_settings", lambda: settings)
    monkeypatch.setattr(tmdb_client, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(resolver_tmdb_ops, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(search, "get_tmdb_match_runtime", lambda: TmdbMatchRuntimeConfig(retry_max_attempts=1))
    search._SEARCH_CACHE.clear()
    tmdb_client._HTTP_RAW_CACHE.clear()
    async with httpx.AsyncClient(transport=httpx.MockTransport(network)) as http_client:

        async def get_client():
            return http_client

        monkeypatch.setattr(search, "get_http_client", get_client)
        await store.get_json("initialize")
        yield SimpleNamespace(network=network, settings=settings, store=store, db_path=db_path)
    search._SEARCH_CACHE.clear()
    tmdb_client._HTTP_RAW_CACHE.clear()
    remove_sync_pool(db_path, close=True)
    persist_cache._KNOWN_DB_PATHS.discard(db_path)


def _cache_rows(offline) -> list[tuple[str, str]]:
    with sqlite3.connect(offline.db_path) as connection:
        return connection.execute("SELECT k, v FROM kv_cache ORDER BY k").fetchall()


@pytest.mark.asyncio
@pytest.mark.parametrize("search_fn", SEARCHERS, ids=["movie", "tv", "multi"])
@pytest.mark.parametrize("failure,reason,status", FAILURES)
async def test_total_search_failure_is_diagnostic_and_recovery_requests_again(offline, search_fn, failure, reason, status):
    offline.network.failure = failure
    with pytest.raises(RuntimeError, match=reason) as raised:
        await search_fn("Unseen Orchid", year=2026)
    assert type(raised.value).__name__ == "TmdbSearchError"
    assert raised.value.reason == reason
    assert raised.value.status == status
    assert _cache_rows(offline) == []
    assert search._SEARCH_CACHE._d == {}
    assert tmdb_client._HTTP_RAW_CACHE._d == {}

    count = len(offline.network.requests)
    offline.network.failure = None
    recovered = await search_fn("Unseen Orchid", year=2026)
    assert recovered.complete is True
    assert recovered.errors == ()
    assert [candidate.tmdb_id for candidate in recovered] == [101]
    assert len(offline.network.requests) > count


@pytest.mark.asyncio
@pytest.mark.parametrize("search_fn", SEARCHERS, ids=["movie", "tv", "multi"])
async def test_valid_empty_search_is_complete_and_negative_cached_in_memory_and_sqlite(offline, search_fn):
    offline.network.empty = True
    first = await search_fn("Unseen Orchid", year=2026)
    assert first == []
    assert getattr(first, "complete", False) is True
    assert first.errors == ()
    count = len(offline.network.requests)
    second = await search_fn("Unseen Orchid", year=2026)
    assert second.complete is True
    assert len(offline.network.requests) == count
    assert len(_cache_rows(offline)) == 1
    search._SEARCH_CACHE.clear()
    tmdb_client._HTTP_RAW_CACHE.clear()
    third = await search_fn("Unseen Orchid", year=2026)
    assert third.complete is True
    assert third == []
    assert len(offline.network.requests) == count


@pytest.mark.asyncio
@pytest.mark.parametrize("search_fn", SEARCHERS, ids=["movie", "tv", "multi"])
@pytest.mark.parametrize("partial", ["language", "page"])
async def test_partial_search_retains_candidates_without_caching_full_result(offline, search_fn, partial):
    offline.settings.TMDB_ENABLE_DUAL_LANGUAGE_SEARCH = True
    offline.settings.TMDB_SEARCH_MAX_PAGES = 2
    offline.settings.TMDB_SEARCH_FETCH_N = 40
    offline.network.partial = partial
    first = await search_fn("Unseen Orchid", year=2026)
    assert [candidate.tmdb_id for candidate in first] == [101]
    assert getattr(first, "complete", True) is False
    assert first.errors
    assert "service_unavailable" in " ".join(first.errors)
    assert _cache_rows(offline) == []
    assert search._SEARCH_CACHE._d == {}

    count = len(offline.network.requests)
    offline.network.partial = None
    second = await search_fn("Unseen Orchid", year=2026)
    assert second.complete is True
    assert second.errors == ()
    assert len(offline.network.requests) > count
    assert len(_cache_rows(offline)) == 1


@pytest.mark.asyncio
async def test_partial_search_with_only_empty_success_is_not_negative_cached(offline):
    offline.settings.TMDB_ENABLE_DUAL_LANGUAGE_SEARCH = True
    offline.network.empty = True
    offline.network.partial = "language"
    result = await search.search_candidates_via_tmdb("Unseen Orchid", "tv", year=2026)
    assert result == []
    assert getattr(result, "complete", True) is False
    assert result.errors
    assert _cache_rows(offline) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("search_fn", SEARCHERS, ids=["movie", "tv", "multi"])
async def test_missing_api_key_is_an_explicit_failure_without_request_or_cache(offline, search_fn):
    offline.settings.TMDB_API_KEY = ""
    with pytest.raises(RuntimeError, match="missing_api_key"):
        await search_fn("Unseen Orchid", year=2026)
    assert offline.network.requests == []
    assert _cache_rows(offline) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("partial", ["language", "page"])
async def test_hotlist_rejects_partial_unique_candidate_and_retries_before_long_cache(offline, partial):
    offline.settings.TMDB_ENABLE_DUAL_LANGUAGE_SEARCH = True
    offline.settings.TMDB_SEARCH_MAX_PAGES = 2
    offline.settings.TMDB_SEARCH_FETCH_N = 40
    offline.network.partial = partial
    with pytest.raises(RuntimeError, match="search_incomplete"):
        await resolver_tmdb_ops.resolve_tmdb_by_title("Unseen Orchid", year=2026, prefer_media_type="tv")
    assert _cache_rows(offline) == []
    count = len(offline.network.requests)
    offline.network.partial = None
    result = await resolver_tmdb_ops.resolve_tmdb_by_title("Unseen Orchid", year=2026, prefer_media_type="tv")
    assert result["tmdb_id"] == 101
    assert len(offline.network.requests) > count
    title_rows = [row for row in _cache_rows(offline) if row[0].startswith("hotlist:tmdb:title:")]
    assert len(title_rows) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("partial", [False, True], ids=["failed", "partial"])
async def test_hotlist_subscription_entry_preserves_search_failure_without_side_effects(offline, monkeypatch: pytest.MonkeyPatch, partial):
    created = []

    async def html(subject_id: str):
        return '<meta property="og:type" content="tv"><span class="year">(2026)</span>'

    async def create(**kwargs):
        created.append(kwargs)
        return True, "ok"

    monkeypatch.setattr(resolver_context_ops, "fetch_subject_html", html)
    monkeypatch.setattr(resolver, "ensure_auto_subscription", create)
    if partial:
        offline.settings.TMDB_ENABLE_DUAL_LANGUAGE_SEARCH = True
        offline.network.partial = "language"
    else:
        offline.network.failure = 503
    reason = "search_incomplete" if partial else "service_unavailable"
    with pytest.raises(RuntimeError, match=reason):
        await resolver.resolve_and_subscribe("1", title_hint="Unseen Orchid", prefer_media_type="tv")
    assert created == []
    assert not any(key.startswith("hotlist:tmdb:title:") for key, _ in _cache_rows(offline))


@pytest.mark.asyncio
async def test_old_pseudo_negative_cache_keys_are_ignored(offline):
    old_key = ("tv", "unseen orchid", 2026, 8, "zh-cn", False, 1)
    await offline.store.set_json(search.db_cache_key(*old_key), [], ttl_sec=180)
    search._SEARCH_CACHE.set(old_key, [], ttl=180)
    result = await search.search_candidates_tv_via_tmdb("Unseen Orchid", year=2026)
    assert [candidate.tmdb_id for candidate in result] == [101]
    assert len(offline.network.requests) > 0


@pytest.mark.asyncio
@pytest.mark.parametrize("search_fn", SEARCHERS, ids=["movie", "tv", "multi"])
async def test_invalid_parameters_are_not_a_valid_empty_search(offline, search_fn):
    with pytest.raises(RuntimeError, match="invalid_parameters"):
        await search_fn("Unseen Orchid", year="invalid")
    assert offline.network.requests == []
    assert _cache_rows(offline) == []
