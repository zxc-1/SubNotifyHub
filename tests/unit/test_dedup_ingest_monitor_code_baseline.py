"""只有番号、没有 TMDB ID 的电影也要和媒体库里现有的版本比：按番号搜 Emby，本地核对番号。

以前这类事件只和进程内记住的已知文件比：库里早就有、但入库监控没见过的那一份（部署前入库的、
重启前没记住的）比不到，漏判。只 mock 外部边界：Emby HTTP 与 Telegram 发送（夹具复用基线测试模块）。
"""

from __future__ import annotations

import logging
from typing import Any, Optional

import pytest

from tests.unit import test_dedup_ingest_monitor_library_baseline as _baseline
from tests.unit.test_dedup_ingest_monitor_library_baseline import GB, _emby_movie, _FakeEmby, _movie_event, _warnings

emby = _baseline.emby
production_monitor = _baseline.production_monitor
telegram_sent = _baseline.telegram_sent
_fresh_warn_throttle = _baseline._fresh_warn_throttle

LIB_PATH = "/media/av/SSIS-123/SSIS-123.mp4"
NEW_PATH = "/downloads/av/SSIS-123-C.mp4"


def _scraped_library_copy(item_id: str = "lib", path: str = LIB_PATH, *, name: str = "SSIS-123 某某某的作品", size: int = 4 * GB) -> dict[str, Any]:
    # 库里那一份早就刮削好了，可能有 TMDB 之类的 ID，片名也可能完全是标题。
    return {**_emby_movie(item_id, path, size=size), "Name": name, "ProviderIds": {"Tmdb": "999001"}}


def _code_item(item_id: str, path: str, *, name: Optional[str] = None, size: int = 6 * GB) -> dict[str, Any]:
    return {**_emby_movie(item_id, path, size=size), "Name": name or path.rsplit("/", 1)[-1].rsplit(".", 1)[0], "ProviderIds": {}}


def _code_event(item_id: str = "new", path: str = NEW_PATH, *, name: str = "SSIS-123-C", size: int = 6 * GB) -> dict[str, Any]:
    return _movie_event(item_id, path, tmdb=None, size=size, name=name)


def _search_calls(fake: _FakeEmby) -> list[dict[str, Any]]:
    return [call for call in fake.listing_calls() if "SearchTerm" in call["params"]]


@pytest.mark.asyncio
async def test_code_only_movie_is_compared_with_the_copy_already_in_the_library(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    monitor = await production_monitor()
    emby.search_items = [_scraped_library_copy(), _code_item("new", NEW_PATH)]

    match = await monitor.on_media_added(_code_event())

    assert match is not None
    assert match.existing_file.path == LIB_PATH
    assert match.new_file.media_id == "SSIS-123"
    calls = _search_calls(emby)
    assert len(calls) == 1
    assert calls[0]["params"]["SearchTerm"] == "SSIS-123"
    assert calls[0]["params"]["Recursive"] == "true"
    assert "AnyProviderIdEquals" not in calls[0]["params"]
    assert len(telegram_sent) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "library_copy",
    [
        _scraped_library_copy(name="某某某的作品", path="/media/av/SSIS-123/movie.mp4"),
        _scraped_library_copy(name="某某某的作品", path="/media/av/ssis123.mp4"),
        _scraped_library_copy(name="ssis-123 某某某", path="/media/av/abc/movie.mp4"),
    ],
    ids=["code-in-folder", "code-without-hyphen-in-file", "code-in-name-lowercase"],
)
async def test_library_copy_is_recognized_by_its_name_file_or_folder(production_monitor: Any, emby: _FakeEmby, library_copy: dict[str, Any]) -> None:
    monitor = await production_monitor()
    emby.search_items = [library_copy, _code_item("new", NEW_PATH)]

    match = await monitor.on_media_added(_code_event())

    assert match is not None
    assert match.existing_file.path == library_copy["Path"]


