from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
RESOLVE_TMDB_PATH = ROOT / "tg_bot/features/share/resolve_tmdb.py"
RESOLVE_TMDB_CORE_PATH = ROOT / "tg_bot/features/share/resolve_tmdb_core.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale share.resolve_tmdb helper::{name}")

    return _boom


def _install_share_resolver_packages(monkeypatch) -> tuple[ModuleType, ModuleType]:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))
    monkeypatch.setitem(sys_modules, "tg_bot.features.share", _make_package("tg_bot.features.share"))
    resolver_pkg = _make_package("tg_bot.features.share.resolver")
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolver", resolver_pkg)

    live_usecase = ModuleType("tg_bot.features.share.resolver.usecase")

    async def _live_resolve(*args, **kwargs):  # type: ignore[no-untyped-def]
        return {"args": args, "kwargs": kwargs}

    live_usecase._resolve_tmdb_for_share = _live_resolve
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolver.usecase", live_usecase)

    stale_usecase = ModuleType("stale_share_resolver_usecase")
    stale_usecase._resolve_tmdb_for_share = _raise_stale("resolver.usecase._resolve_tmdb_for_share")
    resolver_pkg.usecase = stale_usecase
    return resolver_pkg, live_usecase


def _load_module(monkeypatch, module_name: str, file_path: Path) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = "tg_bot.features.share"
    monkeypatch.setitem(__import__("sys").modules, module_name, module)
    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_share_resolve_tmdb_facades_use_direct_live_resolver_usecase_submodule(monkeypatch) -> None:
    _install_share_resolver_packages(monkeypatch)
    resolve_tmdb_module = _load_module(monkeypatch, "tg_bot.features.share.resolve_tmdb", RESOLVE_TMDB_PATH)
    resolve_tmdb_core_module = _load_module(monkeypatch, "tg_bot.features.share.resolve_tmdb_core", RESOLVE_TMDB_CORE_PATH)

    resolve_tmdb_result = asyncio.run(resolve_tmdb_module._resolve_tmdb_for_share(chat_id=1, user_id=2, share_url="https://demo"))
    resolve_tmdb_core_result = asyncio.run(resolve_tmdb_core_module._resolve_tmdb_for_share(chat_id=3, user_id=4, share_url="https://demo-core"))

    assert resolve_tmdb_result["kwargs"]["chat_id"] == 1
    assert resolve_tmdb_result["kwargs"]["share_url"] == "https://demo"
    assert resolve_tmdb_core_result["kwargs"]["chat_id"] == 3
    assert resolve_tmdb_core_result["kwargs"]["share_url"] == "https://demo-core"


def test_share_resolve_tmdb_facade_sources_use_direct_resolver_usecase_import() -> None:
    resolve_tmdb_source = RESOLVE_TMDB_PATH.read_text(encoding="utf-8")
    resolve_tmdb_core_source = RESOLVE_TMDB_CORE_PATH.read_text(encoding="utf-8")

    assert "from .resolver import usecase" not in resolve_tmdb_source
    assert "from .resolver import usecase" not in resolve_tmdb_core_source
    assert 'import_module("tg_bot.features.share.resolver.usecase")' in resolve_tmdb_source
    assert 'import_module("tg_bot.features.share.resolver.usecase")' in resolve_tmdb_core_source
