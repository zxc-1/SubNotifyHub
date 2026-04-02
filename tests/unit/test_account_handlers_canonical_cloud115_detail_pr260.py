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


def test_account_handlers_send_cloud115_detail_uses_live_runtime_modules_without_service_facade(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, tuple, dict]] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    account_pkg = _make_package("tg_bot.features.account")
    callbacks_pkg = _make_package("tg_bot.callbacks")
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

    client_module = ModuleType("integrations.cloud115.client")

    class _Cloud115Client:
        def __init__(self, cookie):
            self.cookie = cookie

        async def get_downpath(self, force_refresh=False):
            assert force_refresh is True
            return ["目录 A", "目录 B"]

        async def get_storage_info(self):
            return {"data": {"used": "100 GiB", "total": "200 GiB"}}

        async def get_quota_package_info(self):
            return {
                "data": {
                    "package": {
                        "vip": {
                            "name": "VIP",
                            "count": 1500,
                            "used": 989,
                            "surplus": 511,
                        }
                    }
                }
            }

        async def close(self):
            return None

    client_module.Cloud115Client = _Cloud115Client

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        CLOUD115_COOKIE="cookie-1",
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

    async def _unexpected_send_cloud115_detail(*_args, **_kwargs):
        raise AssertionError("不应命中 account.service.send_cloud115_detail 兼容壳")

    service_module.send_cloud115_detail = _unexpected_send_cloud115_detail

    handlers = ModuleType("tg_bot.features.account.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.account"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.account": account_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "integrations": integrations_pkg,
        "integrations.cloud115": cloud115_pkg,
        "ports": ports_pkg,
        "core": core_pkg,
        "core.logging": logging_module,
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

    asyncio.run(handlers.send_cloud115_detail(chat_id=101, user_id=202, edit_message_id=303))

    assert len(calls) == 1
    assert calls[0][0] == "edit"
    assert calls[0][1][0:2] == (101, 303)

    text = calls[0][1][2]
    reply_markup = calls[0][2]["reply_markup"]

    assert "📥 115 详情" in text
    assert "- 已配置 cookie：是" in text
    assert "- 登录状态：✅ OK" in text
    assert "- 验证信息：OK" in text
    assert "- 📁 目录列表：2 项" in text
    assert "- 存储：100 GiB/200 GiB (50.00%)" in text
    assert "- 云下载：总量 1500，已用 989，剩余 511" in text
    assert "提示：如果失效，请先 /115login 刷新。" in text
    assert reply_markup["inline_keyboard"][0][0]["callback_data"] == "acc-v2:back"
    assert reply_markup["inline_keyboard"][0][1]["callback_data"] == "menu-v2:go:main"


def test_account_handlers_source_does_not_keep_service_helper_for_cloud115_detail() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.account.service")' not in source
    assert 'import_module("integrations.cloud115.client")' in source
    assert 'import_module("ports.settings_provider")' in source
    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.callbacks.prefixes")' in source
    assert "async def send_cloud115_detail" in source
