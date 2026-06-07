# -*- coding: utf-8 -*-
from __future__ import annotations

import pytest


class _FakeTmdbMatcher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str | None]] = []

    def parse_title_year_from_filename(self, name: str):
        return ("Cow", 2009, None)

    async def guess_tmdb_from_filename(self, name: str, *, force_media_type=None, mode: str = "full"):
        self.calls.append((str(name or ""), str(mode or ""), str(force_media_type) if force_media_type is not None else None))
        # Not returning locked=True on purpose to ensure we reach merge + force_mt filtering.
        return {
            "ok": True,
            "title": "Cow",
            "year": 2009,
            "media_type": "tv",
            "season": None,
            "candidates": [
                {"tmdb_id": 5929, "title": "斗牛，要不要", "year": 2010, "media_type": "tv", "score": 0.80},
                # Simulate an authoritative candidate still present in pool.
                {"tmdb_id": 558582, "title": "斗牛", "year": 2009, "media_type": "movie", "score": 0.90, "_locked": True},
            ],
            "picked": None,
        }


@pytest.mark.asyncio
async def test_force_mt_keeps_locked_candidate_even_when_forced_pool_exists(monkeypatch) -> None:
    import application.usecases.share_resolver.tmdb_lookup as tl

    fake = _FakeTmdbMatcher()
    monkeypatch.setattr(tl, "tmdb", lambda: fake)

    res = await tl.build_candidate_sets(
        hints_main=["Cow (2009)", "斗牛 (2009)"],
        hints_msg=["🎥 斗牛 (2009)\n📢 频道：@Lsp115"],
        hints_extra=[],
        hints2=["Cow (2009)", "斗牛 (2009)"],
        q_title="Cow",
        q_year=2009,
        force_mt="tv",
        season_hint_eff=None,
        episode_set=None,
        cached_fp_tid=None,
        seed_candidates=None,
    )

    cands = list(res.get("cands_all") or [])
    tids = {int(c.get("tmdb_id") or 0) for c in cands if isinstance(c, dict)}
    assert 5929 in tids
    # The safety belt: keep locked candidate even when force_mt pool is non-empty.
    assert 558582 in tids


def test_force_mt_keeps_locked_candidate_with_same_tmdb_id_but_different_media_type() -> None:
    from application.usecases.share_resolver.tmdb_lookup_parts import _apply_force_media_type_pool

    forced_tv = {"tmdb_id": 42, "title": "Same ID TV", "media_type": "tv", "score": 0.8}
    locked_movie = {"tmdb_id": 42, "title": "Same ID Movie", "media_type": "movie", "score": 0.9, "_locked": True}

    result = _apply_force_media_type_pool([forced_tv, locked_movie], "tv")

    assert result == [forced_tv, locked_movie]
