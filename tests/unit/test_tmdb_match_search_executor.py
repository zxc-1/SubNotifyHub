from __future__ import annotations

from types import SimpleNamespace

from domain.tmdb_match.types import Candidate
from integrations.tmdb_match import search_executor


def test_safe_early_stop_ok_respects_false_string_setting(monkeypatch) -> None:
    monkeypatch.setattr(
        search_executor,
        "get_settings",
        lambda: SimpleNamespace(TMDB_SAFE_EARLY_STOP="false"),
    )

    best = Candidate(tmdb_id=1, media_type="movie", title="Demo", year=2024)
    merged = {1: (best, 0.99, "demo")}

    assert search_executor.safe_early_stop_ok(merged, "Demo", 2024) is False
