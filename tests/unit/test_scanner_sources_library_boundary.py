from __future__ import annotations

import importlib


def test_emby_library_path_match_requires_directory_boundary() -> None:
    module = importlib.import_module("services.dedup.services.scanner_sources")

    assert module._path_matches_library(
        "/mnt/media/Movies/Film.mkv",
        ["/mnt/media/Movies"],
        None,
    )
    assert not module._path_matches_library(
        "/mnt/media/Movies2/Film.mkv",
        ["/mnt/media/Movies"],
        None,
    )
