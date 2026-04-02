from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HINTS_PACK_FLOW_PATH = ROOT / "application/usecases/share_resolver/hints_pack_flow.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale hints package alias::{name}")

    return _boom


def _load_hints_pack_flow_with_stale_hints_alias(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    sys_modules = __import__("sys").modules
    seen: dict[str, object] = {}

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_pkg = _make_package("application.usecases.share_resolver")
    hints_pkg = _make_package("application.usecases.share_resolver.hints")

    flow_types_module = ModuleType("application.usecases.share_resolver.flow_types")
    flow_types_module.HintPackState = dict
    flow_types_module.build_hint_pack_result_payload = lambda **kwargs: dict(kwargs)
    flow_types_module.hint_pack_state_from_payload = lambda payload: dict(payload)

    live_hints_core = ModuleType("application.usecases.share_resolver.hints.hints_core")

    def build_hint_pack_payload(**kwargs):  # type: ignore[no-untyped-def]
        seen["kwargs"] = dict(kwargs)
        return {
            "source": "live-hints-core",
            "share_url": kwargs["share_url"],
            "season_hint": kwargs["season_hint"],
        }

    live_hints_core.build_hint_pack_payload = build_hint_pack_payload

    stale_hints_core = ModuleType("stale_hints_core")
    stale_hints_core.build_hint_pack_payload = _raise_stale("build_hint_pack_payload")

    module = ModuleType("application.usecases.share_resolver.hints_pack_flow")
    module.__file__ = str(HINTS_PACK_FLOW_PATH)
    module.__package__ = "application.usecases.share_resolver"

    for name, mod in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_pkg,
        "application.usecases.share_resolver.flow_types": flow_types_module,
        "application.usecases.share_resolver.hints": hints_pkg,
        "application.usecases.share_resolver.hints.hints_core": live_hints_core,
        "application.usecases.share_resolver.hints_pack_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, mod)

    hints_pkg.hints_core = stale_hints_core

    exec(compile(HINTS_PACK_FLOW_PATH.read_text(encoding="utf-8"), str(HINTS_PACK_FLOW_PATH), "exec"), module.__dict__)
    return module, seen


def test_hints_pack_flow_uses_live_hints_core_submodule_instead_of_package_alias(monkeypatch) -> None:
    module, seen = _load_hints_pack_flow_with_stale_hints_alias(monkeypatch)

    result = module._build_hint_pack_payload(
        share_url="https://115.com/s/demo",
        hint_text="Dune",
        hint_text_raw="raw",
        season_hint=1,
        best={"ok": True},
        evidence_temp_unavailable=False,
        evidence_weak=True,
    )

    assert result == {
        "source": "live-hints-core",
        "share_url": "https://115.com/s/demo",
        "season_hint": 1,
    }
    assert seen["kwargs"] == {
        "share_url": "https://115.com/s/demo",
        "hint_text": "Dune",
        "hint_text_raw": "raw",
        "season_hint": 1,
        "best": {"ok": True},
        "evidence_temp_unavailable": False,
        "evidence_weak": True,
    }


def test_hints_pack_flow_source_uses_direct_hints_core_runtime_import() -> None:
    source = HINTS_PACK_FLOW_PATH.read_text(encoding="utf-8")

    assert "from .hints import hints_core as _hints_core" not in source
    assert 'import_module("application.usecases.share_resolver.hints.hints_core")' in source
