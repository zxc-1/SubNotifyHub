import asyncio
import json
import sqlite3
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from douban_hotlist import client, parser
from douban_hotlist import resolver_context_ops as subject
from tg_bot.features.hotlist.snapshot import items_from_snapshot


def test_list_hints_and_embedded_rating_survive_snapshot():
    row = {"id": "12345", "url": "https://movie.douban.com/subject/12345/", "title": "Example", "year": "2026", "type": "movie", "rating": {"value": 0}}
    data = {"subject_collection_items": [{"subject": row}], "subject_collection": {"title": "热门电影"}}
    html = '<script id="__NEXT_DATA__" type="application/json">' + json.dumps(data) + "</script>"
    api = parser.parse_hotlist_api_items(list_key="movie_hot", list_url="", data=data)
    embedded = parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", html)
    for result in (api, embedded):
        (item,) = items_from_snapshot([result.items[0].to_dict()])
        assert (item.subject_id, item.year, item.media_type, item.rating) == ("12345", 2026, "movie", 0)


@pytest.mark.parametrize("data", [{"code": 500}, {"items": {}}, {"items": [{"id": "1"}, {}]}, {"items": [None]}, None])
def test_invalid_list_payload_cannot_be_a_successful_empty_page(data):
    with pytest.raises(Exception, match="invalid_payload"):
        parser.parse_hotlist_api_items(list_key="movie_hot", list_url="", data=data)
    assert parser.parse_hotlist_api_items(list_key="movie_hot", list_url="", data={"items": []}).items == []


def test_error_html_cannot_be_a_successful_empty_page():
    with pytest.raises(Exception, match="invalid_payload|challenge"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", "<title>安全验证</title>")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,headers,body,reason",
    [
        (200, {"content-type": "text/html"}, "<title>豆瓣安全验证</title>", "challenge"),
        (429, {"Retry-After": "1"}, "slow down", "rate_limited"),
    ],
)
async def test_first_rejection_cools_down_other_douban_requests(monkeypatch, status, headers, body, reason):
    calls = []

    async def request(req):
        calls.append(req.url.host)
        return httpx.Response(status, headers=headers, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as cl:
        monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=cl))
        for url in ["https://movie.douban.com/subject/12345", "https://m.douban.com/rexxar/api/test"]:
            with pytest.raises(Exception, match=reason):
                await client.fetch_text(url)
    assert calls == ["movie.douban.com"]


@pytest.mark.asyncio
async def test_configured_proxy_failure_is_visible(monkeypatch):
    calls = []
    shared = AsyncMock(side_effect=AssertionError("unexpected shared route"))

    def configure(**kwargs):
        calls.append(kwargs)
        raise ValueError("proxy configuration failed")

    monkeypatch.setattr(client, "get_settings", lambda: SimpleNamespace(DOUBAN_PROXY_URL="http://proxy.invalid:8080"))
    monkeypatch.setattr(client, "get_http_client", shared)
    monkeypatch.setattr(httpx, "AsyncClient", configure)
    for read in (client.fetch_text, client.fetch_json):
        with pytest.raises(Exception, match="network_error"):
            await read("https://m.douban.com/example")
    assert [call.get("proxy") for call in calls] == ["http://proxy.invalid:8080"] * 2
    shared.assert_not_called()


@pytest.mark.asyncio
async def test_subject_requests_share_host_capacity_and_subject_document(monkeypatch):
    from douban_hotlist.fetcher import fetch_subject_html

    peak = active = requests = 0

    async def request(req):
        nonlocal peak, active, requests
        requests += 1
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.002)
        active -= 1
        return httpx.Response(200, text='<div id="info"><span class="year">(2026)</span></div>')

    async with httpx.AsyncClient(transport=httpx.MockTransport(request)) as cl:
        monkeypatch.setattr(client, "get_http_client", AsyncMock(return_value=cl))
        await asyncio.gather(*(fetch_subject_html(str(10000 + i % 10)) for i in range(20)))
    assert requests == 10
    assert 1 < peak <= 3


