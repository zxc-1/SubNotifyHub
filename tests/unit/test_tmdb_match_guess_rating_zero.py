from types import SimpleNamespace

import pytest

from integrations.tmdb_match import tmdb_match_guess


@pytest.mark.asyncio
async def test_try_external_id_match_preserves_zero_rating(monkeypatch) -> None:
    monkeypatch.setattr(
        tmdb_match_guess,
        "get_settings",
        lambda: SimpleNamespace(TMDB_ENABLE_EXTERNAL_ID_FIND=True),
    )
    monkeypatch.setattr(tmdb_match_guess, "extract_imdb_id_from_text", lambda _filename: "tt1234567")

    candidate = SimpleNamespace(
        tmdb_id=123,
        media_type="movie",
        title="Zero Rated",
        year=2024,
        extra={"title": "Zero Rated", "vote_average": 0, "vote_count": 0},
    )

    async def _fake_find_by_external_id(*_args, **_kwargs):
        return [candidate]

    monkeypatch.setattr(tmdb_match_guess, "find_by_external_id", _fake_find_by_external_id)

    result = await tmdb_match_guess._try_external_id_match("Movie.tt1234567.mkv")

    assert result is not None
    assert result["candidates"][0]["rating"] == 0.0
    assert result["picked"]["rating"] == 0.0
