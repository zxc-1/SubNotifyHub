from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/account/service.py"


def _load_account_service_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    account_pkg = ModuleType("tg_bot.features.account")
    account_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("integrations.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )

    forward_http_client_module = ModuleType("forward_bridge.http_client")
    forward_http_client_module.MEDIAHELP_TOKEN_TIME = 0.0
    forward_http_client_module.have_token = lambda: False

    forward_bridge_pkg.http_client = forward_http_client_module

    client_module = ModuleType("integrations.cloud115.client")

    class _Cloud115Client:
        def __init__(self, cookie):
            self.cookie = cookie

        async def get_downpath(self, force_refresh=False):
            del force_refresh
            return []

        async def close(self):
            return None

    client_module.Cloud115Client = _Cloud115Client

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        MEDIAHELP_TOKEN="",
        MEDIAHELP_BASE="",
        FORWARD_BRIDGE_TOKEN_TTL=29 * 86400,
        CLOUD115_COOKIE="",
        CLOUD115_DIR_MODE="default",
        CLOUD115_TARGET_WP_PATH_ID="",
        CLOUD115_TARGET_WP_PATH_NAME="",
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc:", MENU="menu:")

    module = ModuleType("tg_bot.features.account.service")
    module.__file__ = str(SERVICE_PATH)
    module.__package__ = "tg_bot.features.account"

    sys_modules = __import__("sys").modules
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
        "forward_bridge.http_client": forward_http_client_module,
        "integrations.cloud115.client": client_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.account.service": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def test_account_service_prefix_exports_follow_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module = _load_account_service_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(ACC="account_new:", MENU="menu_new:")

    assert module.ACC_CB_PREFIX == "account_new:"
    assert module._ACC_CB_PREFIX == "account_new:"


def test_account_service_process_callback_delegates_to_live_callbacks_submodule(monkeypatch) -> None:
    module, _ = _load_account_service_with_fake_prefix_modules(monkeypatch)
    calls: list[dict] = []
    callbacks_module = ModuleType("tg_bot.features.account.callbacks")

    async def _fake_process_account_callback(cb):
        calls.append(cb)
        return {"source": "callbacks", "payload": cb}

    callbacks_module.process_account_callback = _fake_process_account_callback
    monkeypatch.setitem(
        __import__("sys").modules,
        "tg_bot.features.account.callbacks",
        callbacks_module,
    )

    result = asyncio.run(module.process_account_callback({"id": 1, "data": "acc:refresh"}))

    assert result == {"source": "callbacks", "payload": {"id": 1, "data": "acc:refresh"}}
    assert calls == [{"id": 1, "data": "acc:refresh"}]


def test_account_service_send_mediahelp_detail_delegates_to_live_handlers_submodule(monkeypatch) -> None:
    module, _ = _load_account_service_with_fake_prefix_modules(monkeypatch)
    calls: list[tuple[tuple, dict]] = []
    handlers_module = ModuleType("tg_bot.features.account.handlers")

    async def _fake_send_mediahelp_detail(*args, **kwargs):
        calls.append((args, kwargs))
        return {"source": "handlers", "args": args, "kwargs": kwargs}

    handlers_module.send_mediahelp_detail = _fake_send_mediahelp_detail
    monkeypatch.setitem(
        __import__("sys").modules,
        "tg_bot.features.account.handlers",
        handlers_module,
    )

    result = asyncio.run(module.send_mediahelp_detail(7, 9, edit_message_id=11))

    assert result == {
        "source": "handlers",
        "args": (7, 9),
        "kwargs": {"edit_message_id": 11},
    }
    assert calls == [((7, 9), {"edit_message_id": 11})]


def test_account_service_send_cloud115_detail_delegates_to_live_handlers_submodule(monkeypatch) -> None:
    module, _ = _load_account_service_with_fake_prefix_modules(monkeypatch)
    calls: list[tuple[tuple, dict]] = []
    handlers_module = ModuleType("tg_bot.features.account.handlers")

    async def _fake_send_cloud115_detail(*args, **kwargs):
        calls.append((args, kwargs))
        return {"source": "handlers", "args": args, "kwargs": kwargs}

    handlers_module.send_cloud115_detail = _fake_send_cloud115_detail
    monkeypatch.setitem(
        __import__("sys").modules,
        "tg_bot.features.account.handlers",
        handlers_module,
    )

    result = asyncio.run(module.send_cloud115_detail(7, 9, edit_message_id=11))

    assert result == {
        "source": "handlers",
        "args": (7, 9),
        "kwargs": {"edit_message_id": 11},
    }
    assert calls == [((7, 9), {"edit_message_id": 11})]


def test_account_service_source_does_not_freeze_prefix() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "ACC_CB_PREFIX = CBPrefix.ACC" not in source
    assert "_ACC_CB_PREFIX = ACC_CB_PREFIX" not in source
    assert 'import_module("tg_bot.features.account.callbacks")' in source
    assert "return await _callbacks_module().process_account_callback(cb)" in source
    assert "return await _handlers_module().send_mediahelp_detail(" in source
    assert "return await _handlers_module().send_cloud115_detail(" in source
