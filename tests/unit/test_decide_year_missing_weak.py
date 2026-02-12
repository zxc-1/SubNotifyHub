import asyncio

import pytest

from application.usecases.share_resolver import decide as decide_mod


def test_decide_marks_weak_when_query_year_present_but_auto_year_missing(monkeypatch):
    async def _fake_detail(*args, **kwargs):
        return None

    monkeypatch.setattr(decide_mod, "tmdb_detail_safe", _fake_detail)

    cands_all = [
        {
            "tmdb_id": 1,
            "media_type": "tv",
            "title": "Some Show",  # no (YYYY) in title
            "year": None,
            "score": 0.96,        # allows autopick despite missing year (super high conf)
            "coverage": 0.90,
        },
        {
            "tmdb_id": 2,
            "media_type": "tv",
            "title": "Other",
            "year": 2023,
            "score": 0.70,
            "coverage": 0.20,
        },
    ]

    async def run_test():
        return await decide_mod.decide_best_candidate(
            cands_all=cands_all,
            q_title="Some Show",
            q_year=2023,
            used_title="Some Show",
            used_year=2023,
            used_mt="tv",
            used_season=1,
            force_mt="tv",
            has_main_hint=True,
            selected_hints_count=1,
        )

    res = asyncio.run(run_test())

    assert res["ok_pick"] is True
    assert res["auto_strength"] == "weak"