@pytest.mark.asyncio
async def test_partial_subject_cache_refreshes_only_missing_fields(monkeypatch):
    data = {"hotlist:meta:12345": {"year": 2026, "tags": [], "imdb_id": ""}, "hotlist:aka:12345": []}
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock(side_effect=lambda k, v, **kw: data.update({k: v})))
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    fetch = AsyncMock(return_value='<div id="info"><span property="v:genre">剧情</span> 又名: Example<br/></div>')
    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    assert (await subject.resolve_subject_meta("12345", required_fields={"year"}))["year"] == 2026
    fetch.assert_not_called()
    meta = await subject.resolve_subject_meta("12345", required_fields={"tags"})
    assert meta["tags"] == ["剧情"] and meta["year"] == 2026 and "tags" in meta["known_fields"]
    assert "Example" in await subject.resolve_subject_aka("12345")
    assert fetch.await_count == 1


@pytest.mark.parametrize(
    "html,known",
    [
        ('<div id="info"><span class="year">(2026)</span></div>', False),
        ('<div id="info"><span property="v:genre"></span></div>', True),
    ],
)
def test_absent_tags_are_unknown_but_explicit_empty_genre_is_known(html, known):
    meta = parser.parse_subject_meta(html)
    assert ("tags" in meta["known_fields"]) is known
    assert meta["tags"] == []


def test_subject_type_is_not_inferred_from_incidental_season_words():
    meta = parser.parse_subject_meta('<div id="info"><span class="year">(2026)</span></div><p>Next season episode preview</p>')
    assert meta["media_type_hint"] == ""
    assert "media_type_hint" not in meta["known_fields"]


def test_subject_single_quotes_and_attribute_order_are_supported():
    html = "<meta content='video.movie' property='og:type'><div id='info'><span class='year'>(2026)</span><span property='v:genre'>剧情</span></div>"
    meta = parser.parse_subject_meta(html)
    assert (meta["year"], meta["media_type_hint"], meta["tags"]) == (2026, "movie", ["剧情"])


