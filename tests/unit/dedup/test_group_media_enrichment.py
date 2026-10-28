"""group_media_enrichment 单测：重复组 media_id → 片名 / 年份 / 海报的懒加载反查。

TMDB 取详情与 poster_cache 全部 mock，只验证本模块的编排：media_id 解析与类型判定、
movie→tv 兜底顺序、命中 24h / 未命中 1h 缓存、并发上限 4、单项失败隔离、未配置 key 整批降级。
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import pytest

import core.cache.ttl_cache as ttl_cache_module
import services.dedup.services.group_media_enrichment as gme
from domain.models import TmdbMeta

pytestmark = pytest.mark.asyncio

_UNMATCHED = gme.DedupMediaInfo(matched=False, kind=None, title=None, year=None, rating=None, poster_url=None, backdrop_url=None)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch: pytest.MonkeyPatch):
    gme.clear_media_cache()
    monkeypatch.setattr(gme, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY="test-key"))
    yield
    gme.clear_media_cache()


class _FakePosterCache:
    def __init__(self, mapping: dict[str, str] | None = None) -> None:
        self.requested: list[str] = []
        self._mapping = mapping or {}

    async def cache_remote_url(self, url: str) -> str | None:
        self.requested.append(url)
        return self._mapping.get(url)


def _meta(title: str, *, year: int | None = 2024, score: float | None = 7.5, poster: str | None = None, backdrop: str | None = None) -> TmdbMeta:
    return TmdbMeta(title=title, year=year, score=score, poster_url=poster, backdrop_url=backdrop)


def _install_fetch(monkeypatch: pytest.MonkeyPatch, table: dict[tuple[str, str], TmdbMeta | None]) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []

    async def _fetch(media_type: str, tmdb_id: str) -> TmdbMeta | None:
        calls.append((media_type, tmdb_id))
        return table.get((media_type, tmdb_id))

    monkeypatch.setattr(gme, "_fetch_tmdb_meta", _fetch)
    return calls


async def test_movie_id_resolves_and_warms_images_via_poster_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    backdrop = "https://image.tmdb.org/t/p/w500/b.jpg"
    calls = _install_fetch(monkeypatch, {("movie", "693134"): _meta("沙丘2", year=2024, score=8.2, poster=poster, backdrop=backdrop)})
    cache = _FakePosterCache({poster: "/poster_cache/p.jpg", backdrop: "/poster_cache/b.jpg"})

    infos = await gme.resolve_group_media_infos(["tmdb:693134"], poster_cache=cache)

    assert calls == [("movie", "693134")]
    assert infos["tmdb:693134"] == gme.DedupMediaInfo(
        matched=True,
        kind="movie",
        title="沙丘2",
        year=2024,
        rating=8.2,
        poster_url="/poster_cache/p.jpg",
        backdrop_url="/poster_cache/b.jpg",
    )
    assert cache.requested == [poster, backdrop]


@pytest.mark.parametrize("media_id", ["tmdb:208627|S01E03", "TMDB:208627|s1e3", "tmdb:208627|group:merged-tmdb-208627"])
async def test_episode_suffixed_id_is_always_looked_up_as_tv(media_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fetch(monkeypatch, {("tv", "208627"): _meta("怪奇物语", year=2016)})

    infos = await gme.resolve_group_media_infos([media_id])

    assert calls == [("tv", "208627")]
    assert infos[media_id].matched is True
    assert infos[media_id].kind == "tv"
    assert infos[media_id].title == "怪奇物语"


async def test_bare_id_tries_movie_first_then_falls_back_to_tv(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fetch(monkeypatch, {("tv", "1399"): _meta("权力的游戏", year=2011)})

    infos = await gme.resolve_group_media_infos(["tmdb:1399"])

    assert calls == [("movie", "1399"), ("tv", "1399")]
    assert infos["tmdb:1399"].kind == "tv"
    assert infos["tmdb:1399"].title == "权力的游戏"


async def test_bare_id_stops_after_movie_hit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fetch(monkeypatch, {("movie", "42"): _meta("电影"), ("tv", "42"): _meta("同号剧集")})

    infos = await gme.resolve_group_media_infos(["tmdb:42"])

    assert calls == [("movie", "42")]
    assert infos["tmdb:42"].kind == "movie"
    assert infos["tmdb:42"].title == "电影"


@pytest.mark.parametrize("media_id", ["", "   ", "code:SSIS-123", "imdb:tt0111161", "tmdb:", "tmdb:abc", "tmdb:12abc", "garbage"])
async def test_non_tmdb_ids_are_unmatched_without_query(media_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(*args: Any) -> TmdbMeta | None:
        raise AssertionError("非 TMDB media_id 不应查询 TMDB")

    monkeypatch.setattr(gme, "_fetch_tmdb_meta", _fetch)

    infos = await gme.resolve_group_media_infos([media_id])

    assert infos == {media_id: _UNMATCHED}


@pytest.mark.parametrize("api_key", [None, "", "   "])
async def test_missing_tmdb_key_degrades_whole_batch_without_query_or_cache(api_key: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(*args: Any) -> TmdbMeta | None:
        raise AssertionError("未配置 TMDB key 时不应查询 TMDB")

    monkeypatch.setattr(gme, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY=api_key))
    monkeypatch.setattr(gme, "_fetch_tmdb_meta", _fetch)

    infos = await gme.resolve_group_media_infos(["tmdb:1", "tmdb:2|S01E01"])

    assert infos == {"tmdb:1": _UNMATCHED, "tmdb:2|S01E01": _UNMATCHED}

    # 补配 key 后立即生效：未配置期间的降级结果不能进缓存。
    monkeypatch.setattr(gme, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY="test-key"))
    calls = _install_fetch(monkeypatch, {("movie", "1"): _meta("补配后命中")})

    infos = await gme.resolve_group_media_infos(["tmdb:1"])

    assert calls == [("movie", "1")]
    assert infos["tmdb:1"].title == "补配后命中"


async def test_single_id_failure_only_degrades_that_item_and_logs_it(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(media_type: str, tmdb_id: str) -> TmdbMeta | None:
        if tmdb_id == "2":
            raise RuntimeError("tmdb down")
        return _meta(f"片{tmdb_id}")

    monkeypatch.setattr(gme, "_fetch_tmdb_meta", _fetch)
    records: list[logging.LogRecord] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Collect(level=logging.WARNING)
    module_logger = logging.getLogger(gme.__name__)
    module_logger.addHandler(handler)
    try:
        infos = await gme.resolve_group_media_infos(["tmdb:1", "tmdb:2", "tmdb:3"])
    finally:
        module_logger.removeHandler(handler)

    assert infos["tmdb:1"].title == "片1"
    assert infos["tmdb:3"].title == "片3"
    assert infos["tmdb:2"] == _UNMATCHED
    warnings = [record for record in records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "tmdb:2" in warnings[0].getMessage()
    assert warnings[0].exc_info is not None


async def test_cache_keeps_hits_for_24h_and_misses_for_1h(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 1000.0}
    monkeypatch.setattr(ttl_cache_module, "time", SimpleNamespace(monotonic=lambda: clock["now"]))
    calls = _install_fetch(monkeypatch, {("movie", "1"): _meta("命中")})
    ids = ["tmdb:1", "tmdb:404"]

    await gme.resolve_group_media_infos(ids)
    assert sorted(calls) == [("movie", "1"), ("movie", "404"), ("tv", "404")]

    calls.clear()
    clock["now"] += 30 * 60
    await gme.resolve_group_media_infos(ids)
    assert calls == []

    clock["now"] += 31 * 60  # 距首次 61 分钟：未命中过期，命中仍在
    await gme.resolve_group_media_infos(ids)
    assert sorted(calls) == [("movie", "404"), ("tv", "404")]

    calls.clear()
    clock["now"] += 24 * 3600  # 命中也过期
    await gme.resolve_group_media_infos(ids)
    assert sorted(calls) == [("movie", "1"), ("movie", "404"), ("tv", "404")]


async def test_concurrent_tmdb_lookups_are_capped_at_four(monkeypatch: pytest.MonkeyPatch) -> None:
    state = {"in_flight": 0, "peak": 0}

    async def _fetch(media_type: str, tmdb_id: str) -> TmdbMeta | None:
        state["in_flight"] += 1
        state["peak"] = max(state["peak"], state["in_flight"])
        await asyncio.sleep(0.01)
        state["in_flight"] -= 1
        return _meta(f"片{tmdb_id}")

    monkeypatch.setattr(gme, "_fetch_tmdb_meta", _fetch)

    infos = await gme.resolve_group_media_infos([f"tmdb:{index}" for index in range(1, 13)])

    assert len(infos) == 12
    assert state["peak"] == 4


async def test_episodes_of_one_show_share_one_lookup_and_map_back_to_every_requested_id(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_fetch(monkeypatch, {("tv", "208627"): _meta("怪奇物语")})
    ids = ["tmdb:208627|S01E01", "tmdb:208627|S01E02", " tmdb:208627|S02E01 ", "code:ABC-001"]

    infos = await gme.resolve_group_media_infos(ids)

    assert calls == [("tv", "208627")]
    assert set(infos) == set(ids)
    assert all(infos[media_id].title == "怪奇物语" for media_id in ids[:3])
    assert infos["code:ABC-001"] == _UNMATCHED


async def test_warm_miss_falls_back_to_tmdb_image_url(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    _install_fetch(monkeypatch, {("movie", "7"): _meta("无本地图", poster=poster, backdrop=None)})
    cache = _FakePosterCache()  # cache_remote_url 一律返回 None（下载失败）

    info = (await gme.resolve_group_media_infos(["tmdb:7"], poster_cache=cache))["tmdb:7"]

    assert info.poster_url == poster
    assert info.backdrop_url is None
    assert cache.requested == [poster]


async def test_without_poster_cache_returns_tmdb_image_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    _install_fetch(monkeypatch, {("movie", "8"): _meta("直出图床", poster=poster)})

    info = (await gme.resolve_group_media_infos(["tmdb:8"], poster_cache=None))["tmdb:8"]

    assert info.poster_url == poster


async def test_zero_vote_average_is_reported_as_no_rating(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fetch(monkeypatch, {("movie", "9"): _meta("新片无人评分", score=0.0)})

    info = (await gme.resolve_group_media_infos(["tmdb:9"]))["tmdb:9"]

    assert info.matched is True
    assert info.rating is None
