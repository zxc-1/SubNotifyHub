from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HINTS_PARTS_PATH = ROOT / "application/usecases/share_resolver/hints/hints_parts.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale hints_parts facade::{name}")

    return _boom


def _load_hints_parts_with_stale_aliases(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    sys_modules = __import__("sys").modules
    seen: dict[str, object] = {}

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")

    ports_access_module = ModuleType("application.usecases.share_resolver.ports_access")
    ports_access_module.tmdb = lambda: "fallback-tmdb"

    validation_module = ModuleType("application.usecases.share_resolver.hints.hints_validation")
    validation_module.clean_hints = object()

    live_hints_support = ModuleType("application.usecases.share_resolver.hints.hints_support")

    def _get_tmdb_matcher(**kwargs):  # type: ignore[no-untyped-def]
        factory = kwargs["tmdb_factory"]
        try:
            matcher = factory()
        except RuntimeError:
            matcher = "live-lookup-tmdb"
        seen["tmdb_factory_result"] = matcher
        return f"matcher:{matcher}"

    live_hints_support._get_tmdb_matcher = _get_tmdb_matcher
    live_hints_support._build_hint_pack_impl = lambda **kwargs: {
        "factory": kwargs["tmdb_factory"](),
        "share_url": kwargs["share_url"],
    }

    stale_hints_support = ModuleType("stale_hints_support")
    stale_hints_support._get_tmdb_matcher = _raise_stale("_get_tmdb_matcher")
    stale_hints_support._build_hint_pack_impl = _raise_stale("_build_hint_pack_impl")

    live_hints_core = ModuleType("application.usecases.share_resolver.hints.hints_core")

    def _extract_message_state(**kwargs):  # type: ignore[no-untyped-def]
        seen["extract_message_state_kwargs"] = kwargs
        return {
            "clean_title": kwargs["hint_text"],
            "hint_text_raw": kwargs["hint_text_raw"],
        }

    def _build_hint_pack(**kwargs):  # type: ignore[no-untyped-def]
        seen["build_hint_pack_kwargs"] = kwargs
        return {
            "flow": "live-hints-core",
            "share_url": kwargs["share_url"],
            "season_hint": kwargs["season_hint"],
        }

    live_hints_core._extract_message_state = _extract_message_state
    live_hints_core.build_hint_pack = _build_hint_pack

    stale_hints_core = ModuleType("stale_hints_core")
    stale_hints_core._extract_message_state = _raise_stale("_extract_message_state")
    stale_hints_core.build_hint_pack = _raise_stale("build_hint_pack")

    stale_hints_pack_flow = ModuleType("stale_hints_pack_flow")
    stale_hints_pack_flow.build_hint_pack = _raise_stale("hints_pack_flow.build_hint_pack")

    module = ModuleType("application.usecases.share_resolver.hints.hints_parts")
    module.__file__ = str(HINTS_PARTS_PATH)
    module.__package__ = "application.usecases.share_resolver.hints"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.ports_access": ports_access_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_validation": validation_module,
        "application.usecases.share_resolver.hints.hints_core": live_hints_core,
        "application.usecases.share_resolver.hints.hints_support": live_hints_support,
        "application.usecases.share_resolver.hints_pack_flow": stale_hints_pack_flow,
        "application.usecases.share_resolver.hints.hints_parts": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    hints_pkg.hints_support = stale_hints_support
    hints_pkg.hints_core = stale_hints_core
    resolver_pkg.hints_pack_flow = stale_hints_pack_flow

    exec(compile(HINTS_PARTS_PATH.read_text(encoding="utf-8"), str(HINTS_PARTS_PATH), "exec"), module.__dict__)
    return module, seen


def test_hints_parts_use_direct_live_submodules(monkeypatch) -> None:
    module, seen = _load_hints_parts_with_stale_aliases(monkeypatch)

    matcher = module._get_tmdb_matcher()
    message_state = module._extract_message_state(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="raw",
    )
    pack = module.build_hint_pack(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="raw",
        season_hint=1,
        best={"ok": True},
        evidence_temp_unavailable=False,
        evidence_weak=False,
    )

    assert matcher == "matcher:fallback-tmdb"
    assert message_state == {"clean_title": "Dune", "hint_text_raw": "raw"}
    assert pack == {"flow": "live-hints-core", "share_url": "https://115.com/s/demo", "season_hint": 1}
    assert seen["tmdb_factory_result"] == "fallback-tmdb"
    assert seen["extract_message_state_kwargs"] == {
        "share_url": "https://115.com/s/demo",
        "hint_text": "Dune",
        "hint_text_raw": "raw",
    }
    assert seen["build_hint_pack_kwargs"] == {
        "share_url": "https://115.com/s/demo",
        "hint_text": "Dune",
        "hint_text_raw": "raw",
        "season_hint": 1,
        "best": {"ok": True},
        "evidence_temp_unavailable": False,
        "evidence_weak": False,
    }


def test_hints_parts_tmdb_matcher_falls_back_to_legacy_lookup_when_ports_access_fails(monkeypatch) -> None:
    module, seen = _load_hints_parts_with_stale_aliases(monkeypatch)

    def _boom():  # type: ignore[no-untyped-def]
        raise RuntimeError("ports_access down")

    monkeypatch.setattr(module, "tmdb", _boom, raising=False)

    assert module._get_tmdb_matcher() == "matcher:live-lookup-tmdb"
    assert seen["tmdb_factory_result"] == "live-lookup-tmdb"


def test_hints_parts_source_uses_direct_submodule_imports() -> None:
    source = HINTS_PARTS_PATH.read_text(encoding="utf-8")

    assert "from . import hints_support" not in source
    assert "from .. import hints_pack_flow" not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_core")' in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_support")' in source
    assert 'import_module("application.usecases.share_resolver.hints_pack_flow")' not in source
