from __future__ import annotations

import pytest

from services.dedup.api import groups as groups_module
from services.dedup.models import DuplicateGroup, MediaFile
from services.dedup.services.strm_resolver import StrmMatch


def _group() -> DuplicateGroup:
    return DuplicateGroup(
        group_id="movie-1",
        media_title="缺少本地海报的电影",
        media_id="tmdb:12345",
        media_type="movie",
        files=[MediaFile(file_id="f1", path="https://media.invalid/play", name="movie", size=1)],
    )


def test_effective_media_type_detects_episode_from_existing_movie_group() -> None:
    group = _group()
    group.media_title = "梨泰院 Class (2020) - S01E16"

    assert groups_module._effective_media_type_for_group(group) == "tv"


@pytest.mark.asyncio
async def test_group_poster_falls_back_to_tmdb_when_local_poster_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(groups_module, "_strm_match_for_path", lambda _path: StrmMatch("/media/movie.strm"))

    async def _fetch(media_type: str, tmdb_id: str) -> str | None:
        assert media_type == "movie"
        assert tmdb_id == "12345"
        return "https://image.tmdb.org/t/p/w500/poster.jpg"

    monkeypatch.setattr(groups_module, "_fetch_tmdb_poster_url", _fetch, raising=False)

    result = await groups_module._poster_url_for_group(_group(), api_prefix="/admin/api/dedup")

    assert result == "https://image.tmdb.org/t/p/w500/poster.jpg"


@pytest.mark.asyncio
async def test_group_poster_keeps_local_poster_ahead_of_tmdb(monkeypatch) -> None:
    monkeypatch.setattr(
        groups_module,
        "_strm_match_for_path",
        lambda _path: StrmMatch("/media/movie.strm", "/media/poster.jpg"),
    )

    async def _unexpected_fetch(_media_type: str, _tmdb_id: str) -> str | None:
        raise AssertionError("local poster should win")

    monkeypatch.setattr(groups_module, "_fetch_tmdb_poster_url", _unexpected_fetch, raising=False)

    result = await groups_module._poster_url_for_group(_group(), api_prefix="/admin/api/dedup")

    assert result == "/admin/api/dedup/poster?path=%2Fmedia%2Fposter.jpg"
