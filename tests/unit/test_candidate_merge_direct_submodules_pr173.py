from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CANDIDATE_MERGE_PATH = ROOT / "application/usecases/share_resolver/candidate_merge.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale candidate_merge_parts::{name}")

    return _boom


def _raise_stale_async(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale candidate_merge_parts::{name}")

    return _boom


def _build_live_candidate_merge_parts(seen: list[str]) -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.candidate_merge_parts")

    def _mark(name: str, value):  # type: ignore[no-untyped-def]
        seen.append(name)
        return value

    module.merge_candidates = lambda **kwargs: _mark("merge_candidates", {"merged": tuple(kwargs["selected_hints"])})
    module.inject_seeds = lambda **kwargs: _mark("inject_seeds", f"seeds:{len(kwargs['seeds'])}")
    module.compute_top1_consensus = lambda **kwargs: _mark("compute_top1_consensus", {"main": (1, "movie")})
    module.attach_top1_support = lambda **kwargs: _mark("attach_top1_support", "attach-top1")
    module.apply_evidence_fusion = lambda **kwargs: _mark("apply_evidence_fusion", f"fusion:{kwargs['min_coverage']}")
    module.build_candidate_list = lambda **kwargs: _mark("build_candidate_list", [{"title": "live-list", "sort": kwargs["sort_by_fused"]}])
    module.merge_and_score = lambda **kwargs: _mark("merge_and_score", [{"title": "live-merge", "seed_count": len(kwargs.get("seeds") or [])}])
    module.apply_year_affinity_bias = lambda **kwargs: _mark("apply_year_affinity_bias", f"year:{kwargs['year_ref']}:{kwargs['strict_year']}")
    module.apply_title_cache_bias = lambda **kwargs: _mark("apply_title_cache_bias", f"cache:{kwargs['cached_fp_tid']}:{kwargs['bias']}")
    module.apply_sequel_penalty = lambda **kwargs: _mark("apply_sequel_penalty", f"sequel:{kwargs['query_title']}")
    module.sort_by_fused_score = lambda **kwargs: _mark("sort_by_fused_score", [{"title": "sorted", "size": len(kwargs["candidates"])}])
    module.apply_anime_bonus = lambda **kwargs: _mark("apply_anime_bonus", f"anime:{kwargs['query_title']}")

    async def _apply_alias_bonus(**kwargs):  # type: ignore[no-untyped-def]
        return _mark("apply_alias_bonus", f"alias:{kwargs['query_title']}")

    module.apply_alias_bonus = _apply_alias_bonus
    return module


def _build_stale_candidate_merge_parts() -> ModuleType:
    module = ModuleType("stale_candidate_merge_parts")
    module.merge_candidates = _raise_stale("merge_candidates")
    module.inject_seeds = _raise_stale("inject_seeds")
    module.compute_top1_consensus = _raise_stale("compute_top1_consensus")
    module.attach_top1_support = _raise_stale("attach_top1_support")
    module.apply_evidence_fusion = _raise_stale("apply_evidence_fusion")
    module.build_candidate_list = _raise_stale("build_candidate_list")
    module.merge_and_score = _raise_stale("merge_and_score")
    module.apply_year_affinity_bias = _raise_stale("apply_year_affinity_bias")
    module.apply_title_cache_bias = _raise_stale("apply_title_cache_bias")
    module.apply_sequel_penalty = _raise_stale("apply_sequel_penalty")
    module.sort_by_fused_score = _raise_stale("sort_by_fused_score")
    module.apply_anime_bonus = _raise_stale("apply_anime_bonus")
    module.apply_alias_bonus = _raise_stale_async("apply_alias_bonus")
    return module


def _load_candidate_merge_with_stale_package_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    share_resolver_pkg = _make_package("application.usecases.share_resolver")

    live_parts = _build_live_candidate_merge_parts(seen)
    stale_parts = _build_stale_candidate_merge_parts()

    module = ModuleType("application.usecases.share_resolver.candidate_merge")
    module.__file__ = str(CANDIDATE_MERGE_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": share_resolver_pkg,
        "application.usecases.share_resolver.candidate_merge_parts": live_parts,
        "application.usecases.share_resolver.candidate_merge": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    share_resolver_pkg.candidate_merge_parts = stale_parts

    exec(compile(CANDIDATE_MERGE_PATH.read_text(encoding="utf-8"), str(CANDIDATE_MERGE_PATH), "exec"), module.__dict__)
    return module, seen


def test_candidate_merge_sync_wrappers_use_direct_live_parts_submodule(monkeypatch) -> None:
    module, seen = _load_candidate_merge_with_stale_package_alias(monkeypatch)

    merged = module.merge_candidates({"Dune": {"results": []}}, ["Dune"], {"Dune": "main"})
    injected = module.inject_seeds({}, [{"tmdb_id": 1}, {"tmdb_id": 2}])
    top1 = module.compute_top1_consensus({"Dune": {"results": []}}, {"Dune": "main"})
    attached = module.attach_top1_support({}, {"Dune": (1, "movie")}, {"Dune": "main"})
    fused = module.apply_evidence_fusion({}, min_coverage=0.61)
    candidate_list = module.build_candidate_list({}, sort_by_fused=False)
    merged_scored = module.merge_and_score({}, ["Dune"], {"Dune": "main"}, [{"tmdb_id": 1}])
    year_bias = module.apply_year_affinity_bias([], 2024, strict_year=2025)
    cache_bias = module.apply_title_cache_bias([], 88, bias=0.12)
    sequel_penalty = module.apply_sequel_penalty([], "Dune", lambda *_args: 0.0)
    sorted_candidates = module.sort_by_fused_score([{"title": "A"}, {"title": "B"}])
    anime_bonus = module.apply_anime_bonus([], {"anime": True}, "Dune", lambda *_args: 0.0, lambda *_args: 1.0)

    assert merged == {"merged": ("Dune",)}
    assert injected == "seeds:2"
    assert top1 == {"main": (1, "movie")}
    assert attached == "attach-top1"
    assert fused == "fusion:0.61"
    assert candidate_list == [{"title": "live-list", "sort": False}]
    assert merged_scored == [{"title": "live-merge", "seed_count": 1}]
    assert year_bias == "year:2024:2025"
    assert cache_bias == "cache:88:0.12"
    assert sequel_penalty == "sequel:Dune"
    assert sorted_candidates == [{"title": "sorted", "size": 2}]
    assert anime_bonus == "anime:Dune"
    assert seen == [
        "merge_candidates",
        "inject_seeds",
        "compute_top1_consensus",
        "attach_top1_support",
        "apply_evidence_fusion",
        "build_candidate_list",
        "merge_and_score",
        "apply_year_affinity_bias",
        "apply_title_cache_bias",
        "apply_sequel_penalty",
        "sort_by_fused_score",
        "apply_anime_bonus",
    ]


def test_candidate_merge_async_wrapper_uses_direct_live_parts_submodule(monkeypatch) -> None:
    module, seen = _load_candidate_merge_with_stale_package_alias(monkeypatch)

    result = asyncio.run(
        module.apply_alias_bonus(
            [],
            {"alias": "沙丘"},
            "Dune",
            lambda *_args: 0.0,
            lambda *_args: 1.0,
        )
    )

    assert result == "alias:Dune"
    assert seen == ["apply_alias_bonus"]


def test_candidate_merge_source_uses_direct_parts_submodule_import() -> None:
    source = CANDIDATE_MERGE_PATH.read_text(encoding="utf-8")

    assert "from . import candidate_merge_parts" not in source
    assert 'import_module("application.usecases.share_resolver.candidate_merge_parts")' in source
