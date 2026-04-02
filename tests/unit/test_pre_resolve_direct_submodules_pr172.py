from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PRE_RESOLVE_PATH = ROOT / "application/usecases/share_resolver/pre_resolve.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale pre_resolve_support::{name}")

    return _boom


def _raise_stale_async(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale pre_resolve_support::{name}")

    return _boom


def _build_pre_resolve_cache_module() -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.pre_resolve_cache")
    for name in (
        "_build_series_keys",
        "_build_title_cache_result",
        "_disable_bad_series_mapping",
        "_disable_bad_title_cache_mapping",
        "_fetch_series_cache_candidate",
        "_fetch_title_cache_candidate",
        "_find_best_series_mapping",
        "_find_title_cache_mapping",
        "_series_cache_match_ok",
        "_should_check_series_cache",
        "_title_cache_fingerprints",
        "_title_cache_prefer_media_type",
    ):
        setattr(module, name, lambda *args, **kwargs: None)
    return module


def _build_live_pre_resolve_support(seen: list[str]) -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.pre_resolve_support")

    def _mark(name: str, value):  # type: ignore[no-untyped-def]
        seen.append(name)
        return value

    @dataclass
    class CandidateShim:
        tmdb_id: int
        media_type: str
        title: str
        year: int | None = None
        rating: float | None = None
        vote_count: int | None = None
        score: float | None = None
        extra: dict | None = None

    module.CandidateShim = CandidateShim

    module.extract_explicit_tmdb_id = lambda sources, tmdb_explicit_re, tmdb_matcher: _mark(
        "extract_explicit_tmdb_id",
        (len(sources), tmdb_explicit_re, tmdb_matcher),
    )
    module.extract_imdb_id = lambda sources, tmdb_matcher: _mark("extract_imdb_id", f"live-imdb:{len(sources)}:{tmdb_matcher}")
    module.determine_media_type_preference = lambda **kwargs: _mark(
        "determine_media_type_preference",
        f"live-prefer:{kwargs['video_count']}",
    )
    module._derive_title_year_from_evidence_without_tmdbid = lambda **kwargs: _mark(
        "_derive_title_year_from_evidence_without_tmdbid",
        (kwargs["share_title"], 2024),
    )
    module._build_pre_resolve_sources = lambda **kwargs: _mark(
        "_build_pre_resolve_sources",
        ([kwargs["filename"]], [kwargs["hint_name"]]),
    )
    module._has_strong_tv_evidence = lambda **kwargs: _mark(
        "_has_strong_tv_evidence",
        kwargs["video_count"] >= 6,
    )
    module._has_tvish_evidence = lambda **kwargs: _mark(
        "_has_tvish_evidence",
        kwargs["tvish"] or kwargs["used_season"] is not None,
    )
    module._recover_explicit_query_title = lambda **kwargs: _mark(
        "_recover_explicit_query_title",
        (kwargs["explicit_tid"], f"live:{kwargs['q_title']}", kwargs["q_year"]),
    )

    async def _validate_explicit_tmdb_id(**kwargs):  # type: ignore[no-untyped-def]
        return _mark("_validate_explicit_tmdb_id", {"explicit_tid": kwargs["explicit_tid"], "used_title": kwargs["q_title"]})

    async def _resolve_from_imdb_id(**kwargs):  # type: ignore[no-untyped-def]
        return _mark("_resolve_from_imdb_id", {"imdb_id": kwargs["imdb_id"], "prefer_mt": kwargs["prefer_mt"]})

    async def _maybe_seed_explicit_tmdb_id(**kwargs):  # type: ignore[no-untyped-def]
        return _mark("_maybe_seed_explicit_tmdb_id", {"explicit_tid": kwargs["explicit_tid"], "prefer_mt": kwargs["prefer_mt"]})

    async def _maybe_seed_imdb_id(**kwargs):  # type: ignore[no-untyped-def]
        return _mark("_maybe_seed_imdb_id", {"q_title": kwargs["q_title"], "strong_tv": kwargs["strong_tv"]})

    module._validate_explicit_tmdb_id = _validate_explicit_tmdb_id
    module._resolve_from_imdb_id = _resolve_from_imdb_id
    module._maybe_seed_explicit_tmdb_id = _maybe_seed_explicit_tmdb_id
    module._maybe_seed_imdb_id = _maybe_seed_imdb_id
    return module


def _build_stale_pre_resolve_support() -> ModuleType:
    module = ModuleType("stale_pre_resolve_support")
    module.extract_explicit_tmdb_id = _raise_stale("extract_explicit_tmdb_id")
    module.extract_imdb_id = _raise_stale("extract_imdb_id")
    module.determine_media_type_preference = _raise_stale("determine_media_type_preference")
    module._derive_title_year_from_evidence_without_tmdbid = _raise_stale("_derive_title_year_from_evidence_without_tmdbid")
    module._build_pre_resolve_sources = _raise_stale("_build_pre_resolve_sources")
    module._has_strong_tv_evidence = _raise_stale("_has_strong_tv_evidence")
    module._has_tvish_evidence = _raise_stale("_has_tvish_evidence")
    module._recover_explicit_query_title = _raise_stale("_recover_explicit_query_title")
    module._validate_explicit_tmdb_id = _raise_stale_async("_validate_explicit_tmdb_id")
    module._resolve_from_imdb_id = _raise_stale_async("_resolve_from_imdb_id")
    module._maybe_seed_explicit_tmdb_id = _raise_stale_async("_maybe_seed_explicit_tmdb_id")
    module._maybe_seed_imdb_id = _raise_stale_async("_maybe_seed_imdb_id")
    return module


def _load_pre_resolve_with_stale_package_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    share_resolver_pkg = _make_package("application.usecases.share_resolver")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger_adapter = lambda _name: SimpleNamespace(warn_once=lambda *args, **kwargs: None)

    cache_validation_module = ModuleType("application.usecases.share_resolver.cache_validation")
    cache_validation_module.should_disable_bad_mapping = lambda *_args, **_kwargs: False

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: None

    live_support = _build_live_pre_resolve_support(seen)
    stale_support = _build_stale_pre_resolve_support()
    pre_resolve_cache_module = _build_pre_resolve_cache_module()

    module = ModuleType("application.usecases.share_resolver.pre_resolve")
    module.__file__ = str(PRE_RESOLVE_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": share_resolver_pkg,
        "application.usecases.share_resolver.cache_validation": cache_validation_module,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.pre_resolve_cache": pre_resolve_cache_module,
        "application.usecases.share_resolver.pre_resolve_support": live_support,
        "application.usecases.share_resolver.pre_resolve": module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    share_resolver_pkg.pre_resolve_support = stale_support

    exec(compile(PRE_RESOLVE_PATH.read_text(encoding="utf-8"), str(PRE_RESOLVE_PATH), "exec"), module.__dict__)
    return module, seen


def test_pre_resolve_sync_wrappers_use_direct_live_support_submodule(monkeypatch) -> None:
    module, seen = _load_pre_resolve_with_stale_package_alias(monkeypatch)

    explicit = module.extract_explicit_tmdb_id(["tmdb:1001"], "pattern", "matcher")
    imdb_id = module.extract_imdb_id(["tt1234567", "tt1234567"], "matcher")
    prefer_mt = module.determine_media_type_preference(None, False, True, 8, ["hint"], "matcher")
    title_year = module._derive_title_year_from_evidence_without_tmdbid(
        share_title="Dune",
        hint_name="Hint",
        filename="Dune.2024.mkv",
        dir_path=["/tmp"],
        hints2=["hint"],
        tmdb_explicit_re="pattern",
        tmdb_matcher="matcher",
    )
    sources = module._build_pre_resolve_sources(
        filename="Dune.2024.mkv",
        hint_name="Hint",
        share_title="Dune",
        dir_path=["/tmp"],
        hints2=["hint"],
    )
    strong_tv = module._has_strong_tv_evidence(
        used_season=None,
        tvish=False,
        vc_reliable=True,
        video_count=8,
    )
    tvish = module._has_tvish_evidence(
        used_season=1,
        tvish=False,
        vc_reliable=True,
        video_count=1,
        hints2=["hint"],
        tmdb_matcher="matcher",
    )
    recovered = module._recover_explicit_query_title(
        explicit_tid=1001,
        q_title="Dune",
        q_year=2024,
        share_title="Dune",
        hint_name="Hint",
        filename="Dune.2024.mkv",
        dir_path=["/tmp"],
        hints2=["hint"],
        tmdb_explicit_re="pattern",
        tmdb_matcher="matcher",
        decision_trace=[],
    )

    assert explicit == (1, "pattern", "matcher")
    assert imdb_id == "live-imdb:2:matcher"
    assert prefer_mt == "live-prefer:8"
    assert title_year == ("Dune", 2024)
    assert sources == (["Dune.2024.mkv"], ["Hint"])
    assert strong_tv is True
    assert tvish is True
    assert recovered == (1001, "live:Dune", 2024)
    assert seen == [
        "extract_explicit_tmdb_id",
        "extract_imdb_id",
        "determine_media_type_preference",
        "_derive_title_year_from_evidence_without_tmdbid",
        "_build_pre_resolve_sources",
        "_has_strong_tv_evidence",
        "_has_tvish_evidence",
        "_recover_explicit_query_title",
    ]


def test_pre_resolve_async_wrappers_use_direct_live_support_submodule(monkeypatch) -> None:
    module, seen = _load_pre_resolve_with_stale_package_alias(monkeypatch)

    validated = asyncio.run(
        module._validate_explicit_tmdb_id(
            explicit_tid=1001,
            explicit_is_explicit=True,
            q_title="Dune",
            q_year=2024,
            prefer_mt="movie",
            evidence_tvish=False,
            tmdb_matcher="matcher",
            decision_trace=[],
        )
    )
    imdb_result = asyncio.run(
        module._resolve_from_imdb_id(
            imdb_id="tt1234567",
            q_title="Dune",
            q_year=2024,
            used_season=None,
            prefer_mt="movie",
            strong_tv_evidence=False,
            tmdb_matcher="matcher",
            decision_trace=[],
        )
    )
    explicit_seed = asyncio.run(
        module._maybe_seed_explicit_tmdb_id(
            explicit_tid=1001,
            explicit_is_explicit=True,
            q_title="Dune",
            q_year=2024,
            prefer_mt="movie",
            used_season=None,
            tvish=False,
            vc_reliable=True,
            video_count=1,
            hints2=["hint"],
            tmdb_matcher="matcher",
            decision_trace=[],
        )
    )
    imdb_seed = asyncio.run(
        module._maybe_seed_imdb_id(
            sources_trusted=["tt1234567", "tt1234567"],
            q_title="Dune",
            q_year=2024,
            used_season=None,
            prefer_mt="movie",
            strong_tv=False,
            tmdb_matcher="matcher",
            decision_trace=[],
        )
    )

    assert validated == {"explicit_tid": 1001, "used_title": "Dune"}
    assert imdb_result == {"imdb_id": "tt1234567", "prefer_mt": "movie"}
    assert explicit_seed == {"explicit_tid": 1001, "prefer_mt": "movie"}
    assert imdb_seed == {"q_title": "Dune", "strong_tv": False}
    assert seen == [
        "_validate_explicit_tmdb_id",
        "_resolve_from_imdb_id",
        "_maybe_seed_explicit_tmdb_id",
        "_maybe_seed_imdb_id",
    ]


def test_pre_resolve_source_uses_direct_support_submodule_import() -> None:
    source = PRE_RESOLVE_PATH.read_text(encoding="utf-8")

    assert "from . import pre_resolve_support" not in source
    assert 'import_module("application.usecases.share_resolver.pre_resolve_support")' in source
