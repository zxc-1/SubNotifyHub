""".strm 条目：Emby 的 MediaSources[].Path 是 strm 指向的远程播放地址（Emby 4.9.3 实测），条目的 Path 才是 .strm 文件。

入库事件里的路径是 .strm 文件；基线里的版本如果拿播放地址当路径，就永远对不上新文件，基线一次都不生效。
只 mock 外部边界：Emby HTTP（夹具复用基线测试模块）。
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.unit import test_dedup_ingest_monitor_library_baseline as _baseline
from tests.unit.test_dedup_ingest_monitor_library_baseline import GB, _FakeEmby

emby = _baseline.emby
production_monitor = _baseline.production_monitor
_fresh_warn_throttle = _baseline._fresh_warn_throttle

OWN = "/media/emby/电影/华语电影/大人物 (2019) [tmdbid=574894]/大人物.2019.1080p.mp4.strm"
SHARED = "/media/shareEmby/电影/华语电影/大人物 (2019) [tmdbid=574894]/大人物.2019.2160p.mp4.strm"


def _strm_movie(item_id: str, path: str, *, size: int = 8 * GB, sources: int = 1) -> dict[str, Any]:
    return {
        "Id": item_id,
        "Name": "大人物",
        "Type": "Movie",
        "Path": path,
        "ProviderIds": {"Tmdb": "574894"},
        "MediaSources": [
            {"Id": f"{item_id}-{index}", "Path": f"https://player.example/play?fileId={item_id}{index}", "Protocol": "Http", "IsRemote": True, "Size": size}
            for index in range(sources)
        ],
    }


def _strm_episode(item_id: str, path: str, series_id: str) -> dict[str, Any]:
    return {
        "Id": item_id,
        "Name": "第 1 集",
        "Type": "Episode",
        "Path": path,
        "SeriesId": series_id,
        "ParentIndexNumber": 1,
        "IndexNumber": 1,
        "ProviderIds": {},
        "MediaSources": [{"Id": f"src-{item_id}", "Path": f"https://player.example/play?fileId={item_id}", "Protocol": "Http", "Size": 2 * GB}],
    }


def _event(item: dict[str, Any]) -> dict[str, Any]:
    fields = {key: item[key] for key in ("Id", "Name", "Type", "Path", "ProviderIds", "SeriesId", "ParentIndexNumber", "IndexNumber") if key in item}
    return {"Event": "library.new", "Item": {**fields, "Size": 1024}}


@pytest.mark.asyncio
async def test_strm_movie_is_compared_with_the_strm_already_in_the_library(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_strm_movie("own", OWN), _strm_movie("shared", SHARED)]

    match = await monitor.on_media_added(_event(_strm_movie("shared", SHARED)))

    assert match is not None
    assert match.existing_file.path == OWN
    assert match.existing_file.size == 8 * GB


@pytest.mark.asyncio
async def test_strm_episode_is_compared_with_the_other_entry_of_the_same_series(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    own = "/media/emby/电视剧/布里杰顿家族 (2020)/Season 1/S01E01.strm"
    shared = "/media/shareEmby/电视剧/布里杰顿家族 (2020)/Season 1/S01E01.strm"
    emby.items = [
        {"Id": "s-own", "Type": "Series", "ProviderIds": {"Tmdb": "91239"}, "DisplayOrder": "Aired"},
        {"Id": "s-shared", "Type": "Series", "ProviderIds": {"Tmdb": "91239"}, "DisplayOrder": "Aired"},
        _strm_episode("e-own", own, "s-own"),
        _strm_episode("e-shared", shared, "s-shared"),
    ]

    match = await monitor.on_media_added(_event(_strm_episode("e-shared", shared, "s-shared")))

    assert match is not None
    assert match.existing_file.path == own


@pytest.mark.asyncio
async def test_bare_strm_event_is_completed_with_the_strm_path_not_the_play_url(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_strm_movie("own", OWN), _strm_movie("shared", SHARED)]

    match = await monitor.on_media_added({"Event": "library.new", "Item": {"Id": "shared", "Type": "Movie"}})

    assert match is not None
    assert match.new_file.path == SHARED
    assert match.existing_file.path == OWN


@pytest.mark.asyncio
async def test_strm_item_with_several_play_urls_counts_as_one_file(production_monitor: Any, emby: _FakeEmby) -> None:
    # 拿不到每个版本各自的 .strm 路径：只算条目本身一份，不会把同一个 .strm 判成自己的重复。
    monitor = await production_monitor()
    emby.items = [_strm_movie("shared", SHARED, sources=3)]

    assert await monitor.on_media_added(_event(_strm_movie("shared", SHARED))) is None
    assert await monitor.get_logs() == []


def test_completion_takes_the_strm_size_and_never_uses_the_play_url_as_path() -> None:
    from services.dedup.services.ingest_event_completion import merge_fetched_item

    fetched = _strm_movie("shared", SHARED, size=7 * GB)
    with_path = merge_fetched_item({"Event": "library.new", "Item": {"Id": "shared", "Type": "Movie"}}, fetched)
    assert (with_path["Item"]["Path"], with_path["Item"]["Size"]) == (SHARED, 7 * GB)

    no_path = merge_fetched_item({"Event": "library.new", "Item": {"Id": "shared", "Type": "Movie"}}, {**fetched, "Path": None})
    assert not no_path["Item"].get("Path")


@pytest.mark.parametrize(
    ("source", "item", "expected"),
    [
        ({"Path": "/m/a.mkv"}, {"Path": "/m/a.mkv"}, "/m/a.mkv"),
        ({"Path": "https://x/play?id=1"}, {"Path": "/m/a.strm"}, "/m/a.strm"),
        ({"Path": "smb://nas/m/a.mkv"}, {"Path": "/m/a.mkv"}, "/m/a.mkv"),
        ({"Path": "https://x/play"}, {"Path": "https://x/play"}, ""),
        ({}, {"Path": "/m/a.strm"}, "/m/a.strm"),
    ],
)
def test_source_path(source: dict[str, Any], item: dict[str, Any], expected: str) -> None:
    from services.dedup.services.ingest_event_identity import source_path

    assert source_path(source, item) == expected


def test_multi_version_strm_size_is_unknown_rather_than_guessed() -> None:
    from services.dedup.services.ingest_event_completion import merge_fetched_item

    fetched = {**_strm_movie("shared", SHARED, sources=2), "Size": None}
    merged = merge_fetched_item({"Event": "library.new", "Item": {"Id": "shared", "Type": "Movie"}}, fetched)

    assert merged["Item"]["Size"] == 0


def _sizeless(item: dict[str, Any]) -> dict[str, Any]:
    # 真实库里 .strm 电影 87%、单集 47% 没有大小（Emby 没提取远程媒体信息前不知道）
    return {**item, "MediaSources": [{**source, "Size": None} for source in item["MediaSources"]]}


@pytest.mark.asyncio
async def test_strm_without_size_in_emby_is_normal_and_not_warned(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from tests.unit.test_dedup_ingest_monitor_library_baseline import _warnings

    monitor = await production_monitor()
    emby.items = [_sizeless(_strm_movie("own", OWN)), _sizeless(_strm_movie("shared", SHARED))]
    event = _event(_strm_movie("shared", SHARED))
    del event["Item"]["Size"]
    caplog.set_level(logging.WARNING)

    match = await monitor.on_media_added(event)

    assert match is not None and match.new_file.size == 0
    assert _warnings(caplog, "没补全") == []


@pytest.mark.asyncio
async def test_strm_size_missing_because_emby_failed_is_still_warned(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from tests.unit.test_dedup_ingest_monitor_library_baseline import _warnings

    monitor = await production_monitor()
    emby.detail_status = 500
    event = _event(_strm_movie("shared", SHARED))
    del event["Item"]["Size"]
    caplog.set_level(logging.WARNING)

    await monitor.on_media_added(event)

    records = _warnings(caplog, "没补全")
    assert len(records) == 1 and "文件大小" in str(getattr(records[0], "kv", {}).get("缺少"))


def test_only_the_strm_size_is_exempt_from_the_reminder(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from core.logging import _throttle_map
    from services.dedup.services.ingest_event_completion import warn_incomplete_event
    from tests.unit.test_dedup_ingest_monitor_library_baseline import _warnings

    caplog.set_level(logging.WARNING)
    local = {"Event": "library.new", "Item": {"Id": "m", "Type": "Movie", "Path": "/m/Dune.2021.mkv", "ProviderIds": {"Tmdb": "1"}}}
    warn_incomplete_event(local, None, skipped=False)
    assert "文件大小" in str(getattr(_warnings(caplog, "没补全")[-1], "kv", {}).get("缺少"))

    _throttle_map.clear()
    caplog.clear()
    strm_without_ids = {"Event": "library.new", "Item": {"Id": "s", "Type": "Movie", "Path": SHARED}}
    warn_incomplete_event(strm_without_ids, None, skipped=False)
    missing = str(getattr(_warnings(caplog, "没补全")[-1], "kv", {}).get("缺少"))
    assert "ProviderIds" in missing or "TMDB" in missing
    assert "文件大小" not in missing
