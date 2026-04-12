from __future__ import annotations

import pytest


class _PhaseCPayloadMatcher:
    def __init__(self) -> None:
        self.detail_calls = 0

    def parse_title_year_from_filename(self, name: str):
        return (str(name or ""), 2024, "movie")

    def score_candidate_meta(self, _query_title: str, _query_year: int | None, _candidate):
        return (0.99, 0.97, {})

    async def guess_tmdb_from_filename(self, _name: str, *, force_media_type=None, mode: str = "full"):
        return {
            "ok": True,
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "season": None,
            "candidates": [{"tmdb_id": 7, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.995, "coverage": 0.97}],
            "picked": {"tmdb_id": 7, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.995, "coverage": 0.97},
        }

    async def fetch_tmdb_detail(self, *_args, **_kwargs):
        self.detail_calls += 1
        return {"title": "Dune", "year": 2024, "media_type": "movie"}


@pytest.mark.asyncio
async def test_share_resolver_phase_c_contract_keeps_decision_name_auto_pick_and_used_match_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import application.usecases.share_resolver.tmdb_lookup_flow as lookup_flow

    fake = _PhaseCPayloadMatcher()
    monkeypatch.setattr(lookup_flow, "tmdb", lambda: fake)

    payload = await lookup_flow.build_candidate_sets_flow(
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

    assert {"decision_name", "auto_pick", "used_match_context"} <= set(payload)
    assert payload["decision_name"] == ""
    assert payload["auto_pick"] is False
    assert payload["used_match_context"] == {
        "used_title": "Dune",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": None,
    }
