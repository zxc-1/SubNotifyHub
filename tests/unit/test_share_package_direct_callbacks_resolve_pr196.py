from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/share/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_share_package_uses_direct_live_callbacks_and_resolve_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    stale_handlers = ModuleType("tg_bot.features.share.handlers")

    async def _stale(*_args, **_kwargs):
        raise AssertionError("不应命中 stale share.handlers facade")

    stale_handlers.handle_cmd_map = _stale
    stale_handlers.handle_cmd_unbind = _stale
    stale_handlers.handle_share_link = _stale
    stale_handlers.handle_share_without_tmdb = _stale

    live_callbacks = ModuleType("tg_bot.features.share.callbacks")
    live_command_flow = ModuleType("tg_bot.features.share.command_flow")
    live_resolve = ModuleType("tg_bot.features.share.resolve")

    async def _live_run_map_command(*args, **kwargs):
        return ("live-map", args, kwargs)

    async def _live_run_unbind_command(*args, **kwargs):
        return ("live-unbind", args, kwargs)

    async def _live_process_pick_callback(*args, **kwargs):
        return ("live-pick", args, kwargs)

    async def _live_handle_share_link(*args, **kwargs):
        return ("live-link", args, kwargs)

    async def _live_handle_share_without_tmdb(*args, **kwargs):
        return ("live-no-tmdb", args, kwargs)

    live_command_flow.run_map_command = _live_run_map_command
    live_command_flow.run_unbind_command = _live_run_unbind_command
    live_callbacks.process_pick_callback = _live_process_pick_callback
    live_resolve.handle_share_link = _live_handle_share_link
    live_resolve.handle_share_without_tmdb = _live_handle_share_without_tmdb

    package_module = ModuleType("tg_bot.features.share")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.share"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.handlers = stale_handlers
    package_module.callbacks = ModuleType("stale_callbacks")
    package_module.command_flow = ModuleType("stale_command_flow")
    package_module.resolve = ModuleType("stale_resolve")

    monkeypatch.setitem(sys_modules, "tg_bot.features.share", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.handlers", stale_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.callbacks", live_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.command_flow", live_command_flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve", live_resolve)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module.handle_cmd_map(1, ["a"]))[0] == "live-map"
    assert asyncio.run(package_module.handle_cmd_unbind(2, ["b"]))[0] == "live-unbind"
    assert asyncio.run(package_module.handle_share_link(3, 4, "https://demo"))[0] == "live-link"
    assert asyncio.run(package_module.handle_share_without_tmdb(5, 6, "https://demo"))[0] == "live-no-tmdb"
    assert asyncio.run(package_module.process_pick_callback({"token": "demo"}))[0] == "live-pick"


def test_share_package_source_does_not_keep_handlers_helper() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.share.handlers")' not in source
    assert 'import_module("tg_bot.features.share.callbacks")' in source
    assert 'import_module("tg_bot.features.share.command_flow")' in source
    assert 'import_module("tg_bot.features.share.resolve")' in source