def test_challenge_cannot_hide_in_a_list_shaped_document():
    html = '<title>安全验证</title><div class="subject-list"><a href="https://movie.douban.com/subject/12345/">Example</a></div>'
    with pytest.raises(Exception, match="challenge"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", html)


def test_generic_error_article_is_not_a_trustworthy_hotlist():
    html = '<div class="article"><a href="https://movie.douban.com/subject/12345/">Try this</a></div>'
    with pytest.raises(Exception, match="invalid_payload"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", html)


def test_explicit_empty_embedded_list_and_unknown_hints_are_valid():
    empty = '<script id="__NEXT_DATA__">{"items": []}</script>'
    assert parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", empty).items == []
    row = {"id": "12345", "title": "Example 2026", "year": True, "type": "unknown", "rating": {"value": "NaN"}}
    result = parser.parse_hotlist_api_items(list_key="movie_hot", list_url="", data={"items": [row]})
    assert (result.items[0].year, result.items[0].media_type, result.items[0].rating) == (None, None, None)


def test_ld_subject_json_shares_trustworthy_aka_and_empty_tags():
    data = {"@type": "TVSeries", "name": "Example", "datePublished": "2026-02-01", "genre": [], "aka": ["Example Season 2"]}
    meta = parser.parse_subject_meta('<script type="application/ld+json">' + json.dumps(data) + "</script>")
    assert (meta["year"], meta["media_type_hint"], meta["tags"], meta["aka"]) == (2026, "tv", [], ["Example Season 2"])
    assert {"year", "media_type_hint", "tags", "aka"} <= set(meta["known_fields"])
    assert meta["field_sources"]["aka"] == "subject_json"


def test_incomplete_aka_label_is_unknown():
    meta = parser.parse_subject_meta('<div id="info"><span class="year">(2026)</span><span>又名:</span>')
    assert meta["aka"] == [] and "aka" not in meta["known_fields"]


def test_valid_dom_list_uses_explicit_item_fields_and_single_quoted_links():
    html = "<ul class='subject-list'><li><a href='https://movie.douban.com/subject/12345/' data-year='2026' data-type='tv'>Example</a></li></ul>"
    result = parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", html)
    assert [(item.subject_id, item.title, item.year, item.media_type) for item in result.items] == [("12345", "Example", 2026, "tv")]


@pytest.mark.parametrize(
    "data",
    [
        {"subject": {"id": "12345", "name": "Unrelated"}},
        {"props": {"pageProps": {"hydration": {"theme": "dark"}}}},
    ],
)
def test_unrelated_next_data_preserves_valid_dom_collection(data):
    script = '<script id="__NEXT_DATA__">' + json.dumps(data) + "</script>"
    dom = "<ul class='subject-list'><li><a href='https://movie.douban.com/subject/12345/' data-year='2026' data-type='tv'>Example</a></li></ul>"
    result = parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", script + dom)
    assert [(item.subject_id, item.year, item.media_type) for item in result.items] == [("12345", 2026, "tv")]
    with pytest.raises(Exception, match="invalid_payload"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", script)


@pytest.mark.parametrize(
    "data",
    [
        {"items": {}},
        {"items": [None]},
        {"items": [{"id": "12345"}]},
        {"subject_collection": {"title": "Broken"}},
        {"code": 500},
        {"error": "upstream failure"},
        {"code": 500, "items": []},
    ],
)
def test_invalid_next_collection_or_explicit_error_cannot_be_masked_by_dom(data):
    script = '<script id="__NEXT_DATA__">' + json.dumps(data) + "</script>"
    dom = '<ul class="subject-list"><li><a href="https://movie.douban.com/subject/12345/">Example</a></li></ul>'
    with pytest.raises(Exception, match="invalid_payload"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", script + dom)


def test_collection_structure_does_not_make_outside_recommendations_trustworthy():
    html = '<ul class="subject-list"></ul><footer><a href="https://movie.douban.com/subject/12345/">Try this</a></footer>'
    with pytest.raises(Exception, match="invalid_payload"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", html)


def test_truncated_html_collection_cannot_be_a_partial_success():
    html = '<ul class="subject-list"><li><a href="https://movie.douban.com/subject/12345/">Example</a></li>'
    with pytest.raises(Exception, match="invalid_payload"):
        parser.parse_hotlist_page("https://m.douban.com/subject_collection/movie_hot", html)


def test_malformed_empty_genre_does_not_become_known_empty():
    meta = parser.parse_subject_meta('<div id="info"><span property="v:genre"></div>')
    assert "tags" not in meta["known_fields"]


def test_malformed_subject_alias_json_does_not_make_positive_cache():
    html = '<script id="__NEXT_DATA__">{"subject": {"id": "12345", "name": "Example", "aka": [null, {}]}}</script>'
    meta = parser.parse_subject_meta(html)
    assert meta["aka"] == [] and "aka" not in meta["known_fields"]


@pytest.mark.asyncio
async def test_failed_subject_refresh_preserves_positive_cache(monkeypatch):
    data = {"hotlist:meta:12345": {"year": 2026, "tags": []}}
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock())
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(subject, "fetch_subject_html", AsyncMock(return_value="<title>安全验证</title>"))
    with pytest.raises(Exception, match="challenge|invalid_payload"):
        await subject.resolve_subject_meta("12345", required_fields={"tags"})
    store.set_json.assert_not_called()
    assert data["hotlist:meta:12345"]["year"] == 2026


@pytest.mark.asyncio
async def test_valid_subject_result_is_shared_by_meta_aka_and_imdb(monkeypatch):
    data = {}
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock(side_effect=lambda k, v, **kw: data.update({k: v})))
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    fetch = AsyncMock(return_value='<div id="info"><span class="year">(2026)</span>IMDb: tt1234567<br/>又名: Example<br/></div>')
    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    await asyncio.gather(subject.resolve_subject_meta("12345"), subject.resolve_subject_aka("12345"), subject.resolve_imdb_id("12345"))
    assert await subject.resolve_imdb_id("12345") == "tt1234567"
    assert await subject.resolve_subject_aka("12345") == ["Example"]
    assert fetch.await_count == 1
    payload = data["hotlist:meta:12345"]
    assert payload["schema_version"] == 2 and "year" in payload["known_fields"]


@pytest.mark.asyncio
async def test_poll_rejection_preserves_real_sqlite_snapshot(monkeypatch, tmp_path):
    from douban_hotlist import poll_fetch, poller_flow
    from douban_hotlist import store_snapshot_ops as snapshots
    from douban_hotlist.flow_types import HotlistPollContext

    connection = sqlite3.connect(tmp_path / "snapshot.sqlite3")
    connection.execute(
        "CREATE TABLE douban_hotlist_snapshot (list_key TEXT PRIMARY KEY, list_title TEXT, last_success_ts REAL, "
        "last_items_json TEXT, last_hash TEXT, last_error_ts REAL, last_error_reason TEXT, last_error_detail TEXT)"
    )
    monkeypatch.setattr(snapshots, "init_db", lambda: None)
    monkeypatch.setattr(snapshots._db, "_with_retry", lambda work, retries=2: work(connection))
    monkeypatch.setattr(snapshots, "_now", lambda: 100)
    row = {"id": "12345", "title": "Example", "year": 2026, "type": "movie"}
    item = parser.parse_hotlist_api_items(list_key="movie_hot", list_url="", data={"items": [row]}).items[0]
    snapshots.update_snapshot_success(list_key="movie_hot", list_title="Original", items=[item], items_hash="original")
    monkeypatch.setattr(poll_fetch, "fetch_collection_items", AsyncMock(return_value=(200, {"code": 500}, "")))
    try:
        context = HotlistPollContext(list_key="movie_hot", list_url="https://m.douban.com/subject_collection/movie_hot")
        assert await poller_flow._fetch_poll_state(context) is None
        snapshot = snapshots.get_snapshot("movie_hot")
        assert snapshot["last_success_ts"] == 100 and snapshot["last_hash"] == "original"
        (restored,) = items_from_snapshot(snapshot["last_items"])
        assert (restored.subject_id, restored.year, restored.media_type) == ("12345", 2026, "movie")
        assert snapshot["last_error_reason"] == "fetch_exception"
    finally:
        connection.close()


@pytest.mark.asyncio
async def test_positive_legacy_aka_and_imdb_survive_recent_unknown_meta(monkeypatch):
    data = {
        "hotlist:meta:12345": {"schema_version": 2, "year": 2026, "tags": [], "fetched_at": 100, "refresh_after": 400},
        "hotlist:aka:12345": ["Example"],
        "hotlist:imdb:12345": "tt1234567",
    }
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock())
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(subject.time, "time", lambda: 101)
    fetch = AsyncMock(side_effect=AssertionError("positive cache should satisfy request"))
    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    assert await subject.resolve_subject_aka("12345") == ["Example"]
    assert await subject.resolve_imdb_id("12345") == "tt1234567"
    fetch.assert_not_called()


@pytest.mark.asyncio
async def test_explicit_empty_aka_is_refreshed_after_300_seconds_even_with_complete_meta(monkeypatch):
    now, data = [100.0], {}
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock(side_effect=lambda k, v, **kw: data.update({k: v})))
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(subject.time, "time", lambda: now[0])
    full = '<meta property="og:type" content="movie"><div id="info"><span class="year">(2026)</span>'
    full += '<span property="v:genre">剧情</span>IMDb: tt1234567<br/>又名:<br/></div>'
    fetch = AsyncMock(side_effect=[full, full.replace("又名:<br/>", "又名: Example<br/>")])
    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    assert await subject.resolve_subject_aka("12345") == []
    assert any(call.kwargs.get("ttl_sec") == 300 for call in store.set_json.await_args_list if call.args[0] == "hotlist:aka:12345")
    now[0] += 301
    data.pop("hotlist:aka:12345")
    assert await subject.resolve_subject_aka("12345") == ["Example"]
    assert fetch.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("refresh_at", [200.0, 401.0])
async def test_refreshing_other_fields_does_not_extend_empty_aka_or_revive_expired_aka(monkeypatch, refresh_at):
    from core.storage.blob_store import AsyncMemoryKVStore

    now = [100.0]
    store = AsyncMemoryKVStore()
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(subject.time, "time", lambda: now[0])
    full = '<meta property="og:type" content="movie"><div id="info"><span class="year">(2026)</span>'
    full += '<span property="v:genre">剧情</span>IMDb: tt1234567<br/>又名:<br/></div>'
    initial = full.replace("IMDb: tt1234567<br/>", "") if refresh_at < 400 else full
    fetch = AsyncMock(side_effect=[initial, full.replace("又名:<br/>", ""), full.replace("又名:<br/>", "又名: Example<br/>")])
    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    assert await subject.resolve_subject_aka("12345") == []
    cached = await store.get_json("hotlist:meta:12345")
    assert cached["aka_refresh_after"] == 400
    now[0] = refresh_at
    meta = await subject.resolve_subject_meta("12345", required_fields={"imdb_id" if refresh_at < 400 else "aka"})
    assert meta["imdb_id"] == "tt1234567" and meta["aka_refresh_after"] == 400
    assert ("aka" in meta["known_fields"]) is (refresh_at < 400)
    now[0] = max(401.0, refresh_at + 1)
    assert await store.get_json("hotlist:aka:12345") is None
    assert await subject.resolve_subject_aka("12345") == ["Example"]
    assert fetch.await_count == 3


@pytest.mark.asyncio
async def test_expired_standalone_aka_cannot_restore_known_meta_after_unrelated_refresh(monkeypatch):
    now = [100.0]
    data = {}
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock(side_effect=lambda k, v, **kw: data.update({k: v})))
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(subject.time, "time", lambda: now[0])
    full = '<meta property="og:type" content="movie"><div id="info"><span class="year">(2026)</span>'
    full += '<span property="v:genre">剧情</span>IMDb: tt1234567<br/>又名:<br/></div>'
    fetch = AsyncMock(
        side_effect=[full.replace("IMDb: tt1234567<br/>", ""), full.replace("又名:<br/>", ""), full.replace("又名:<br/>", "又名: Recovered<br/>")]
    )
    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    assert await subject.resolve_subject_aka("12345") == []
    now[0] = 200
    await subject.resolve_subject_meta("12345", required_fields={"imdb_id"})
    now[0] = 401
    # This store keeps expired payloads visible so the reader must enforce the recorded deadline.
    assert data["hotlist:aka:12345"]["refresh_after"] == 400
    assert await subject.resolve_subject_aka("12345") == ["Recovered"]
    assert fetch.await_count == 3


