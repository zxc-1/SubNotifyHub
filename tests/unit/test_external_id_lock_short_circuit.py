# -*- coding: utf-8 -*-
from __future__ import annotations

import pytest


class _FakeTmdbMatcher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    def parse_title_year_from_filename(self, name: str):
        # Return (title, year, season) for tmdb_lookup stage-B dedupe.
        return ("斗牛", 2009, None)

    async def guess_tmdb_from_filename(self, name: str, *, force_media_type=None, mode: str = "full"):
        self.calls.append((str(name or ""), str(mode or ""), str(force_media_type) if force_media_type is not None else None))
        if str(mode).startswith("f"):
            # Simulate /find lock hit
            return {
                "ok": True,
                "locked": True,
                "locked_tmdb_id": 558582,
                "lock_reason": "external_id_find",
                "lock_external_id": "tt9231040",
                "lock_provider": "imdb_suggest",
                "title": "斗牛",
                "year": 2009,
                "media_type": "movie",
                "season": None,
                "candidates": [{"tmdb_id": 558582, "title": "斗牛", "year": 2009, "media_type": "movie", "score": 0.999, "_locked": True}],
                "picked": {"tmdb_id": 558582, "title": "斗牛", "year": 2009, "media_type": "movie", "score": 0.999, "_locked": True},
            }
        # Should not be called if lock short-circuits correctly
        return {
            "ok": True,
            "title": "斗牛，要不要",
            "year": 2010,
            "media_type": "tv",
            "season": None,
            "candidates": [{"tmdb_id": 5929, "title": "斗牛，要不要", "year": 2010, "media_type": "tv", "score": 0.04}],
            "picked": None,
        }


@pytest.mark.asyncio
async def test_external_id_lock_short_circuits_stage_b(monkeypatch) -> None:
    import application.usecases.share_resolver.tmdb_lookup as tl

    fake = _FakeTmdbMatcher()
    monkeypatch.setattr(tl, "tmdb", lambda: fake)

    res = await tl.build_candidate_sets(
        hints_main=["Cow (2009)", "斗牛 (2009)"],
        hints_msg=["🎥 斗牛 (2009)"],
        hints_extra=[],
        hints2=["Cow (2009)", "斗牛 (2009)"],
        q_title="斗牛",
        q_year=2009,
        force_mt="tv",
        season_hint_eff=None,
        episode_set=None,
        cached_fp_tid=None,
        seed_candidates=None,
    )

    assert res.get("locked") is True
    assert int(res.get("locked_tmdb_id") or 0) == 558582
    assert res.get("used_mt") == "movie"
    # Only Stage-A should run
    assert len(fake.calls) == 1
    assert fake.calls[0][1].startswith("full")
