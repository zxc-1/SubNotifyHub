from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from services.dedup.models.media import MediaFile
from services.dedup.services import scanner_grouping


class _Scorer:
    def score(self, media_file: MediaFile) -> tuple[float, dict[str, float]]:
        return (float(media_file.size), {"size": float(media_file.size)})

    def recommend_keep(self, group: Any) -> MediaFile:
        return max(group.files, key=lambda media_file: media_file.size)


class _TaskStore:
    def __init__(self) -> None:
        self.progress_calls: list[tuple[str, dict[str, Any]]] = []

    async def update_task(self, task_id: str, **kwargs: Any) -> None:
        self.progress_calls.append((task_id, kwargs))

    async def get_task(self, task_id: str) -> None:
        return None


def _scanner() -> SimpleNamespace:
    return SimpleNamespace(_quality_scorer=_Scorer(), _task_store=_TaskStore())


def _movie(file_id: str, name: str, *, size: int = 100) -> MediaFile:
    return MediaFile(
        file_id=file_id,
        path=f"/movies/{name}",
        name=name,
        size=size,
        sha1=None,
        media_id=None,
    )


@pytest.mark.asyncio
async def test_group_duplicates_groups_remaining_files_by_similarity_name() -> None:
    files = [
        _movie("a", "Demo.Movie.1080p.BluRay.x264.mkv", size=100),
        _movie("b", "Demo.Movie.720p.WEB-DL.x265.mkv", size=50),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-1",
        files=files,
        options=SimpleNamespace(),
    )

    assert len(groups) == 1
    group = groups[0]
    assert group.match_type == "similarity"
    assert group.is_exact_duplicate is False
    assert {media_file.file_id for media_file in group.files} == {"a", "b"}
    assert group.recommended_file_id == "a"


@pytest.mark.asyncio
async def test_group_duplicates_does_not_group_distinct_years_or_episodes() -> None:
    files = [
        _movie("movie-2020", "Demo.Movie.2020.1080p.mkv"),
        _movie("movie-2021", "Demo.Movie.2021.1080p.mkv"),
        _movie("episode-1", "Demo.Show.S01E01.1080p.mkv"),
        _movie("episode-2", "Demo.Show.S01E02.1080p.mkv"),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-2",
        files=files,
        options=SimpleNamespace(),
    )

    assert groups == []


@pytest.mark.asyncio
async def test_group_duplicates_marks_episode_quality_variants_as_tv() -> None:
    files = [
        _movie("episode-hd", "Demo.Show.S01E02.1080p.mkv", size=100),
        _movie("episode-sd", "Demo.Show.S01E02.720p.mkv", size=50),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-tv",
        files=files,
        options=SimpleNamespace(),
    )

    assert len(groups) == 1
    assert groups[0].media_type == "tv"


@pytest.mark.asyncio
async def test_group_duplicates_does_not_group_codec_only_matches() -> None:
    files = [
        _movie("alpha", "Alpha.1080p.x264.mkv"),
        _movie("beta", "Beta.1080p.x264.mkv"),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-3",
        files=files,
        options=SimpleNamespace(),
    )

    assert groups == []


def _mediahelp(file_id: str, share_code: str, cloud_file_id: str, file_name: str, *, size: int = 100) -> MediaFile:
    """构造 Emby MediaHelp 代理条目：path/name 都是分享代理 URL，真实文件名藏在 fileName= 查询参数里。"""
    from urllib.parse import quote

    url = f"https://mh.example.de/shareVideoPlayUrl?shareCode={share_code}&fileId={cloud_file_id}&fileName={quote(file_name)}"
    return MediaFile(
        file_id=file_id,
        path=url,
        name=url.rsplit("/", 1)[-1],
        size=size,
        sha1=None,
        media_id=None,
    )


@pytest.mark.asyncio
async def test_group_duplicates_groups_mediahelp_proxy_urls_by_decoded_filename() -> None:
    """Emby 路径是 MediaHelp 代理 URL 时，相似度归一化必须先解码 fileName=，
    否则每条 URL 因唯一 shareCode/fileId 而各自成组，永远凑不成重复组（44792 文件 -> 0 组）。"""
    files = [
        _mediahelp("a", "swf3blu339i", "3276486235653889911", "变形金刚 (2007) 1080p.mkv", size=100),
        _mediahelp("b", "swf3mis339i", "3237993727961816394", "变形金刚 (2007) 720p.mkv", size=50),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-mh",
        files=files,
        options=SimpleNamespace(),
    )

    assert len(groups) == 1
    group = groups[0]
    assert group.match_type == "similarity"
    assert {media_file.file_id for media_file in group.files} == {"a", "b"}


