from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/share/handlers.py"
PACKAGE_PATH = ROOT / "tg_bot/features/share/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _install_share_packages(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))
    share_pkg = _make_package("tg_bot.features.share")
    monkeypatch.setitem(sys_modules, "tg_bot.features.share", share_pkg)
    return share_pkg


def test_share_handlers_use_direct_share_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    share_pkg = _install_share_packages(monkeypatch)
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    stale_callbacks = ModuleType("stale_callbacks")
    stale_command_flow = ModuleType("stale_command_flow")
    stale_resolve = ModuleType("stale_resolve")

    async def _stale_handle_cmd_map(*_args, **_kwargs):
        seen.append("stale-map")
        return "stale"

    async def _stale_handle_cmd_unbind(*_args, **_kwargs):
        seen.append("stale-unbind")
        return "stale"

    async def _stale_handle_share_link(*_args, **_kwargs):
        seen.append("stale-link")
        return "stale"

    async def _stale_handle_share_without_tmdb(*_args, **_kwargs):
        seen.append("stale-no-tmdb")
        return "stale"

    stale_callbacks.handle_cmd_map = _stale_handle_cmd_map
    stale_callbacks.handle_cmd_unbind = _stale_handle_cmd_unbind
    stale_resolve.handle_share_link = _stale_handle_share_link
    stale_resolve.handle_share_without_tmdb = _stale_handle_share_without_tmdb
    share_pkg.callbacks = stale_callbacks
    share_pkg.command_flow = stale_command_flow
    share_pkg.resolve = stale_resolve

    live_command_flow = ModuleType("tg_bot.features.share.command_flow")
    live_resolve = ModuleType("tg_bot.features.share.resolve")

    async def _live_run_map_command(*args, **kwargs):
        seen.append("live-map")
        return {"args": args, "kwargs": kwargs}

    async def _live_run_unbind_command(*args, **kwargs):
        seen.append("live-unbind")
        return {"args": args, "kwargs": kwargs}

    async def _live_handle_share_link(*args, **kwargs):
        seen.append("live-link")
        return {"args": args, "kwargs": kwargs}

    async def _live_handle_share_without_tmdb(*args, **kwargs):
        seen.append("live-no-tmdb")
        return {"args": args, "kwargs": kwargs}

    live_command_flow.run_map_command = _live_run_map_command
    live_command_flow.run_unbind_command = _live_run_unbind_command
    live_resolve.handle_share_link = _live_handle_share_link
    live_resolve.handle_share_without_tmdb = _live_handle_share_without_tmdb
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.callbacks", stale_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.command_flow", live_command_flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve", live_resolve)

    handlers_module = ModuleType("tg_bot.features.share.handlers")
    handlers_module.__file__ = str(HANDLERS_PATH)
    handlers_module.__package__ = "tg_bot.features.share"
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.handlers", handlers_module)

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers_module.__dict__)

    map_result = asyncio.run(handlers_module.handle_cmd_map(1, ["a"]))
    unbind_result = asyncio.run(handlers_module.handle_cmd_unbind(2, ["b"]))
    link_result = asyncio.run(handlers_module.handle_share_link(3, 4, "https://demo"))
    no_tmdb_result = asyncio.run(handlers_module.handle_share_without_tmdb(5, 6, "https://demo"))

    assert seen == ["live-map", "live-unbind", "live-link", "live-no-tmdb"]
    assert map_result["args"] == (1, ["a"])
    assert "logger" in map_result["kwargs"]
    assert unbind_result["args"] == (2, ["b"])
    assert "logger" in unbind_result["kwargs"]
    assert link_result["args"] == (3, 4, "https://demo")
    assert no_tmdb_result["args"] == (5, 6, "https://demo")


