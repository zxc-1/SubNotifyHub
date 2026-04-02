from __future__ import annotations

import ast
from pathlib import Path
from types import ModuleType

import pytest

from application.usecases import share_resolver as resolver_impl
from application.usecases.share_resolver import decide as decide_impl
from application.usecases.share_resolver import tmdb_lookup as tmdb_lookup_impl
from application.usecases.share_resolver import usecase as usecase_impl
from tg_bot.features.share import resolver as resolver_pkg
from tg_bot.features.share.resolver import decide as decide_shim
from tg_bot.features.share.resolver import tmdb_lookup as tmdb_lookup_shim
from tg_bot.features.share.resolver import usecase as usecase_shim

ROOT = Path(__file__).resolve().parents[2]

SHIM_PATHS = [
    "tg_bot/features/share/resolver/__init__.py",
    "tg_bot/features/share/resolver/usecase.py",
    "tg_bot/features/share/resolver/decide.py",
    "tg_bot/features/share/resolver/persist.py",
    "tg_bot/features/share/resolver/hints.py",
    "tg_bot/features/share/resolver/snapshot.py",
    "tg_bot/features/share/resolver/season.py",
    "tg_bot/features/share/resolver/tmdb_lookup.py",
    "tg_bot/features/share/resolver/repo.py",
    "tg_bot/features/share/resolver/gateways.py",
    "tg_bot/features/share/resolver/cache.py",
    "tg_bot/features/share/resolver/scoring.py",
]

MODULE_SHIM_TARGETS = {
    "tg_bot/features/share/resolver/usecase.py": "usecase",
    "tg_bot/features/share/resolver/decide.py": "decide",
    "tg_bot/features/share/resolver/persist.py": "persist",
    "tg_bot/features/share/resolver/hints.py": "hints",
    "tg_bot/features/share/resolver/snapshot.py": "snapshot",
    "tg_bot/features/share/resolver/season.py": "season",
    "tg_bot/features/share/resolver/tmdb_lookup.py": "tmdb_lookup",
    "tg_bot/features/share/resolver/repo.py": "repo",
    "tg_bot/features/share/resolver/gateways.py": "gateways",
    "tg_bot/features/share/resolver/cache.py": "cache",
    "tg_bot/features/share/resolver/scoring.py": "scoring",
}


def _read_source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_shim_with_stale_package_alias(monkeypatch: pytest.MonkeyPatch, relative_path: str, target_name: str) -> tuple[ModuleType, object]:
    sys_modules = __import__("sys").modules
    module_name = relative_path[:-3].replace("/", ".")
    source_path = ROOT / relative_path
    sentinel = object()

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    resolver_impl_pkg = _make_package("application.usecases.share_resolver")
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    share_pkg = _make_package("tg_bot.features.share")
    resolver_shim_pkg = _make_package("tg_bot.features.share.resolver")

    live_impl = ModuleType(f"application.usecases.share_resolver.{target_name}")
    live_impl.__all__ = ["sentinel"]
    live_impl.sentinel = sentinel

    stale_impl = ModuleType(f"stale_{target_name}")
    stale_impl.__all__ = ["sentinel"]
    stale_impl.sentinel = object()

    module = ModuleType(module_name)
    module.__file__ = str(source_path)
    module.__package__ = "tg_bot.features.share.resolver"

    for name, value in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": resolver_impl_pkg,
        f"application.usecases.share_resolver.{target_name}": live_impl,
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.features.share.resolver": resolver_shim_pkg,
        module_name: module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    monkeypatch.setattr(resolver_impl_pkg, target_name, stale_impl, raising=False)

    exec(compile(source_path.read_text(encoding="utf-8"), str(source_path), "exec"), module.__dict__)
    return module, sentinel


