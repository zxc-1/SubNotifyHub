import os
from types import SimpleNamespace

import pytest

from settings.runtime import reload_settings, set_settings


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    """Ensure settings cache/env do not leak across tests."""
    set_settings(None)
    yield
    set_settings(None)
    os.environ.pop("TMDB_BACKDROP_FROM_IMAGES_ENABLED", None)


def test_tmdb_backdrop_fallback_from_images_enabled():
    os.environ["TMDB_BACKDROP_FROM_IMAGES_ENABLED"] = "1"
    reload_settings()

    from notifier.metadata.tmdb_client import _to_tmdb_meta

    raw = {
        "id": 123,
        "title": "Example",
        "original_title": "Example",
        "overview": "...",
        "release_date": "2024-01-01",
        "poster_path": "/p.jpg",
        "backdrop_path": None,
        "external_ids": {"imdb_id": "tt0000001"},
        "images": {
            "backdrops": [
                {"file_path": "/b_low.jpg", "vote_count": 1, "vote_average": 1.0, "width": 1280},
                {"file_path": "/b.jpg", "vote_count": 10, "vote_average": 5.0, "width": 1920},
            ]
        },
    }

    meta = _to_tmdb_meta(raw, "movie")
    assert meta.backdrop_url is not None
    assert meta.backdrop_url.endswith("/w500/b.jpg")


def test_tmdb_backdrop_fallback_from_images_disabled():
    os.environ["TMDB_BACKDROP_FROM_IMAGES_ENABLED"] = "0"
    reload_settings()

    from notifier.metadata.tmdb_client import _to_tmdb_meta

    raw = {
        "id": 123,
        "title": "Example",
        "release_date": "2024-01-01",
        "poster_path": "/p.jpg",
        "backdrop_path": None,
        "images": {"backdrops": [{"file_path": "/b.jpg", "vote_count": 10, "vote_average": 5.0, "width": 1920}]},
    }

    meta = _to_tmdb_meta(raw, "movie")
    assert meta.backdrop_url is None


def test_tmdb_backdrop_fallback_from_images_disabled_string_false(monkeypatch):
    import notifier.metadata.tmdb_client as tmdb_client

    monkeypatch.setattr(
        tmdb_client,
        "get_settings",
        lambda: SimpleNamespace(TMDB_BACKDROP_FROM_IMAGES_ENABLED="false"),
    )
    raw = {
        "id": 123,
        "title": "Example",
        "release_date": "2024-01-01",
        "poster_path": "/p.jpg",
        "backdrop_path": None,
        "images": {"backdrops": [{"file_path": "/b.jpg", "vote_count": 10, "vote_average": 5.0, "width": 1920}]},
    }

    meta = tmdb_client._to_tmdb_meta(raw, "movie")

    assert meta.backdrop_url is None


def test_tmdb_meta_ignores_invalid_release_date_year() -> None:
    from notifier.metadata.tmdb_client import _to_tmdb_meta

    raw = {
        "id": 456,
        "title": "Invalid Date",
        "release_date": "????-bad",
        "poster_path": None,
        "backdrop_path": None,
    }

    meta = _to_tmdb_meta(raw, "movie")

    assert meta.year is None
    assert meta.release_date is None