@pytest.mark.asyncio
async def test_group_duplicates_does_not_group_distinct_mediahelp_episodes() -> None:
    """不同集数（S02E15 vs S06E24）解码后仍应保持区分，不能被误并成一组。"""
    files = [
        _mediahelp("ep15", "swf3blu339i", "3276486235653889911", "恋爱时代 (2015) - S02E15 - 第 15 集.mkv"),
        _mediahelp("ep24", "swf3blu339i", "3276486240141794844", "恋爱时代 (2015) - S06E24 - 第 24 集.mkv"),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-mh-ep",
        files=files,
        options=SimpleNamespace(),
    )

    assert groups == []


@pytest.mark.asyncio
async def test_group_duplicates_does_not_group_same_title_different_years() -> None:
    """同名不同年份是不同作品（翻拍/重映），不能被当成重复。
    归一化若把括号里的年份 `(1998)` 一并删掉，三部《悲惨世界》会被误并成一个假重复组，
    点清理会删掉不同的正片。"""
    files = [
        _mediahelp("m1958", "swf3blu339i", "3276486235653889911", "悲惨世界 (1958) - 2160p.iso"),
        _mediahelp("m1998", "swf3blu339i", "3276486240141794844", "悲惨世界 (1998).iso"),
        _mediahelp("m2012", "swf3blu339i", "3276486249876543210", "悲惨世界 (2012).iso"),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-years",
        files=files,
        options=SimpleNamespace(),
    )

    assert groups == []


@pytest.mark.asyncio
async def test_group_duplicates_groups_same_title_same_year_different_quality() -> None:
    """同名同年份、仅画质不同才是真重复，必须成组。"""
    files = [
        _mediahelp("a", "swf3blu339i", "3276486235653889911", "悲惨世界 (2012) - 2160p.mkv", size=200),
        _mediahelp("b", "swf3mis339i", "3237993727961816394", "悲惨世界 (2012) - 1080p.mkv", size=100),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-same-year",
        files=files,
        options=SimpleNamespace(),
    )

    assert len(groups) == 1
    assert {media_file.file_id for media_file in groups[0].files} == {"a", "b"}


@pytest.mark.asyncio
async def test_group_duplicates_merges_missing_year_into_unique_same_title_year_group() -> None:
    """无年份文件应兜底并入同名唯一年份组：`妮莫娜` 与 `妮莫娜 (2023)` 很可能是同片，
    应成组。仅当同名只有一个年份时才兜底，避免把无年份文件塞进多个年份中的任意一个。"""
    files = [
        _mediahelp("withyear", "swf3blu339i", "3276486235653889911", "怪物少女妮莫娜 (2023) - 1080p.mkv", size=200),
        _mediahelp("noyear", "swf3mis339i", "3237993727961816394", "怪物少女妮莫娜.mp4", size=100),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-fallback",
        files=files,
        options=SimpleNamespace(),
    )

    assert len(groups) == 1
    assert {media_file.file_id for media_file in groups[0].files} == {"withyear", "noyear"}


@pytest.mark.asyncio
async def test_group_duplicates_does_not_merge_missing_year_when_multiple_years_exist() -> None:
    """同名存在多个年份时，无年份文件无法判定归属，不得并入任意一个年份组。"""
    files = [
        _mediahelp("y1998", "swf3blu339i", "3276486235653889911", "悲惨世界 (1998).iso"),
        _mediahelp("y2012", "swf3mis339i", "3237993727961816394", "悲惨世界 (2012).iso"),
        _mediahelp("noyear", "swf3xxx339i", "3237993727961816395", "悲惨世界.iso"),
    ]

    groups = await scanner_grouping.group_duplicates(
        _scanner(),
        task_id="task-ambiguous",
        files=files,
        options=SimpleNamespace(),
    )

    assert groups == []
