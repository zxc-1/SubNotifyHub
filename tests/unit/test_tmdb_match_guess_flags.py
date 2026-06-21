from __future__ import annotations

from types import SimpleNamespace

import pytest

from integrations.tmdb_match import tmdb_match_guess


def test_apply_guessit_respects_false_string_setting(monkeypatch) -> None:
    monkeypatch.setattr(
        tmdb_match_guess,
        "get_settings",
        lambda: SimpleNamespace(TMDB_ENABLE_GUESSIT="false"),
    )

    called = {"value": False}

    def _fake_guessit_loader():
        called["value"] = True

        def _guessit(_filename: str):
            return {"title": "New Title", "year": 2024, "season": 2}

        return _guessit

    monkeypatch.setattr(tmdb_match_guess, "_ensure_guessit", _fake_guessit_loader)

    title, year, season = tmdb_match_guess._apply_guessit("Old.Title.2020.mkv", "Old Title", 2020, None)

    assert called["value"] is False
    assert (title, year, season) == ("Old Title", 2020, None)


@pytest.mark.asyncio
async def test_try_external_id_match_respects_false_string_setting(monkeypatch) -> None:
    monkeypatch.setattr(
        tmdb_match_guess,
        "get_settings",
        lambda: SimpleNamespace(TMDB_ENABLE_EXTERNAL_ID_FIND="false"),
    )
    monkeypatch.setattr(tmdb_match_guess, "extract_imdb_id_from_text", lambda _filename: "tt1234567")

    called = {"value": False}

    async def _fake_find_by_external_id(*_args, **_kwargs):
        called["value"] = True
        return []

    monkeypatch.setattr(tmdb_match_guess, "find_by_external_id", _fake_find_by_external_id)

    result = await tmdb_match_guess._try_external_id_match("Movie.tt1234567.mkv")

    assert result is None
    assert called["value"] is False
