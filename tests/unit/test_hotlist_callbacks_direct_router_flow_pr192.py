from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/hotlist/callbacks.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_hotlist_callbacks_use_direct_live_router_flow_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hotlist_pkg = _make_package("tg_bot.features.hotlist")

    stale_ui_handlers = ModuleType("tg_bot.features.hotlist.ui_handlers")

    async def _stale_handle(_cb):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 stale hotlist.ui_handlers.handle_hotlist_callback")

    stale_ui_handlers.handle_hotlist_callback = _stale_handle

    live_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")

    async def _live_handle(cb):  # type: ignore[no-untyped-def]
        return ("live-callback", cb)

    live_flow.handle_hotlist_callback = _live_handle

    callbacks = ModuleType("tg_bot.features.hotlist.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.hotlist"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.ui_handlers": stale_ui_handlers,
        "tg_bot.features.hotlist.ui_router_flow": live_flow,
        "tg_bot.features.hotlist.callbacks": callbacks,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    hotlist_pkg.ui_handlers = stale_ui_handlers
    hotlist_pkg.ui_router_flow = live_flow

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)

    assert asyncio.run(callbacks.handle_hotlist_callback({"data": "hotlist:menu"})) == (
        "live-callback",
        {"data": "hotlist:menu"},
    )


def test_hotlist_callbacks_source_does_not_keep_ui_handlers_helper() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.hotlist.ui_handlers")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source
