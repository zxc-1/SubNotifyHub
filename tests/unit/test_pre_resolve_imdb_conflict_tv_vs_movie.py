# -*- coding: utf-8 -*-
from __future__ import annotations

import pytest


class _MovieCand:
    def __init__(self) -> None:
        self.tmdb_id = 568773
        self.media_type = "movie"
        self.title = "两腿之间的魔鬼"
        self.year = 2019
        self.vote_count = 100
        self.extra = {"title": self.title, "vote_count": self.vote_count}


class _FakeMatcher:
    def detect_tv_hint(self, s: str) -> bool:
        return "S01" in (s or "") or "E" in (s or "")

    def extract_tmdb_id_from_text(self, s: str):
        # not used in these tests
        return None

    def extract_imdb_id_from_text(self, s: str):
        # simple extractor
        import re

        m = re.search(r"(tt\d{7,8})", s or "")
        return m.group(1) if m else None

    def score_candidate_meta(self, q_title: str, q_year, cand):
        # Return a stable, non-zero score
        return (0.55, 0.60, {})


@pytest.mark.asyncio
async def test_pre_resolve_tvish_imdb_movie_conflict_does_not_lock(monkeypatch) -> None:
    """tvish=True + S01E08 + IMDb/find returns movie => MUST NOT inject seed / MUST NOT early return."""

    import application.usecases.share_resolver.gateways as gw
    import application.usecases.share_resolver.pre_resolve as pr

    calls = {"find": 0}

    async def _fake_find(*_a, **_k):
        calls["find"] += 1
        return [_MovieCand()]

    # Patch tmdb matcher + external id gateway
    monkeypatch.setattr(pr, "tmdb", lambda: _FakeMatcher())
    monkeypatch.setattr(gw, "tmdb_find_by_external_id_safe", _fake_find)

    # Ensure external-id find is enabled for this test
    import ports.settings_provider as sp

    class _S:
        TMDB_ENABLE_EXTERNAL_ID_FIND = True

    monkeypatch.setattr(sp, "get_settings", lambda: _S())

    # Short-circuit caches to miss
    async def _miss_title(*_a, **_k):
        return (None, None, None)

    async def _miss_series(*_a, **_k):
        return None

    async def _miss_weak(*_a, **_k):
        return None

    monkeypatch.setattr(pr, "_resolve_from_title_cache", _miss_title)
    monkeypatch.setattr(pr, "_resolve_from_series_cache", _miss_series)
    monkeypatch.setattr(pr, "_resolve_from_weak_cache", _miss_weak)

    trace: list[str] = []
    res = await pr.pre_resolve_from_names_and_caches(
        q_title="除恶",
        q_year=2026,
        season_hint_eff=1,
        tvish=True,
        vc_reliable=False,
        video_count=8,
        hints2=["除恶 S01E08"],
        filename="除恶.S01E08.1080p.mkv",
        hint_name="",
        # Explicit imdb marker ensures single-source acceptance
        share_title="除恶 imdb:tt10851276",
        dir_path=["除恶", "Season 1"],
        cached_weak=None,
        decision_trace=trace,
    )

    assert calls["find"] == 1
    assert res.get("picked") is None
    # conflict policy => do not inject imdb seed
    assert res.get("seed_candidates") == []
    assert any("imdb_find_conflict_tv_vs_movie" in x for x in trace)


@pytest.mark.asyncio
async def test_pre_resolve_does_not_extract_imdb_from_dir_path_or_hints2(monkeypatch) -> None:
    """IMDb ID only appears in dir_path/hints2 => should NOT be extracted (trusted sources only)."""

    import application.usecases.share_resolver.gateways as gw
    import application.usecases.share_resolver.pre_resolve as pr

    calls = {"find": 0}

    async def _fake_find(*_a, **_k):
        calls["find"] += 1
        return [_MovieCand()]

    monkeypatch.setattr(pr, "tmdb", lambda: _FakeMatcher())
    monkeypatch.setattr(gw, "tmdb_find_by_external_id_safe", _fake_find)

    import ports.settings_provider as sp

    class _S:
        TMDB_ENABLE_EXTERNAL_ID_FIND = True

    monkeypatch.setattr(sp, "get_settings", lambda: _S())

    async def _miss_title(*_a, **_k):
        return (None, None, None)

    async def _miss_series(*_a, **_k):
        return None

    async def _miss_weak(*_a, **_k):
        return None

    monkeypatch.setattr(pr, "_resolve_from_title_cache", _miss_title)
    monkeypatch.setattr(pr, "_resolve_from_series_cache", _miss_series)
    monkeypatch.setattr(pr, "_resolve_from_weak_cache", _miss_weak)

    trace: list[str] = []
    res = await pr.pre_resolve_from_names_and_caches(
        q_title="除恶",
        q_year=2026,
        season_hint_eff=1,
        tvish=True,
        vc_reliable=False,
        video_count=8,
        hints2=["hint tt10851276"],
        filename="除恶.S01E08.1080p.mkv",
        hint_name="",
        # Trusted sources DO NOT contain imdb
        share_title="除恶 S01E08",
        # imdb_id only in dir_path
        dir_path=["something", "tt10851276"],
        cached_weak=None,
        decision_trace=trace,
    )

    assert res.get("picked") is None
    assert res.get("seed_candidates") == []
    assert calls["find"] == 0


@pytest.mark.asyncio
async def test_pre_resolve_treats_false_string_external_id_find_as_disabled(monkeypatch) -> None:
    import application.usecases.share_resolver.pre_resolve as pr
    import ports.settings_provider as sp

    calls = {"seed": 0}

    class _S:
        TMDB_ENABLE_EXTERNAL_ID_FIND = "false"

    async def _miss_title(*_a, **_k):
        return (None, None, None)

    async def _miss_series(*_a, **_k):
        return None

    async def _miss_weak(*_a, **_k):
        return None

    async def _seed(*_a, **_k):
        calls["seed"] += 1
        return {"tmdb_id": 1}

    monkeypatch.setattr(sp, "get_settings", lambda: _S())
    monkeypatch.setattr(pr, "tmdb", lambda: _FakeMatcher())
    monkeypatch.setattr(pr, "_resolve_from_title_cache", _miss_title)
    monkeypatch.setattr(pr, "_resolve_from_series_cache", _miss_series)
    monkeypatch.setattr(pr, "_resolve_from_weak_cache", _miss_weak)
    monkeypatch.setattr(pr, "_maybe_seed_imdb_id", _seed)

    res = await pr.pre_resolve_from_names_and_caches(
        q_title="除恶",
        q_year=2026,
        season_hint_eff=1,
        tvish=True,
        vc_reliable=False,
        video_count=8,
        hints2=["除恶 S01E08"],
        filename="除恶.S01E08.1080p.mkv",
        hint_name="",
        share_title="除恶 imdb:tt10851276",
        dir_path=["除恶", "Season 1"],
        cached_weak=None,
        decision_trace=[],
    )

    assert calls["seed"] == 0
    assert res.get("seed_candidates") == []