def _load_package_shim_with_stale_parent_alias(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, object]:
    sys_modules = __import__("sys").modules
    source_path = ROOT / "tg_bot/features/share/resolver/__init__.py"
    sentinel = object()

    application_pkg = _make_package("application")
    usecases_pkg = _make_package("application.usecases")
    live_resolver = ModuleType("application.usecases.share_resolver")
    live_resolver.__all__ = ["sentinel"]
    live_resolver.sentinel = sentinel

    stale_resolver = ModuleType("stale_share_resolver")
    stale_resolver.__all__ = ["sentinel"]
    stale_resolver.sentinel = object()

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    share_pkg = _make_package("tg_bot.features.share")

    module = ModuleType("tg_bot.features.share.resolver")
    module.__file__ = str(source_path)
    module.__package__ = "tg_bot.features.share.resolver"
    module.__path__ = []  # type: ignore[attr-defined]

    for name, value in {
        "application": application_pkg,
        "application.usecases": usecases_pkg,
        "application.usecases.share_resolver": live_resolver,
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.features.share.resolver": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    monkeypatch.setattr(usecases_pkg, "share_resolver", stale_resolver, raising=False)

    exec(compile(source_path.read_text(encoding="utf-8"), str(source_path), "exec"), module.__dict__)
    return module, sentinel


def test_share_resolver_shims_no_longer_use_import_star() -> None:
    for relative_path in SHIM_PATHS:
        source = _read_source(relative_path)
        tree = ast.parse(source)

        assert "import *" not in source, f"{relative_path} 仍在用 import * 复制实现"
        assert any(isinstance(node, ast.FunctionDef) and node.name == "_impl_module" for node in tree.body), f"{relative_path} 缺少 _impl_module()"
        assert any(isinstance(node, ast.FunctionDef) and node.name == "__getattr__" for node in tree.body), f"{relative_path} 缺少 __getattr__()"
        assert any(isinstance(node, ast.FunctionDef) and node.name == "__dir__" for node in tree.body), f"{relative_path} 缺少 __dir__()"

    init_source = _read_source("tg_bot/features/share/resolver/__init__.py")
    assert "from application.usecases import share_resolver" not in init_source
    assert 'import_module("application.usecases.share_resolver")' in init_source


def test_share_resolver_module_shims_use_direct_impl_submodules_in_source() -> None:
    for relative_path, target_name in MODULE_SHIM_TARGETS.items():
        source = _read_source(relative_path)

        assert f"from application.usecases.share_resolver import {target_name}" not in source
        assert f'import_module("application.usecases.share_resolver.{target_name}")' in source


@pytest.mark.parametrize(
    ("relative_path", "target_name"),
    [
        ("tg_bot/features/share/resolver/usecase.py", "usecase"),
        ("tg_bot/features/share/resolver/decide.py", "decide"),
        ("tg_bot/features/share/resolver/hints.py", "hints"),
        ("tg_bot/features/share/resolver/snapshot.py", "snapshot"),
        ("tg_bot/features/share/resolver/tmdb_lookup.py", "tmdb_lookup"),
    ],
)
def test_share_resolver_module_shims_ignore_stale_package_aliases(
    monkeypatch: pytest.MonkeyPatch,
    relative_path: str,
    target_name: str,
) -> None:
    module, sentinel = _load_shim_with_stale_package_alias(monkeypatch, relative_path, target_name)

    assert module.sentinel is sentinel


def test_share_resolver_package_uses_live_export(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setattr(resolver_impl, "_resolve_tmdb_for_share", sentinel, raising=False)

    assert resolver_pkg._resolve_tmdb_for_share is sentinel


def test_share_resolver_package_ignores_stale_parent_package_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    module, sentinel = _load_package_shim_with_stale_parent_alias(monkeypatch)

    assert module.sentinel is sentinel


def test_share_resolver_usecase_underscore_export_uses_live_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setattr(usecase_impl, "_resolve_tmdb_for_share", sentinel, raising=False)

    assert usecase_shim._resolve_tmdb_for_share is sentinel


def test_share_resolver_tmdb_lookup_uses_live_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setattr(tmdb_lookup_impl, "build_candidate_sets", sentinel, raising=False)

    assert tmdb_lookup_shim.build_candidate_sets is sentinel


def test_share_resolver_decide_uses_live_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decide_impl, "DECIDE_MIN_EVIDENCE_LEVEL", 9876, raising=False)

    assert decide_shim.DECIDE_MIN_EVIDENCE_LEVEL == 9876
