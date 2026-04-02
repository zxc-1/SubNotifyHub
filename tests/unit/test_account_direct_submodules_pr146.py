from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/account/callbacks.py"
HANDLERS_PATH = ROOT / "tg_bot/features/account/handlers.py"
VIEWS_PATH = ROOT / "tg_bot/features/account/views.py"
PACKAGE_PATH = ROOT / "tg_bot/features/account/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_account_shims_use_direct_service_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    account_pkg = _make_package("tg_bot.features.account")

    stale_service = ModuleType("stale_account_service")
    stale_service.ACC_CB_PREFIX = object()
    stale_service.process_account_callback = object()
    stale_service.send_account_panel = object()
    stale_service.mediahelp_need_config_or_relogin_msg = object()

    live_service = ModuleType("tg_bot.features.account.service")
    live_prefix = object()
    live_panel = object()
    live_msg = object()
    live_service.ACC_CB_PREFIX = live_prefix
    live_service.process_account_callback = object()
    live_service.send_account_panel = live_panel
    live_service.send_mediahelp_detail = object()
    live_service.send_cloud115_detail = object()
    live_service.mediahelp_need_config_or_relogin_msg = live_msg

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(MEDIAHELP_TOKEN="")
    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc-v2:", MENU="menu-v2:")

    callbacks = ModuleType("tg_bot.features.account.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.account"

    handlers = ModuleType("tg_bot.features.account.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.account"

    views = ModuleType("tg_bot.features.account.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.account"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account", account_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.service", live_service)
    monkeypatch.setitem(sys_modules, "ports.settings_provider", settings_provider)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.callbacks", callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.handlers", handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.views", views)
    account_pkg.service = stale_service

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)

    assert callbacks.ACC_CB_PREFIX == "acc-v2:"
    assert callbacks.process_account_callback is not live_service.process_account_callback
    assert callable(callbacks.process_account_callback)
    assert handlers.send_account_panel is not live_panel
    assert callable(handlers.send_account_panel)
    assert handlers.send_mediahelp_detail is not live_service.send_mediahelp_detail
    assert callable(handlers.send_mediahelp_detail)
    assert handlers.send_cloud115_detail is not live_service.send_cloud115_detail
    assert callable(handlers.send_cloud115_detail)
    assert views.mediahelp_need_config_or_relogin_msg() == "❌ 未配置 MediaHelp TOKEN（从未登录/未写入），请先在 UI 里登录"


def test_account_package_uses_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")

    stale_callbacks = ModuleType("stale_callbacks")
    stale_handlers = ModuleType("stale_handlers")
    stale_views = ModuleType("stale_views")
    stale_service = ModuleType("stale_service")

    async def _stale_process_account_callback(*_args, **_kwargs):
        return "stale-callback"

    async def _stale_send_account_panel(*_args, **_kwargs):
        return "stale-panel"

    def _stale_relogin_msg() -> str:
        return "stale-msg"

    stale_callbacks.process_account_callback = _stale_process_account_callback
    stale_views.mediahelp_need_config_or_relogin_msg = _stale_relogin_msg
    stale_handlers.send_account_panel = _stale_send_account_panel
    stale_service.ACC_CB_PREFIX = "stale-prefix"
    stale_service.process_account_callback = _stale_process_account_callback
    stale_service.send_account_panel = _stale_send_account_panel

    live_callbacks = ModuleType("tg_bot.features.account.callbacks")
    live_handlers = ModuleType("tg_bot.features.account.handlers")
    live_views = ModuleType("tg_bot.features.account.views")
    live_service = ModuleType("tg_bot.features.account.service")

    async def _live_process_account_callback(*args, **kwargs):
        return {"args": args, "kwargs": kwargs, "source": "live-callback"}

    async def _live_send_account_panel(*args, **kwargs):
        return {"args": args, "kwargs": kwargs, "source": "live-panel"}

    def _live_relogin_msg() -> str:
        return "live-msg"

    live_callbacks.ACC_CB_PREFIX = "live-prefix"
    live_callbacks.process_account_callback = _live_process_account_callback
    live_handlers.send_account_panel = _live_send_account_panel
    live_views.mediahelp_need_config_or_relogin_msg = _live_relogin_msg

    async def _unexpected_live_process_account_callback(*_args, **_kwargs):
        raise AssertionError("不应命中 live account.service callback")

    async def _unexpected_live_send_account_panel(*_args, **_kwargs):
        raise AssertionError("不应命中 live account.service panel")

    def _unexpected_live_relogin_msg() -> str:
        raise AssertionError("不应命中 live account.service relogin msg")

    live_service.ACC_CB_PREFIX = "unexpected-service-prefix"
    live_service.process_account_callback = _unexpected_live_process_account_callback
    live_service.send_account_panel = _unexpected_live_send_account_panel
    live_service.mediahelp_need_config_or_relogin_msg = _unexpected_live_relogin_msg

    package_module = ModuleType("tg_bot.features.account")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.account"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.callbacks = stale_callbacks
    package_module.handlers = stale_handlers
    package_module.views = stale_views
    package_module.service = stale_service

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.callbacks", live_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.views", live_views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.service", live_service)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    callback_result = asyncio.run(package_module.process_account_callback({"id": 1}))
    panel_result = asyncio.run(package_module.send_account_panel(7, 9, edit_message_id=11))
    relogin_result = package_module.mediahelp_need_config_or_relogin_msg()

    assert package_module.ACC_CB_PREFIX == "live-prefix"
    assert callback_result == {"args": ({"id": 1},), "kwargs": {}, "source": "live-callback"}
    assert panel_result == {
        "args": (7, 9),
        "kwargs": {"edit_message_id": 11},
        "source": "live-panel",
    }
    assert relogin_result == "live-msg"
