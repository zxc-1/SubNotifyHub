from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HINTS_CORE_PATH = ROOT / "application/usecases/share_resolver/hints/hints_core.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale hints facade::{name}")

    return _boom


def _build_live_hints_support(seen: list[str]) -> ModuleType:
    module = ModuleType("application.usecases.share_resolver.hints.hints_support")

    def _mark(name: str, value):  # type: ignore[no-untyped-def]
        seen.append(name)
        return value

    module._get_tmdb_matcher = lambda **kwargs: _mark("_get_tmdb_matcher", f"matcher:{kwargs['tmdb_factory']()}")
    module._extract_message_state = lambda **kwargs: _mark("_extract_message_state", {"clean_title": kwargs["hint_text"]})
    module._collect_best_evidence = lambda **kwargs: _mark("_collect_best_evidence", {"filename": kwargs["best"]["filename"]})
    module._resolve_query_title_year = lambda **kwargs: _mark("_resolve_query_title_year", ("Dune", 2024))
    module._collect_evidence_texts = lambda items: _mark("_collect_evidence_texts", [str(x) for x in items])
    module._derive_episode_metrics = lambda **kwargs: _mark("_derive_episode_metrics", {"episode_count": kwargs["episode_count"]})
    module._determine_force_media_type = lambda **kwargs: _mark("_determine_force_media_type", kwargs["clean_media_hint"])
    module._compute_evidence_level = lambda **kwargs: _mark("_compute_evidence_level", "strong")
    module._maybe_promote_single_video_evidence = lambda **kwargs: _mark("_maybe_promote_single_video_evidence", True)
    module._extract_subtitle_group_info = lambda evidence_texts: _mark("_extract_subtitle_group_info", {"groups": len(evidence_texts)})
    module._build_hint_pack_impl = lambda **kwargs: _mark("_build_hint_pack_impl", {"factory": kwargs["tmdb_factory"](), "share_url": kwargs["share_url"]})
    return module


def _build_stale_hints_parts() -> ModuleType:
    module = ModuleType("stale_hints_parts")
    module._get_tmdb_matcher = _raise_stale("_get_tmdb_matcher")
    module._extract_message_state = _raise_stale("_extract_message_state")
    module._collect_best_evidence = _raise_stale("_collect_best_evidence")
    module._resolve_query_title_year = _raise_stale("_resolve_query_title_year")
    module._collect_evidence_texts = _raise_stale("_collect_evidence_texts")
    module._derive_episode_metrics = _raise_stale("_derive_episode_metrics")
    module._determine_force_media_type = _raise_stale("_determine_force_media_type")
    module._compute_evidence_level = _raise_stale("_compute_evidence_level")
    module._maybe_promote_single_video_evidence = _raise_stale("_maybe_promote_single_video_evidence")
    module._extract_subtitle_group_info = _raise_stale("_extract_subtitle_group_info")
    module._build_hint_pack_impl = _raise_stale("_build_hint_pack_impl")
    return module


def _load_hints_core_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: "live-tmdb"

    hints_validation_module = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    hints_validation_module.clean_hints = object()

    live_hints_support = _build_live_hints_support(seen)
    stale_hints_parts = _build_stale_hints_parts()

    live_hints_pack_flow = ModuleType("application.usecases.share_resolver.hints_pack_flow")

    def _build_hint_pack(**kwargs):  # type: ignore[no-untyped-def]
        seen.append("build_hint_pack")
        return {"flow": kwargs["share_url"], "season_hint": kwargs["season_hint"]}

    live_hints_pack_flow.build_hint_pack = _build_hint_pack

    stale_hints_pack_flow = ModuleType("stale_hints_pack_flow")
    stale_hints_pack_flow.build_hint_pack = _raise_stale("build_hint_pack")

    module = ModuleType("application.usecases.share_resolver.hints.hints_core")
    module.__file__ = str(HINTS_CORE_PATH)
    module.__package__ = "application.usecases.share_resolver.hints"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_validation": hints_validation_module,
        "application.usecases.share_resolver.hints.hints_parts": stale_hints_parts,
        "application.usecases.share_resolver.hints.hints_support": live_hints_support,
        "application.usecases.share_resolver.hints_pack_flow": live_hints_pack_flow,
        "application.usecases.share_resolver.hints.hints_core": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    hints_pkg.hints_parts = stale_hints_parts
    resolver_pkg.hints_pack_flow = stale_hints_pack_flow

    exec(compile(HINTS_CORE_PATH.read_text(encoding="utf-8"), str(HINTS_CORE_PATH), "exec"), module.__dict__)
    return module, seen


def test_hints_core_sync_wrappers_use_direct_live_support(monkeypatch) -> None:
    module, seen = _load_hints_core_with_stale_package_aliases(monkeypatch)

    matcher = module._get_tmdb_matcher()
    message_state = module._extract_message_state(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="raw",
    )
    best_evidence = module._collect_best_evidence(
        best={"filename": "Dune.2024.mkv"},
        hints_main=["Dune"],
        hints_extra=[],
    )
    title_year = module._resolve_query_title_year(clean_title="Dune")
    evidence_texts = module._collect_evidence_texts(["A", "B"])
    episode_metrics = module._derive_episode_metrics(episode_count=12)
    force_media_type = module._determine_force_media_type(clean_media_hint="movie")
    evidence_level = module._compute_evidence_level(score=0.9)
    promoted = module._maybe_promote_single_video_evidence(video_count=1)
    subtitle_info = module._extract_subtitle_group_info(["A", "B", "C"])
    pack_impl = module._build_hint_pack_impl(share_url="https://115.com/s/demo")
    pack = module.build_hint_pack(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="raw",
        season_hint=1,
        best={"ok": True},
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert matcher == "matcher:live-tmdb"
    assert message_state == {"clean_title": "Dune"}
    assert best_evidence == {"filename": "Dune.2024.mkv"}
    assert title_year == ("Dune", 2024)
    assert evidence_texts == ["A", "B"]
    assert episode_metrics == {"episode_count": 12}
    assert force_media_type == "movie"
    assert evidence_level == "strong"
    assert promoted is True
    assert subtitle_info == {"groups": 3}
    assert pack_impl == {"factory": "live-tmdb", "share_url": "https://115.com/s/demo"}
    assert pack == {"flow": "https://115.com/s/demo", "season_hint": 1}
    assert seen == [
        "_get_tmdb_matcher",
        "_extract_message_state",
        "_collect_best_evidence",
        "_resolve_query_title_year",
        "_collect_evidence_texts",
        "_derive_episode_metrics",
        "_determine_force_media_type",
        "_compute_evidence_level",
        "_maybe_promote_single_video_evidence",
        "_extract_subtitle_group_info",
        "_build_hint_pack_impl",
        "build_hint_pack",
    ]


def test_hints_core_source_uses_direct_support_imports() -> None:
    source = HINTS_CORE_PATH.read_text(encoding="utf-8")

    assert "from . import hints_support" not in source
    assert "from .. import hints_pack_flow" not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_parts")' not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_support")' in source
    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' in source
