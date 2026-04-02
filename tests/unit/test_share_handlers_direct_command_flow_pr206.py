from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/share/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_share_handlers_command_wrappers_use_direct_live_command_flow_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    stale_callbacks = ModuleType("tg_bot.features.share.callbacks")

    async def _stale_handle_cmd(*_args, **_kwargs):
        raise AssertionError("不应命中 stale share.callbacks facade")

    stale_callbacks.handle_cmd_map = _stale_handle_cmd
    stale_callbacks.handle_cmd_unbind = _stale_handle_cmd

    live_command_flow = ModuleType("tg_bot.features.share.command_flow")

    async def _live_run_map_command(*args, **kwargs):
        return ("live-map-command-flow", args, kwargs)

    async def _live_run_unbind_command(*args, **kwargs):
        return ("live-unbind-command-flow", args, kwargs)

    live_command_flow.run_map_command = _live_run_map_command
    live_command_flow.run_unbind_command = _live_run_unbind_command

    live_resolve = ModuleType("tg_bot.features.share.resolve")

    async def _live_handle_share_link(*args, **kwargs):
        return ("live-link", args, kwargs)

    async def _live_handle_share_without_tmdb(*args, **kwargs):
        return ("live-no-tmdb", args, kwargs)

    live_resolve.handle_share_link = _live_handle_share_link
    live_resolve.handle_share_without_tmdb = _live_handle_share_without_tmdb

    handlers_module = ModuleType("tg_bot.features.share.handlers")
    handlers_module.__file__ = str(HANDLERS_PATH)
    handlers_module.__package__ = "tg_bot.features.share"

    share_pkg = _make_package("tg_bot.features.share")
    share_pkg.callbacks = stale_callbacks
    share_pkg.command_flow = ModuleType("stale_command_flow_alias")
    share_pkg.resolve = ModuleType("stale_resolve_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.share", share_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.handlers", handlers_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.callbacks", stale_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.command_flow", live_command_flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve", live_resolve)

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers_module.__dict__)

    assert asyncio.run(handlers_module.handle_cmd_map(1, ["a"]))[0] == "live-map-command-flow"
    assert asyncio.run(handlers_module.handle_cmd_unbind(2, ["b"]))[0] == "live-unbind-command-flow"
    assert "logger" in asyncio.run(handlers_module.handle_cmd_map(1, ["a"]))[2]
    assert "logger" in asyncio.run(handlers_module.handle_cmd_unbind(2, ["b"]))[2]


def test_share_handlers_source_does_not_keep_callbacks_helper_for_command_wrappers() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.share.command_flow")' in source
    assert 'import_module("tg_bot.features.share.resolve")' in source
    assert 'import_module("tg_bot.features.share.callbacks")' not in source
    assert "from core.logging import get_biz_logger" in source
    assert "return await _command_flow_module().run_map_command(chat_id, args, logger=biz)" in source
    assert "return await _command_flow_module().run_unbind_command(chat_id, args, logger=biz)" in source
