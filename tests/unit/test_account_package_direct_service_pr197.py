from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/account/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_account_package_send_panel_uses_direct_live_handlers_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    live_handlers = ModuleType("tg_bot.features.account.handlers")

    async def _live_send_account_panel(*args, **kwargs):
        return ("live-panel", args, kwargs)

    live_handlers.send_account_panel = _live_send_account_panel

    live_service = ModuleType("tg_bot.features.account.service")

    async def _unexpected_live_send_account_panel(*_args, **_kwargs):
        raise AssertionError("不应命中 live account.service")

    live_service.send_account_panel = _unexpected_live_send_account_panel

    package_module = ModuleType("tg_bot.features.account")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.account"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.handlers = ModuleType("stale_handlers_alias")
    package_module.service = ModuleType("stale_service_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.account", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.service", live_service)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module.send_account_panel(7, 9, edit_message_id=11)) == (
        "live-panel",
        (7, 9),
        {"edit_message_id": 11},
    )


def test_account_package_source_does_not_keep_handlers_helper_for_send_panel() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.account.handlers")' in source
    assert 'import_module("tg_bot.features.account.service")' not in source
    assert "return await _handlers_module().send_account_panel(" in source
