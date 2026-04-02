from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/account/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_account_handlers_send_panel_uses_live_runtime_modules_without_service_facade(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, tuple, dict]] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    account_pkg = _make_package("tg_bot.features.account")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    forward_bridge_pkg = _make_package("forward_bridge")
    integrations_pkg = _make_package("integrations")
    cloud115_pkg = _make_package("integrations.cloud115")
    ports_pkg = _make_package("ports")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
    )

    http_client_module = ModuleType("forward_bridge.http_client")
    http_client_module.MEDIAHELP_TOKEN_TIME = 1710000000.0
    http_client_module.have_token = lambda: True
    forward_bridge_pkg.http_client = http_client_module

    client_module = ModuleType("integrations.cloud115.client")

    class _Cloud115Client:
        def __init__(self, cookie):
            self.cookie = cookie

        async def get_downpath(self, force_refresh=False):
            assert force_refresh is True
            return ["目录 A", "目录 B"]

        async def close(self):
            return None

    client_module.Cloud115Client = _Cloud115Client

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        MEDIAHELP_TOKEN="token-1",
        CLOUD115_COOKIE="cookie-1",
        CLOUD115_DIR_MODE="default",
        CLOUD115_TARGET_WP_PATH_ID="",
        CLOUD115_TARGET_WP_PATH_NAME="",
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _fake_edit(*args, **kwargs):
        calls.append(("edit", args, kwargs))

    async def _fake_send(*args, **kwargs):
        calls.append(("send", args, kwargs))

    tg_bot_api_module.tg_edit_message_kb = _fake_edit
    tg_bot_api_module.tg_send_message = _fake_send

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc-v2:", MENU="menu-v2:")

    service_module = ModuleType("tg_bot.features.account.service")

    async def _unexpected_send_account_panel(*_args, **_kwargs):
        raise AssertionError("不应命中 account.service.send_account_panel 兼容壳")

    service_module.send_account_panel = _unexpected_send_account_panel

    handlers = ModuleType("tg_bot.features.account.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.account"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.account": account_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "forward_bridge": forward_bridge_pkg,
        "integrations": integrations_pkg,
        "integrations.cloud115": cloud115_pkg,
        "ports": ports_pkg,
        "core": core_pkg,
        "core.logging": logging_module,
        "forward_bridge.http_client": http_client_module,
        "integrations.cloud115.client": client_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.account.service": service_module,
        "tg_bot.features.account.handlers": handlers,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    account_pkg.service = ModuleType("stale_service_alias")

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    asyncio.run(handlers.send_account_panel(chat_id=101, user_id=202, edit_message_id=303))

    assert len(calls) == 1
    assert calls[0][0] == "edit"
    assert calls[0][1][0:2] == (101, 303)

    text = calls[0][1][2]
    reply_markup = calls[0][2]["reply_markup"]

    assert "🧾 账号信息" in text
    assert "MediaHelp：✅ 已登录（最近更新：" in text
    assert "115：✅ 已登录（离线目录：115 默认目录）" in text
    assert reply_markup["inline_keyboard"][0][0]["callback_data"] == "acc-v2:mh"
    assert reply_markup["inline_keyboard"][0][1]["callback_data"] == "acc-v2:115"
    assert reply_markup["inline_keyboard"][1][0]["callback_data"] == "acc-v2:refresh"
    assert reply_markup["inline_keyboard"][1][1]["callback_data"] == "menu-v2:go:main"


def test_account_handlers_source_does_not_keep_service_helper_for_send_panel() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.account.service")' not in source
    assert 'import_module("ports.settings_provider")' in source
    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("forward_bridge.http_client")' in source
    assert 'import_module("integrations.cloud115.client")' in source
    assert 'import_module("tg_bot.callbacks.prefixes")' in source
    assert "async def send_account_panel" in source
