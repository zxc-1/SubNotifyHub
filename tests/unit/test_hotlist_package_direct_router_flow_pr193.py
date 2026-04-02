from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/hotlist/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_hotlist_package_callback_uses_direct_live_router_flow_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    package = ModuleType("tg_bot.features.hotlist")
    package.__file__ = str(PACKAGE_PATH)
    package.__package__ = "tg_bot.features.hotlist"
    package.__path__ = []  # type: ignore[attr-defined]

    stale_callbacks = ModuleType("tg_bot.features.hotlist.callbacks")

    async def _stale_callback(_cb):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 stale hotlist.callbacks.handle_hotlist_callback")

    stale_callbacks.handle_hotlist_callback = _stale_callback

    live_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")

    async def _live_callback(cb):  # type: ignore[no-untyped-def]
        return ("live-callback", cb)

    live_flow.handle_hotlist_callback = _live_callback

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": package,
        "tg_bot.features.hotlist.callbacks": stale_callbacks,
        "tg_bot.features.hotlist.ui_router_flow": live_flow,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package.callbacks = stale_callbacks
    package.ui_router_flow = live_flow

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package.__dict__)

    assert asyncio.run(package.handle_hotlist_callback({"data": "hotlist:menu"})) == (
        "live-callback",
        {"data": "hotlist:menu"},
    )


def test_hotlist_package_source_does_not_keep_callbacks_helper_for_callback_wrapper() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.hotlist.callbacks")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source
