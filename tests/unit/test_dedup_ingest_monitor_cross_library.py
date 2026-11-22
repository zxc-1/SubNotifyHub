"""同一部剧放在两个媒体库里（例如「剧集」和「4K 剧集」）时，Emby 给每个库各建一个剧集条目、SeriesId 不同。

新入库的一集要和另一个库里的同一集比：按剧集 Id 取剧集的 TMDB / TVDB ID，按它找出别的库里的同一部剧，
再查同季同集，结果在本地核对。只 mock 外部边界：Emby HTTP 与 Telegram 发送（夹具复用基线测试模块）。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import pytest

from services.dedup.services import ingest_library_lookup as lookup
from tests.unit import test_dedup_ingest_monitor_library_baseline as _baseline
from tests.unit.test_dedup_ingest_monitor_library_baseline import _emby_episode, _FakeEmby, _warnings

emby = _baseline.emby
production_monitor = _baseline.production_monitor
telegram_sent = _baseline.telegram_sent
_fresh_warn_throttle = _baseline._fresh_warn_throttle

HD_SERIES = "series-hd"
UHD_SERIES = "series-4k"
HD_PATH = "/media/tv/Game of Thrones (2011)/Season 01/S01E01.1080p.mkv"
UHD_PATH = "/media/tv4k/Game of Thrones (2011)/Season 01/S01E01.2160p.mkv"


def _series(series_id: str, *, tmdb: Optional[str] = "1399", tvdb: Optional[str] = None, display_order: Optional[str] = None) -> dict[str, Any]:
    provider_ids = {key: value for key, value in (("Tmdb", tmdb), ("Tvdb", tvdb)) if value}
    item: dict[str, Any] = {"Id": series_id, "Name": "权力的游戏", "Type": "Series", "ProviderIds": provider_ids}
    if display_order is not None:
        item["DisplayOrder"] = display_order
    return item


def _event(item_id: str, path: str, series_id: str, *, episode: int = 1) -> dict[str, Any]:
    return {
        "Event": "library.new",
        "Item": {
            "Id": item_id,
            "Name": f"第 {episode} 集",
            "Type": "Episode",
            "Path": path,
            "Size": 3 * 1024**3,
            "SeriesId": series_id,
            "ParentIndexNumber": 1,
            "IndexNumber": episode,
            "ProviderIds": {},
        },
    }


def _series_searches(fake: _FakeEmby) -> list[dict[str, Any]]:
    return [call for call in fake.listing_calls() if call["params"].get("IncludeItemTypes") == "Series"]


def _two_libraries(fake: _FakeEmby, *, hd_series: Optional[dict[str, Any]] = None, hd_episode: int = 1) -> None:
    fake.items = [
        _series(UHD_SERIES),
        hd_series or _series(HD_SERIES),
        _emby_episode("hd-e1", HD_PATH, series_id=HD_SERIES, episode=hd_episode),
        _emby_episode("uhd-e1", UHD_PATH, series_id=UHD_SERIES, episode=1),
    ]


@pytest.mark.asyncio
async def test_episode_is_compared_with_the_same_episode_in_another_library(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    monitor = await production_monitor()
    _two_libraries(emby)

    match = await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES))

    assert match is not None
    assert match.existing_file.path == HD_PATH
    searches = _series_searches(emby)
    assert len(searches) == 1
    assert searches[0]["params"]["AnyProviderIdEquals"] == "tmdb.1399"
    assert searches[0]["params"]["Recursive"] == "true"
    # 本库一季 + 别的库一季，各查一次
    assert [call["url"].rsplit("/", 2)[-2] for call in emby.season_calls()] == [UHD_SERIES, HD_SERIES]
    assert len(telegram_sent) == 1


@pytest.mark.asyncio
async def test_different_episode_in_the_other_library_is_not_a_duplicate(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    _two_libraries(emby, hd_episode=2)

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "other_series",
    [
        _series(HD_SERIES, tmdb="9999"),
        _series(HD_SERIES, display_order="absolute"),
        {**_series(HD_SERIES), "Type": "BoxSet"},
    ],
    ids=["other-tmdb", "other-display-order", "not-a-series"],
)
async def test_other_library_entries_that_are_not_the_same_series_are_ignored(production_monitor: Any, emby: _FakeEmby, other_series: dict[str, Any]) -> None:
    # 服务端不认 AnyProviderIdEquals 时会返回全部剧集：本地核对 ID；季集编排方式不同（播出 / DVD / 绝对集数）时同一个 S01E01 不是同一集。
    monitor = await production_monitor()
    _two_libraries(emby, hd_series=other_series)

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is None


@pytest.mark.asyncio
async def test_aired_order_written_out_matches_the_default(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    _two_libraries(emby, hd_series=_series(HD_SERIES, display_order="Aired"))

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is not None


@pytest.mark.asyncio
async def test_series_without_tmdb_uses_tvdb_and_without_any_id_skips_the_search(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [
        _series(UHD_SERIES, tmdb=None, tvdb="121361"),
        _series(HD_SERIES, tmdb=None, tvdb="121361"),
        _emby_episode("hd-e1", HD_PATH, series_id=HD_SERIES),
        _emby_episode("uhd-e1", UHD_PATH, series_id=UHD_SERIES),
    ]

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is not None
    assert _series_searches(emby)[0]["params"]["AnyProviderIdEquals"] == "tvdb.121361"

    emby.calls.clear()
    emby.items[0] = _series(UHD_SERIES, tmdb=None)
    lookup.reset_lookup_breaker()
    other = "/media/tv4k/Game of Thrones (2011)/Season 01/S01E02.2160p.mkv"
    emby.items.append(_emby_episode("uhd-e2", other, series_id=UHD_SERIES, episode=2))
    await monitor.on_media_added(_event("uhd-e2", other, UHD_SERIES, episode=2))
    assert _series_searches(emby) == []


@pytest.mark.asyncio
async def test_sibling_series_are_looked_up_once_per_series_for_a_season_import(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    _two_libraries(emby)
    for episode in range(2, 6):
        path = f"/media/tv4k/Game of Thrones (2011)/Season 01/S01E{episode:02d}.2160p.mkv"
        emby.items.append(_emby_episode(f"uhd-e{episode}", path, series_id=UHD_SERIES, episode=episode))

    for episode in range(1, 6):
        path = UHD_PATH if episode == 1 else f"/media/tv4k/Game of Thrones (2011)/Season 01/S01E{episode:02d}.2160p.mkv"
        await monitor.on_media_added(_event(f"uhd-e{episode}", path, UHD_SERIES, episode=episode))

    assert len(_series_searches(emby)) == 1
    assert [call["params"]["Ids"] for call in emby.series_lookups()] == [UHD_SERIES]
    assert emby.detail_calls() == []


@pytest.mark.asyncio
async def test_cached_siblings_expire(production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch) -> None:
    now = [1000.0]
    monkeypatch.setattr(lookup, "_monotonic", lambda: now[0])
    monitor = await production_monitor()
    _two_libraries(emby)

    await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES))
    now[0] += lookup.SIBLING_SERIES_CACHE_SECONDS
    await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES))

    assert len(_series_searches(emby)) == 2


@pytest.mark.asyncio
async def test_failed_sibling_search_still_compares_within_the_same_library(
    production_monitor: Any, emby: _FakeEmby, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monitor = await production_monitor()
    old_uhd = "/media/tv4k/Game of Thrones (2011)/Season 01/S01E01.2160p.WEB-DL.mkv"
    emby.items = [_series(UHD_SERIES), _emby_episode("uhd-old", old_uhd, series_id=UHD_SERIES), _emby_episode("uhd-e1", UHD_PATH, series_id=UHD_SERIES)]
    original_get = emby.get

    async def _series_search_fails(url: str, *, params: dict[str, Any], timeout: float) -> Any:
        if params.get("IncludeItemTypes") == "Series":
            emby.calls.append({"url": url, "params": dict(params), "timeout": timeout})
            return _baseline._Resp({"error": "boom"}, 502)
        return await original_get(url, params=params, timeout=timeout)

    monkeypatch.setattr(emby, "get", _series_search_fails)
    caplog.set_level(logging.WARNING)

    match = await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES))

    assert match is not None and match.existing_file.path == old_uhd
    records = _warnings(caplog, "别的媒体库")
    assert len(records) == 1
    assert "建议：" in records[0].getMessage()


@pytest.mark.asyncio
async def test_truncated_series_search_is_not_trusted_and_not_repeated(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    # 服务端不认过滤、返回了全库剧集的第一页：别的库里同一部剧可能在后面几页，查不全就不比，也不每集重复去查。
    monitor = await production_monitor()
    _two_libraries(emby)
    emby.items.extend(_series(f"filler-{index}", tmdb=str(index)) for index in range(lookup.MOVIE_LOOKUP_LIMIT))
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is None
    await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES))

    assert len(_series_searches(emby)) == 1
    assert len(_warnings(caplog, "别的媒体库")) == 1


@pytest.mark.asyncio
async def test_same_episode_of_an_unrelated_series_is_not_a_duplicate(production_monitor: Any, emby: _FakeEmby) -> None:
    # 别的库里的同一部剧还没有这一集；另一部无关的剧的 S01E01 不能凑数（分季接口返回了别的剧的单集时本地丢掉）。
    monitor = await production_monitor()
    emby.items = [
        _series(UHD_SERIES),
        _series(HD_SERIES),
        _series("series-other", tmdb="555"),
        _emby_episode("other-e1", "/media/tv/Other/S01E01.mkv", series_id="series-other"),
        _emby_episode("uhd-e1", UHD_PATH, series_id=UHD_SERIES),
    ]

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is None


@pytest.mark.asyncio
async def test_libraries_sharing_a_folder_do_not_report_a_file_as_its_own_duplicate(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [
        _series(UHD_SERIES),
        _series(HD_SERIES),
        _emby_episode("hd-e1", UHD_PATH, series_id=HD_SERIES),
        _emby_episode("uhd-e1", UHD_PATH, series_id=UHD_SERIES),
    ]

    assert await monitor.on_media_added(_event("uhd-e1", UHD_PATH, UHD_SERIES)) is None
    assert await monitor.get_logs() == []


@pytest.mark.asyncio
async def test_sibling_lookup_while_emby_queries_are_paused_does_not_warn_again(emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    import httpx

    from services.dedup.services.ingest_event_identity import EventIdentity

    emby.error = httpx.ConnectError("connection refused")
    for index in range(lookup.BREAKER_THRESHOLD):
        await lookup.fetch_emby_item(f"item-{index}")
    caplog.set_level(logging.WARNING)
    identity = EventIdentity(kind="episode", media_key=f"ep:{UHD_SERIES}:S01E01", series_id=UHD_SERIES, season=1, episode=1)

    assert await lookup._sibling_episode_versions(("http://emby.local:8096", "emby-key"), identity) == []
    assert _warnings(caplog, "别的媒体库") == []
