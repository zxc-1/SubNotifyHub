"""入库监控对剧集 / 非文件条目的判重键。

剧集按「剧集 Id + 季号 + 集号」判重：同一部剧的不同集绝不能判成重复，同一集的两个版本要判成重复；
拿不到可靠季集信息的剧集宁可不判，也不从名字里猜番号。剧、季、合集这类文件夹条目不进判重。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from services.dedup.core.quality_scorer import QualityScorer
from services.dedup.models import MonitorConfig
from services.dedup.services.ingest_monitor import IngestMonitor

GB = 1024**3
SHOW_DIR = "/media/tv/Game of Thrones (2011)/Season 01"


def _episode_event(
    item_id: str,
    path: str,
    *,
    series_id: Optional[str] = "series-1399",
    season: Optional[int] = 1,
    episode: Optional[int] = 1,
    episode_end: Optional[int] = None,
    tmdb: Optional[str] = None,
    name: str = "Winter Is Coming",
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "Id": item_id,
        "Name": name,
        "Type": "Episode",
        "Path": path,
        "Size": 3 * GB,
        "SeriesName": "权力的游戏",
        "SeriesId": series_id,
        "SeasonId": f"{series_id}-season-{season}",
        "ParentIndexNumber": season,
        "IndexNumber": episode,
        "ProviderIds": {"Tmdb": tmdb} if tmdb else {},
    }
    if episode_end is not None:
        item["IndexNumberEnd"] = episode_end
    return {"Event": "library.new", "Item": {key: value for key, value in item.items() if value is not None}}


async def _monitor() -> IngestMonitor:
    monitor = IngestMonitor(scorer=QualityScorer())
    await monitor.update_config(MonitorConfig(enabled=True, strategy="notify"))
    return monitor


@pytest.mark.asyncio
async def test_different_episodes_of_same_series_are_not_duplicates_even_with_shared_tmdb_id() -> None:
    # 有的刮削器把整部剧的 TMDB ID 写进了每一集；拿它当键会把同一季的不同集判成重复。
    monitor = await _monitor()

    assert await monitor.on_media_added(_episode_event("ep-1", f"{SHOW_DIR}/S01E01.1080p.mkv", episode=1, tmdb="1399")) is None
    assert await monitor.on_media_added(_episode_event("ep-2", f"{SHOW_DIR}/S01E02.1080p.mkv", episode=2, tmdb="1399")) is None

    assert await monitor.get_logs() == []
    assert len(monitor._known_files) == 2


@pytest.mark.asyncio
async def test_same_episode_two_versions_is_duplicate_without_episode_tmdb_id() -> None:
    monitor = await _monitor()

    await monitor.on_media_added(_episode_event("ep-1-720", f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"))
    match = await monitor.on_media_added(_episode_event("ep-1-2160", f"{SHOW_DIR}/S01E01.2160p.BluRay.REMUX.HEVC.mkv"))

    assert match is not None
    assert match.existing_file.path == f"{SHOW_DIR}/S01E01.720p.WEB-DL.x264.mkv"
    assert match.new_score > match.existing_score
    assert len(await monitor.get_logs()) == 1


@pytest.mark.asyncio
async def test_same_episode_is_duplicate_when_only_one_version_has_episode_tmdb_id() -> None:
    # 两个版本元数据刮削进度不同：一个有单集 TMDB ID、一个还没有，仍是同一集。
    monitor = await _monitor()

    await monitor.on_media_added(_episode_event("ep-1-a", f"{SHOW_DIR}/S01E01.720p.mkv", tmdb="63056"))
    match = await monitor.on_media_added(_episode_event("ep-1-b", f"{SHOW_DIR}/S01E01.2160p.mkv"))

    assert match is not None
    assert len(await monitor.get_logs()) == 1


@pytest.mark.asyncio
async def test_same_season_episode_in_different_series_is_not_duplicate() -> None:
    monitor = await _monitor()

    await monitor.on_media_added(_episode_event("a-1", "/media/tv/Show A/S01E01.mkv", series_id="series-a", tmdb="1399"))
    await monitor.on_media_added(_episode_event("b-1", "/media/tv/Show B/S01E01.mkv", series_id="series-b", tmdb="1399"))

    assert await monitor.get_logs() == []


@pytest.mark.asyncio
async def test_episode_without_reliable_season_episode_numbers_is_skipped() -> None:
    # 没刮削好的剧集没有季集号；不能退回从名字里猜番号（EP001 会把两部剧的第一集配成一对）。
    monitor = await _monitor()

    await monitor.on_media_added(_episode_event("a-1", "/media/tv/ShowA/ShowA.EP001.1080p.mkv", episode=None, name="ShowA.EP001.1080p"))
    await monitor.on_media_added(_episode_event("b-1", "/media/tv/ShowB/ShowB.EP001.1080p.mkv", episode=None, name="ShowB.EP001.1080p"))
    await monitor.on_media_added(_episode_event("c-1", "/media/tv/ShowC/ShowC.EP001.mkv", series_id=None, name="ShowC.EP001"))

    assert await monitor.get_logs() == []
    assert monitor._known_files == {}


@pytest.mark.asyncio
async def test_multi_episode_file_is_not_duplicate_of_single_episode() -> None:
    monitor = await _monitor()

    await monitor.on_media_added(_episode_event("e1", f"{SHOW_DIR}/S01E01.mkv", episode=1, tmdb="1399"))
    await monitor.on_media_added(_episode_event("e1-2", f"{SHOW_DIR}/S01E01-E02.mkv", episode=1, episode_end=2, tmdb="1399"))

    assert await monitor.get_logs() == []


@pytest.mark.asyncio
async def test_specials_season_zero_is_a_valid_season() -> None:
    monitor = await _monitor()

    await monitor.on_media_added(_episode_event("sp-a", "/media/tv/Show/Specials/S00E01.720p.mkv", season=0, episode=1))
    match = await monitor.on_media_added(_episode_event("sp-b", "/media/tv/Show/Specials/S00E01.2160p.mkv", season=0, episode=1))

    assert match is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("item_type", ["Series", "Season", "BoxSet", "Folder", "Audio", "MusicAlbum"])
async def test_folder_and_non_video_items_are_not_tracked(item_type: str) -> None:
    # 新剧入库时 Emby 也会推 Series 本身：Path 是剧目录、Tmdb 是剧的 ID，和同号电影撞上就是误报。
    monitor = await _monitor()

    event = {
        "Event": "library.new",
        "Item": {"Id": "folder-1", "Name": "权力的游戏", "Type": item_type, "Path": "/media/tv/Game of Thrones (2011)", "ProviderIds": {"Tmdb": "1399"}},
    }
    movie = {
        "Event": "library.new",
        "Item": {"Id": "movie-1", "Name": "某电影", "Type": "Movie", "Path": "/media/movies/x.mkv", "Size": GB, "ProviderIds": {"Tmdb": "1399"}},
    }
    assert await monitor.on_media_added(event) is None
    assert await monitor.on_media_added(movie) is None

    assert await monitor.get_logs() == []
    assert [file.path for file in monitor._known_files.values()] == ["/media/movies/x.mkv"]


@pytest.mark.asyncio
async def test_flat_episode_payload_uses_series_season_episode_key() -> None:
    monitor = await _monitor()

    def _flat(item_id: str, path: str, episode: int) -> dict[str, Any]:
        return {
            "NotificationType": "ItemAdded",
            "ItemId": item_id,
            "ItemName": "第 1 集",
            "ItemType": "Episode",
            "ItemPath": path,
            "SeriesId": "series-flat",
            "ParentIndexNumber": 1,
            "IndexNumber": episode,
            "ProviderIds": {"Tmdb": "777"},
        }

    await monitor.on_media_added(_flat("f1", "/media/tv/Flat/S01E01.mkv", 1))
    await monitor.on_media_added(_flat("f2", "/media/tv/Flat/S01E02.mkv", 2))
    match = await monitor.on_media_added(_flat("f1b", "/media/tv/Flat/S01E01.2160p.mkv", 1))

    assert match is not None
    assert match.existing_file.path == "/media/tv/Flat/S01E01.mkv"
    assert len(await monitor.get_logs()) == 1