def test_share_package_exports_use_direct_share_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    share_pkg = _install_share_packages(monkeypatch)
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    stale_handlers = ModuleType("stale_handlers")
    stale_callbacks = ModuleType("stale_callbacks")
    stale_resolve = ModuleType("stale_resolve")

    async def _stale_handle_cmd_map(*_args, **_kwargs):
        seen.append("stale-map")
        return "stale"

    async def _stale_handle_cmd_unbind(*_args, **_kwargs):
        seen.append("stale-unbind")
        return "stale"

    async def _stale_handle_share_link(*_args, **_kwargs):
        seen.append("stale-link")
        return "stale"

    async def _stale_handle_share_without_tmdb(*_args, **_kwargs):
        seen.append("stale-no-tmdb")
        return "stale"

    async def _stale_process_pick_callback(*_args, **_kwargs):
        seen.append("stale-pick")
        return "stale"

    async def _stale_handle_resolve(*_args, **_kwargs):
        seen.append("stale-resolve")
        return "stale"

    stale_handlers.handle_cmd_map = _stale_handle_cmd_map
    stale_handlers.handle_cmd_unbind = _stale_handle_cmd_unbind
    stale_handlers.handle_share_link = _stale_handle_share_link
    stale_handlers.handle_share_without_tmdb = _stale_handle_share_without_tmdb
    stale_callbacks.process_pick_callback = _stale_process_pick_callback
    stale_resolve.handle_share_link = _stale_handle_resolve
    stale_resolve.handle_share_without_tmdb = _stale_handle_resolve
    stale_command_flow = ModuleType("stale_command_flow")
    share_pkg.handlers = stale_handlers
    share_pkg.callbacks = stale_callbacks
    share_pkg.command_flow = stale_command_flow
    share_pkg.resolve = stale_resolve

    live_callbacks = ModuleType("tg_bot.features.share.callbacks")
    live_command_flow = ModuleType("tg_bot.features.share.command_flow")
    live_resolve = ModuleType("tg_bot.features.share.resolve")

    async def _live_run_map_command(*args, **kwargs):
        seen.append("live-map")
        return {"args": args, "kwargs": kwargs}

    async def _live_run_unbind_command(*args, **kwargs):
        seen.append("live-unbind")
        return {"args": args, "kwargs": kwargs}

    async def _live_handle_share_link(*args, **kwargs):
        seen.append("live-link")
        return {"args": args, "kwargs": kwargs}

    async def _live_handle_share_without_tmdb(*args, **kwargs):
        seen.append("live-no-tmdb")
        return {"args": args, "kwargs": kwargs}

    async def _live_process_pick_callback(*args, **kwargs):
        seen.append("live-pick")
        return {"args": args, "kwargs": kwargs}

    live_callbacks.process_pick_callback = _live_process_pick_callback
    live_command_flow.run_map_command = _live_run_map_command
    live_command_flow.run_unbind_command = _live_run_unbind_command
    live_resolve.handle_share_link = _live_handle_share_link
    live_resolve.handle_share_without_tmdb = _live_handle_share_without_tmdb
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.handlers", stale_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.callbacks", live_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.command_flow", live_command_flow)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve", live_resolve)

    package_module = ModuleType("tg_bot.features.share")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.share"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.handlers = stale_handlers
    package_module.callbacks = stale_callbacks
    package_module.resolve = stale_resolve
    monkeypatch.setitem(sys_modules, "tg_bot.features.share", package_module)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    map_result = asyncio.run(package_module.handle_cmd_map(1, ["a"]))
    unbind_result = asyncio.run(package_module.handle_cmd_unbind(2, ["b"]))
    link_result = asyncio.run(package_module.handle_share_link(3, 4, "https://demo"))
    no_tmdb_result = asyncio.run(package_module.handle_share_without_tmdb(5, 6, "https://demo"))
    pick_result = asyncio.run(package_module.process_pick_callback({"token": "demo"}))

    assert seen == ["live-map", "live-unbind", "live-link", "live-no-tmdb", "live-pick"]
    assert map_result["args"] == (1, ["a"])
    assert "logger" in map_result["kwargs"]
    assert unbind_result["args"] == (2, ["b"])
    assert "logger" in unbind_result["kwargs"]
    assert link_result["args"] == (3, 4, "https://demo")
    assert no_tmdb_result["args"] == (5, 6, "https://demo")
    assert pick_result["args"] == ({"token": "demo"},)