@pytest.mark.asyncio
async def test_search_hits_with_a_different_code_are_not_duplicates(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    # Emby 的搜索是模糊的：SSIS-1234、SSIS-12、别的系列都可能被搜出来，本地核对后丢掉。
    monitor = await production_monitor()
    emby.search_items = [
        _scraped_library_copy("a", "/media/av/SSIS-1234/SSIS-1234.mp4", name="SSIS-1234"),
        _scraped_library_copy("b", "/media/av/SSIS-12/SSIS-012.mp4", name="SSIS-012"),
        _scraped_library_copy("c", "/media/av/SSNI-123/SSNI-123.mp4", name="SSNI-123"),
        _code_item("new", NEW_PATH),
    ]

    assert await monitor.on_media_added(_code_event()) is None

    assert await monitor.get_logs() == []
    assert telegram_sent == []


@pytest.mark.asyncio
async def test_untrusted_search_result_falls_back_to_known_files(production_monitor: Any, emby: _FakeEmby) -> None:
    # 结果里没有新文件自己（Emby 还没把它编进搜索索引）：不当基线，退回记住的已知文件，不误报也不丢已知文件。
    monitor = await production_monitor()
    emby.search_items = [_scraped_library_copy()]

    assert await monitor.on_media_added(_code_event()) is None
    second = await monitor.on_media_added(_code_event("new-2", "/downloads/av/SSIS-123-4K.mp4", name="SSIS-123-4K"))

    assert second is not None
    assert second.existing_file.path == NEW_PATH


@pytest.mark.asyncio
async def test_truncated_search_result_is_not_used_as_the_baseline(production_monitor: Any, emby: _FakeEmby, telegram_sent: list[str]) -> None:
    from services.dedup.services import ingest_library_lookup

    monitor = await production_monitor()
    filler = [_code_item(f"x{index}", f"/media/other/OTHER-{index:03d}.mp4") for index in range(ingest_library_lookup.MOVIE_LOOKUP_LIMIT)]
    emby.search_items = [_code_item("new", NEW_PATH), _scraped_library_copy(), *filler]

    assert await monitor.on_media_added(_code_event()) is None

    assert telegram_sent == []


@pytest.mark.asyncio
async def test_failed_code_search_falls_back_with_advice(production_monitor: Any, emby: _FakeEmby, caplog: pytest.LogCaptureFixture) -> None:
    monitor = await production_monitor()
    emby.status_code = 500
    caplog.set_level(logging.WARNING)

    assert await monitor.on_media_added(_code_event()) is None
    second = await monitor.on_media_added(_code_event("new-2", "/downloads/av/SSIS-123-4K.mp4", name="SSIS-123-4K"))

    assert second is not None and second.existing_file.path == NEW_PATH
    records = _warnings(caplog, "查询 Emby 现有版本失败")
    assert records and "建议：" in records[0].getMessage()


@pytest.mark.asyncio
async def test_movie_with_tmdb_id_still_queries_by_tmdb_first(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    emby.items = [_emby_movie("old", "/m/Inception.720p.mkv"), _emby_movie("new", "/m/Inception.2160p.mkv", size=60 * GB)]

    match = await monitor.on_media_added(_movie_event("new", "/m/Inception.2160p.mkv", size=60 * GB))

    assert match is not None
    assert emby.listing_calls()[0]["params"]["AnyProviderIdEquals"] == "tmdb.27205"


@pytest.mark.asyncio
@pytest.mark.parametrize(("library_name", "same"), [("SSIS-0123", True), ("ssis123", True), ("SSIS-1230", False), ("SSIS-12", False)])
async def test_code_comparison_ignores_separators_and_leading_zeros(production_monitor: Any, emby: _FakeEmby, library_name: str, same: bool) -> None:
    monitor = await production_monitor()
    emby.search_items = [_scraped_library_copy(path=f"/media/av/{library_name}.mp4", name=library_name), _code_item("new", NEW_PATH)]

    match = await monitor.on_media_added(_code_event())

    assert (match is not None) is same


@pytest.mark.asyncio
async def test_episodes_with_the_same_code_are_not_movie_versions(production_monitor: Any, emby: _FakeEmby) -> None:
    monitor = await production_monitor()
    episode = {**_scraped_library_copy(), "Type": "Episode"}
    emby.search_items = [episode, _code_item("new", NEW_PATH)]

    assert await monitor.on_media_added(_code_event()) is None


@pytest.mark.parametrize(
    ("left", "right", "same"),
    [
        ("ssis-0123", "SSIS-123", True),
        ("SSIS123", "ssis-123", True),
        ("123456-123", "12345-6123", False),
        ("FC2-PPV-1234567", "fc2-ppv-1234567", True),
    ],
)
def test_code_key(left: str, right: str, same: bool) -> None:
    from services.dedup.services.ingest_event_identity import code_key

    assert (code_key(left) == code_key(right)) is same
