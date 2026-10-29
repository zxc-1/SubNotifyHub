"""group_media_enrichment 单测：重复组 media_id → 片名 / 年份 / 海报的懒加载反查。

TMDB 取详情与 poster_cache 全部 mock，只验证本模块的编排：media_id 解析与类型判定、列表反查键的剧集提示、
movie→tv 兜底顺序、命中 24h / 未命中 1h 缓存、并发上限 4、单项失败隔离、未配置 key 整批降级、
图片走懒加载端点且每次加载都重新暖图（缓存文件被淘汰后不会 404）。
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


async def test_movie_id_resolves_to_tmdb_meta_with_remote_image_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    # 缓存里只存 TMDB 图床 URL：本地 /poster_cache/ URL 会随缓存淘汰失效，不能跟着片名缓存 24h。
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    backdrop = "https://image.tmdb.org/t/p/w500/b.jpg"
    calls = _install_fetch(monkeypatch, {("movie", "693134"): _meta("沙丘2", year=2024, score=8.2, poster=poster, backdrop=backdrop)})

    infos = await gme.resolve_group_media_infos(["tmdb:693134"])

    assert calls == [("movie", "693134")]
    assert infos["tmdb:693134"] == gme.DedupMediaInfo(
        matched=True,
        kind="movie",
        title="沙丘2",
        year=2024,
        rating=8.2,
        poster_url=poster,
        backdrop_url=backdrop,
    )


@pytest.mark.parametrize(
    "media_id",
    ["tmdb:208627|S01E03", "TMDB:208627|s1e3", "tmdb:208627|group:merged-tmdb-208627", "tmdb:208627|tv", "TMDB:208627|TV"],
)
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


async def test_tv_hint_never_shows_the_same_numbered_movie(monkeypatch: pytest.MonkeyPatch) -> None:
    # 剧集组 media_id 不带集号后缀时，列表反查键会带 |tv；同号电影存在也不能被选中。
    calls = _install_fetch(monkeypatch, {("movie", "94029"): _meta("同号电影"), ("tv", "94029"): _meta("庆余年", year=2019)})

    infos = await gme.resolve_group_media_infos(["tmdb:94029|tv"])

    assert calls == [("tv", "94029")]
    assert infos["tmdb:94029|tv"].kind == "tv"
    assert infos["tmdb:94029|tv"].title == "庆余年"


@pytest.mark.parametrize(
    ("media_id", "media_type", "paths", "expected"),
    [
        # 集号写成「第01集」、没有 SxxExx：只能从季目录 / 中文集号认出是剧集
        ("tmdb:94029", "movie", ["/tv/庆余年 (2019) {tmdb-94029}/Season 1/庆余年 第01集.mkv"], "tmdb:94029|tv"),
        ("tmdb:94029", "movie", ["/tv/庆余年/第一季/01.mkv"], "tmdb:94029|tv"),
        ("tmdb:94029", "movie", ["/tv/庆余年/S01/01.mkv"], "tmdb:94029|tv"),
        ("tmdb:94029", "movie", ["/media/庆余年/庆余年 第01集.mkv"], "tmdb:94029|tv"),
        ("tmdb:94029", "movie", ["/media/庆余年/庆余年.EP01.1080p.mkv"], "tmdb:94029|tv"),
        # MediaHelp 代理 URL：真实文件名在 fileName= 里，且被百分号编码（S01%20E02 骗过了按原样匹配的扫描器）
        ("tmdb:1399", "movie", ["https://mh.example.de/shareVideoPlayUrl?shareCode=x&fileName=GoT%20S01%20E02.mkv"], "tmdb:1399|tv"),
        ("tmdb:1399", "movie", ["https://mh.example.de/p?fileName=%E5%BA%86%E4%BD%99%E5%B9%B4%20%E7%AC%AC01%E9%9B%86.mkv"], "tmdb:1399|tv"),
        # 扫描结果已标成剧集
        ("tmdb:1399", "tv", [], "tmdb:1399|tv"),
        ("TMDB:1399", "series", [], "TMDB:1399|tv"),
        (" tmdb:1399 ", "tv", [], "tmdb:1399|tv"),
        # 电影：不带提示，照旧先按 movie 查
        ("tmdb:693134", "movie", ["/movies/沙丘2 (2024) {tmdb-693134}/Dune.Part.Two.2024.2160p.REMUX.mkv"], "tmdb:693134"),
        ("tmdb:13", "movie", ["/movies/Season of the Witch (2011)/Season.of.the.Witch.2011.1080p.mkv"], "tmdb:13"),
        ("tmdb:14", "movie", ["/movies/Series 7 The Contenders (2001)/Series.7.2001.mkv"], "tmdb:14"),
        ("tmdb:15", "movie", ["/movies/Mission.Impossible.2023.2160p.DDP5.1.Atmos.H.265-FLUX.mkv"], "tmdb:15"),
        # 已带剧集后缀 / 非 TMDB / 空：原样返回或不反查
        ("tmdb:208627|S01E03", "tv", ["/tv/Show/Season 1/Show.S01E03.mkv"], "tmdb:208627|S01E03"),
        ("tmdb:208627|group:g-1", "tv", [], "tmdb:208627|group:g-1"),
        ("code:SSIS-123", "adult", ["/av/SSIS-123/第01集.mp4"], "code:SSIS-123"),
        ("", "movie", ["/tv/Show/Season 1/01.mkv"], None),
        (None, "movie", [], None),
        ("   ", "tv", [], None),
    ],
)
async def test_media_lookup_id_adds_tv_hint_from_scan_type_and_path_structure(
    media_id: str | None, media_type: str, paths: list[str], expected: str | None
) -> None:
    assert gme.media_lookup_id(media_id, media_type=media_type, paths=paths) == expected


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


async def test_payload_points_images_at_lazy_endpoint_and_shares_one_url_per_show(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    backdrop = "https://image.tmdb.org/t/p/w500/b.jpg"
    _install_fetch(monkeypatch, {("movie", "693134"): _meta("沙丘2", poster=poster, backdrop=backdrop), ("tv", "208627"): _meta("怪奇物语", poster=poster)})
    ids = ["tmdb:693134", "tmdb:208627|S01E01", "tmdb:208627|S01E02", "tmdb:208627|tv", "code:ABC-001"]

    payload = gme.media_info_payload(await gme.resolve_group_media_infos(ids), api_prefix="/admin/api/dedup")

    image = "/admin/api/dedup/groups/media/image"
    assert payload["tmdb:693134"]["poster_url"] == f"{image}?media_id=tmdb%3A693134&variant=poster"
    assert payload["tmdb:693134"]["backdrop_url"] == f"{image}?media_id=tmdb%3A693134&variant=backdrop"
    # 同一部剧的各集共用一个图片 URL（浏览器只拉一次），且都按剧集查
    show_poster = f"{image}?media_id=tmdb%3A208627%7Ctv&variant=poster"
    assert {payload[media_id]["poster_url"] for media_id in ids[1:4]} == {show_poster}
    assert payload["tmdb:208627|S01E01"]["backdrop_url"] is None  # TMDB 没有背景图就不给 URL
    assert payload["code:ABC-001"] == dict.fromkeys(("kind", "title", "year", "rating", "poster_url", "backdrop_url")) | {"matched": False}
    assert payload["tmdb:693134"]["title"] == "沙丘2"


async def test_image_rewarms_on_every_request_so_evicted_cache_files_come_back(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    calls = _install_fetch(monkeypatch, {("movie", "7"): _meta("片", poster=poster)})
    cache = _FakePosterCache({poster: "/poster_cache/p.jpg?v=1"})

    first = await gme.resolve_media_image("tmdb:7", "poster", poster_cache=cache)
    cache._mapping[poster] = "/poster_cache/p.jpg?v=2"  # 文件被淘汰后重新下载，mtime 变了
    second = await gme.resolve_media_image("tmdb:7", "poster", poster_cache=cache)

    assert (first, second) == ("/poster_cache/p.jpg?v=1", "/poster_cache/p.jpg?v=2")
    assert cache.requested == [poster, poster]
    assert calls == [("movie", "7")]  # TMDB 详情仍走 24h 缓存，只查一次


async def test_image_reuses_metadata_cached_by_list_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    backdrop = "https://image.tmdb.org/t/p/w500/b.jpg"
    calls = _install_fetch(monkeypatch, {("tv", "208627"): _meta("怪奇物语", backdrop=backdrop)})
    await gme.resolve_group_media_infos(["tmdb:208627|S01E03"])

    url = await gme.resolve_media_image("tmdb:208627|tv", "backdrop", poster_cache=_FakePosterCache({backdrop: "/poster_cache/b.jpg"}))

    assert url == "/poster_cache/b.jpg"
    assert calls == [("tv", "208627")]


async def test_image_falls_back_to_tmdb_url_when_warm_misses_or_cache_is_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    _install_fetch(monkeypatch, {("movie", "8"): _meta("直出图床", poster=poster)})

    assert await gme.resolve_media_image("tmdb:8", "poster", poster_cache=_FakePosterCache()) == poster  # 下载失败
    assert await gme.resolve_media_image("tmdb:8", "poster", poster_cache=None) == poster


async def test_image_warm_error_falls_back_to_tmdb_url_and_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = "https://image.tmdb.org/t/p/w500/p.jpg"
    _install_fetch(monkeypatch, {("movie", "9"): _meta("片", poster=poster)})

    class _BrokenCache:
        async def cache_remote_url(self, url: str) -> str | None:
            raise OSError("disk full")

    records: list[logging.LogRecord] = []

    class _Collect(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = _Collect(level=logging.WARNING)
    module_logger = logging.getLogger(gme.__name__)
    module_logger.addHandler(handler)
    try:
        url = await gme.resolve_media_image("tmdb:9", "poster", poster_cache=_BrokenCache())
    finally:
        module_logger.removeHandler(handler)

    assert url == poster
    assert len(records) == 1
    assert "tmdb:9" in records[0].getMessage()


@pytest.mark.parametrize(("media_id", "variant"), [("tmdb:404", "poster"), ("tmdb:10", "backdrop"), ("code:SSIS-123", "poster"), ("", "poster")])
async def test_image_is_none_without_tmdb_image(media_id: str, variant: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fetch(monkeypatch, {("movie", "10"): _meta("只有海报", poster="https://image.tmdb.org/t/p/w500/p.jpg", backdrop=None)})
    cache = _FakePosterCache()

    assert await gme.resolve_media_image(media_id, variant, poster_cache=cache) is None
    assert cache.requested == []


async def test_image_without_tmdb_key_does_not_query(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _fetch(*args: Any) -> TmdbMeta | None:
        raise AssertionError("未配置 TMDB key 时不应查询 TMDB")

    monkeypatch.setattr(gme, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY=""))
    monkeypatch.setattr(gme, "_fetch_tmdb_meta", _fetch)

    assert await gme.resolve_media_image("tmdb:1", "poster", poster_cache=_FakePosterCache()) is None


async def test_image_rejects_unknown_variant() -> None:
    with pytest.raises(ValueError):
        await gme.resolve_media_image("tmdb:1", "thumb", poster_cache=None)


async def test_zero_vote_average_is_reported_as_no_rating(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fetch(monkeypatch, {("movie", "9"): _meta("新片无人评分", score=0.0)})

    info = (await gme.resolve_group_media_infos(["tmdb:9"]))["tmdb:9"]

    assert info.matched is True
    assert info.rating is None
