from __future__ import annotations

from pathlib import Path

import pytest


class _ShortCircuitMatcher:
    def __init__(self, *, locked: bool) -> None:
        self.locked = locked
        self.detail_calls = 0

    def parse_title_year_from_filename(self, name: str):
        return ("Dune", 2024, "movie")

    def score_candidate_meta(self, _query_title: str, _query_year: int | None, _candidate):
        return (0.99, 0.97, {})

    async def guess_tmdb_from_filename(self, _name: str, *, force_media_type=None, mode: str = "full"):
        if self.locked:
            return {
                "ok": True,
                "locked": True,
                "locked_tmdb_id": 7,
                "lock_reason": "external_id_find",
                "lock_external_id": "tt7",
                "lock_provider": "imdb",
                "title": "Dune",
                "year": 2024,
                "media_type": "movie",
                "season": None,
                "candidates": [{"tmdb_id": 7, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.999, "_locked": True}],
                "picked": {"tmdb_id": 7, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.999, "_locked": True},
            }
        return {
            "ok": True,
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "season": None,
            "candidates": [{"tmdb_id": 7, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.995, "coverage": 0.97}],
        }

    async def fetch_tmdb_detail(self, *_args, **_kwargs):
        self.detail_calls += 1
        return {"title": "Dune", "year": 2024, "media_type": "movie"}


def test_tmdb_lookup_parts_no_longer_keeps_stage_a_and_stage_b_owner() -> None:
    source = Path("application/usecases/share_resolver/tmdb_lookup_parts.py").read_text(encoding="utf-8")

    assert "async def _run_stage_a" not in source
    assert "async def _run_stage_b" not in source


@pytest.mark.asyncio
@pytest.mark.parametrize("locked", [True, False])
async def test_tmdb_lookup_short_circuit_paths_do_not_spend_detail_budget(monkeypatch: pytest.MonkeyPatch, locked: bool) -> None:
    import application.usecases.share_resolver.tmdb_lookup as lookup_mod

    fake = _ShortCircuitMatcher(locked=locked)
    monkeypatch.setattr(lookup_mod, "tmdb", lambda: fake)

    result = await lookup_mod.build_candidate_sets(
        hints_main=["Dune (2024)"],
        hints_msg=[],
        hints_extra=[],
        hints2=["Dune (2024)"],
        q_title="Dune",
        q_year=2024,
        force_mt="movie",
        season_hint_eff=None,
        episode_set=None,
        cached_fp_tid=7,
        seed_candidates=None,
    )

    assert fake.detail_calls == 0
    if locked:
        assert result["locked"] is True
        assert result["lock_stage"] == "stage_a"
    else:
        assert result["skip_stage_b_reason"] == "full_high_conf_unique"
