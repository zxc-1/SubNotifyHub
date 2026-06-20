from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_build_payload_accepts_forward_style_season_aliases() -> None:
    from forward_bridge.subscription_api import build_payload

    payload = await build_payload(
        tmdbid="1396",
        name="Breaking Bad",
        type="movie",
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
