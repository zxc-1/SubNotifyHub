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
