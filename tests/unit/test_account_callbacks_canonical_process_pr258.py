from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/account/callbacks.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_account_callbacks_process_callback_uses_live_runtime_modules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    calls: list[tuple[str, int, int, int | None]] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    account_pkg = _make_package("tg_bot.features.account")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
    )

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc:", MENU="menu:")

    handlers_module = ModuleType("tg_bot.features.account.handlers")

    async def _fake_send_account_panel(chat_id, user_id, *, edit_message_id=None):
        calls.append(("panel", chat_id, user_id, edit_message_id))

    async def _fake_send_mediahelp_detail(chat_id, user_id, *, edit_message_id=None):
        calls.append(("mh", chat_id, user_id, edit_message_id))

    async def _fake_send_cloud115_detail(chat_id, user_id, *, edit_message_id=None):
        calls.append(("115", chat_id, user_id, edit_message_id))

    handlers_module.send_account_panel = _fake_send_account_panel
    handlers_module.send_mediahelp_detail = _fake_send_mediahelp_detail
    handlers_module.send_cloud115_detail = _fake_send_cloud115_detail

    service_module = ModuleType("tg_bot.features.account.service")

    async def _unexpected_process_account_callback(*_args, **_kwargs):
        raise AssertionError("不应再命中 account.service.process_account_callback 兼容壳")

    async def _unexpected_send_mediahelp_detail(*_args, **_kwargs):
        raise AssertionError("不应再命中 account.service.send_mediahelp_detail 兼容壳")

    async def _unexpected_send_cloud115_detail(*_args, **_kwargs):
        raise AssertionError("不应再命中 account.service.send_cloud115_detail 兼容壳")

    service_module.process_account_callback = _unexpected_process_account_callback
    service_module.send_mediahelp_detail = _unexpected_send_mediahelp_detail
    service_module.send_cloud115_detail = _unexpected_send_cloud115_detail

    callbacks_module = ModuleType("tg_bot.features.account.callbacks")
    callbacks_module.__file__ = str(CALLBACKS_PATH)
    callbacks_module.__package__ = "tg_bot.features.account"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.account": account_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.account.handlers": handlers_module,
        "tg_bot.features.account.service": service_module,
        "tg_bot.features.account.callbacks": callbacks_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks_module.__dict__)

    prefixes_module.CBPrefix = SimpleNamespace(ACC="account_new:", MENU="menu_new:")

    for action in ("refresh", "back", "", "unknown"):
        asyncio.run(
            callbacks_module.process_account_callback(
                {
                    "data": f"account_new:{action}",
                    "message": {"chat": {"id": 1}, "message_id": 2},
                    "from": {"id": 3},
                }
            )
        )

    asyncio.run(
        callbacks_module.process_account_callback(
            {
                "data": "account_new:mh",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )
    asyncio.run(
        callbacks_module.process_account_callback(
            {
                "data": "account_new:115",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert calls == [
        ("panel", 1, 3, 2),
        ("panel", 1, 3, 2),
        ("panel", 1, 3, 2),
        ("panel", 1, 3, 2),
        ("mh", 1, 3, 2),
        ("115", 1, 3, 2),
    ]


def test_account_callbacks_source_owns_process_logic_but_keeps_detail_runtime_delegates() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.account.handlers")' in source
    assert 'import_module("tg_bot.features.account.service")' not in source
    assert 'import_module("core.logging")' in source
    assert "async def process_account_callback" in source
    assert 'if name == "process_account_callback"' not in source
    assert "def _service_module" not in source
    assert "act = data[len(_acc_cb_prefix()) :]" in source
    assert "await _handlers_module().send_account_panel(" in source
    assert "await _handlers_module().send_mediahelp_detail(" in source
    assert "await _handlers_module().send_cloud115_detail(" in source