@pytest.mark.asyncio
async def test_aka_expiring_during_other_field_fetch_is_not_merged_as_known(monkeypatch):
    now = [100.0]
    data = {}
    store = SimpleNamespace(get_json=AsyncMock(side_effect=data.get), set_json=AsyncMock(side_effect=lambda k, v, **kw: data.update({k: v})))
    monkeypatch.setattr(subject, "get_kv_store_async", lambda: store)
    monkeypatch.setattr(subject.time, "time", lambda: now[0])
    full = '<meta property="og:type" content="movie"><div id="info"><span class="year">(2026)</span>'
    full += '<span property="v:genre">剧情</span>IMDb: tt1234567<br/>又名:<br/></div>'
    calls = []

    async def fetch(sid):
        calls.append(sid)
        if len(calls) == 1:
            return full.replace("IMDb: tt1234567<br/>", "")
        now[0] = 401
        return full.replace("又名:<br/>", "")

    monkeypatch.setattr(subject, "fetch_subject_html", fetch)
    assert await subject.resolve_subject_aka("12345") == []
    now[0] = 399
    meta = await subject.resolve_subject_meta("12345", required_fields={"imdb_id"})
    assert meta["imdb_id"] == "tt1234567" and meta["aka_refresh_after"] == 400
    assert "aka" not in meta["known_fields"]
    assert data["hotlist:aka:12345"]["refresh_after"] == 400
