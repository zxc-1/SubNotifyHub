from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_build_payload_accepts_forward_style_season_aliases() -> None:
    from forward_bridge.subscription_api import build_payload

    payload = await build_payload(
        tmdbid="1396",
        name="Breaking Bad",
        type="tv",
        seasonNumber="S02",
    )

    assert payload.tmdbid == "1396"
    assert payload.name == "Breaking Bad"
    assert payload.type == "tv"
    assert payload.season == 2


@pytest.mark.asyncio
async def test_build_payload_keeps_default_type_when_tmdb_type_probe_fails(monkeypatch) -> None:
    from forward_bridge import subscription_api

    async def _fetch_raises(_tmdb_id: int, _media_type: str):
        raise RuntimeError("tmdb unavailable")

    monkeypatch.setattr(subscription_api, "fetch_tmdb_by_id", _fetch_raises)

    payload = await subscription_api.build_payload(
        tmdbid="1396",
        name="Breaking Bad",
        type="garbled",
    )

    assert payload.tmdbid == "1396"
    assert payload.name == "Breaking Bad"
    assert payload.type == "movie"
    assert payload.season is None


@pytest.mark.asyncio
async def test_explicit_movie_with_season_is_rejected() -> None:
    from forward_bridge.subscription_api import build_payload

    with pytest.raises(ValueError, match="movie.*season"):
        await build_payload(tmdbid="1396", name="Breaking Bad", type="movie", seasonNumber="S02")


@pytest.mark.asyncio
async def test_unknown_type_with_season_infers_tv_without_movie_id_probe(monkeypatch) -> None:
    from forward_bridge import subscription_api

    async def fetch(tmdb_id: int, media_type: str):
        return {"title": "A Different Movie"} if media_type == "movie" else None

    monkeypatch.setattr(subscription_api, "fetch_tmdb_by_id", fetch)
    payload = await subscription_api.build_payload(tmdbid="1396", name="Breaking Bad", season=2)
    assert payload.type == "tv"
    assert payload.season == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("media_type", ["movie", "tv"])
async def test_explicit_type_with_missing_title_cannot_switch_numeric_identity(monkeypatch, media_type: str) -> None:
    from forward_bridge import subscription_api

    async def fetch(tmdb_id: int, candidate_type: str):
        assert tmdb_id == 1396
        return None if candidate_type == media_type else {"title": "Other Work", "name": "Other Work"}

    monkeypatch.setattr(subscription_api, "fetch_tmdb_by_id", fetch)
    with pytest.raises(ValueError, match="title"):
        await subscription_api.build_payload(tmdbid="1396", type=media_type)
