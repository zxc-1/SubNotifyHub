from __future__ import annotations

import pytest


class _LockedStageAMatcher:
    def __init__(self) -> None:
        self.detail_calls = 0
        self.guess_calls: list[tuple[str, str, str | None]] = []

    def parse_title_year_from_filename(self, name: str):
        return (str(name or ""), 2024, None)

    def score_candidate_meta(self, _query_title: str, _query_year: int | None, _candidate):
        return (0.99, 0.96, {})

    async def guess_tmdb_from_filename(self, name: str, *, force_media_type=None, mode: str = "full"):
        self.guess_calls.append((str(name or ""), str(mode or ""), str(force_media_type) if force_media_type is not None else None))
        return {
            "ok": True,
            "locked": True,
            "locked_tmdb_id": 1001,
            "lock_reason": "external_id_find",
            "lock_external_id": "tt1001",
            "lock_provider": "imdb",
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "season": None,
            "candidates": [{"tmdb_id": 1001, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.999, "_locked": True}],
            "picked": {"tmdb_id": 1001, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.999, "_locked": True},
        }

    async def fetch_tmdb_detail(self, *_args, **_kwargs):
        self.detail_calls += 1
        return {"title": "Dune", "year": 2024, "media_type": "movie", "vote_count": 10, "rating": 8.0}


class _SeedAlreadyPresentMatcher:
    def __init__(self) -> None:
        self.detail_calls = 0
        self.guess_calls: list[tuple[str, str, str | None]] = []

    def parse_title_year_from_filename(self, name: str):
        return ("Dune", 2024, "movie")

    def score_candidate_meta(self, _query_title: str, _query_year: int | None, _candidate):
        return (0.99, 0.97, {})

    async def guess_tmdb_from_filename(self, name: str, *, force_media_type=None, mode: str = "full"):
        self.guess_calls.append((str(name or ""), str(mode or ""), str(force_media_type) if force_media_type is not None else None))
        return {
            "ok": True,
            "title": "Dune",
            "year": 2024,
            "media_type": "movie",
            "season": None,
            "candidates": [
                {
                    "tmdb_id": 7,
                    "title": "Dune",
                    "year": 2024,
                    "media_type": "movie",
                    "score": 0.995,
                    "coverage": 0.97,
                }
            ],
            "picked": {"tmdb_id": 7, "title": "Dune", "year": 2024, "media_type": "movie", "score": 0.995, "coverage": 0.97},
        }

    async def fetch_tmdb_detail(self, *_args, **_kwargs):
        self.detail_calls += 1
        return {"title": "Dune", "year": 2024, "media_type": "movie", "vote_count": 10, "rating": 8.0}


@pytest.mark.asyncio
async def test_tmdb_detail_is_not_called_when_stage_a_is_locked(monkeypatch: pytest.MonkeyPatch) -> None:
    import application.usecases.share_resolver.tmdb_lookup as lookup_mod

    fake = _LockedStageAMatcher()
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

    assert result["locked"] is True
    assert result["locked_tmdb_id"] == 1001
    assert result["decision_name"] == ""
    assert result["auto_pick"] is False
    assert result["used_match_context"] == {
        "used_title": "Dune",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": None,
    }
    assert fake.detail_calls == 0
    assert [mode for _hint, mode, _force in fake.guess_calls] == ["full"]


@pytest.mark.asyncio
async def test_tmdb_detail_is_not_called_when_cached_fp_candidate_is_already_present(monkeypatch: pytest.MonkeyPatch) -> None:
    import application.usecases.share_resolver.tmdb_lookup as lookup_mod

    fake = _SeedAlreadyPresentMatcher()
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
    assert result["skip_stage_b_reason"] == "full_high_conf_unique"
    assert result["cands_all"][0]["tmdb_id"] == 7
    assert result["decision_name"] == ""
    assert result["auto_pick"] is False
    assert result["used_match_context"] == {
        "used_title": "Dune",
        "used_year": 2024,
        "used_mt": "movie",
        "used_season": None,
    }
