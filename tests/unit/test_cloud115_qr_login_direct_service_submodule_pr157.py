from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
QR_LOGIN_PATH = ROOT / "tg_bot/features/cloud115/qr_login.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeSessionManager:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, object]] = []

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return f"token-{len(self.create_calls)}"


def _load_qr_login_with_fake_modules(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]]]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    env_utils_module = ModuleType("core.env_utils")
    env_utils_module.env_str = lambda *_args, **_kwargs: ""

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )
    logging_module.log_run = lambda *_args, **_kwargs: None
    logging_module.log_ok = lambda *_args, **_kwargs: None

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _delete_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("delete", args))
        return None

    tg_bot_api_module.tg_delete_message = _delete_message

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_QR="live-qr:", C115_QRSEL="live-qrsel:")

    stale_service = ModuleType("stale_service")
    stale_service._QR_CB_PREFIX = "package-stale-qr:"
    stale_service._QRSEL_CB_PREFIX = "package-stale-qrsel:"
    stale_service._QRSEL_META_SCOPE = "stale-qrsel-scope"
    stale_service._QRSEL_META_TTL_SEC = 111

    async def _stale_send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("stale-send", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return 901

    async def _stale_edit_message_clear_kb(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("stale-edit-clear", {"chat_id": chat_id, "message_id": message_id, "text": text}))
        return None

    stale_service.tg_send_message_ret = _stale_send_message_ret
    stale_service.tg_edit_message_clear_kb = _stale_edit_message_clear_kb

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._QR_CB_PREFIX = "service-stale-qr:"
    live_service._QRSEL_CB_PREFIX = "service-stale-qrsel:"
    live_service._QRSEL_META_SCOPE = "live-qrsel-scope"
    live_service._QRSEL_META_TTL_SEC = 222

    async def _live_send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("live-send", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return 456

    async def _live_edit_message_clear_kb(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("live-edit-clear", {"chat_id": chat_id, "message_id": message_id, "text": text}))
        return None

    live_service.tg_send_message_ret = _live_send_message_ret
    live_service.tg_edit_message_clear_kb = _live_edit_message_clear_kb
    tg_bot_api_module.tg_send_message_ret = _live_send_message_ret
    tg_bot_api_module.tg_edit_message_clear_kb = _live_edit_message_clear_kb

    live_login = ModuleType("tg_bot.features.cloud115.login")
    live_login.current_qrcode_login_app = lambda: "ios"

    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    qr_login.__file__ = str(QR_LOGIN_PATH)
    qr_login.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.env_utils": env_utils_module,
        "core.logging": logging_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.login": live_login,
        "tg_bot.features.cloud115.qr_login": qr_login,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, session_manager, events


def test_cloud115_qr_login_uses_live_service_submodule(monkeypatch) -> None:
    qr_login, session_manager, events = _load_qr_login_with_fake_modules(monkeypatch)

    assert qr_login._parse_qr_action("live-qr:poll:uid-1") == ("poll", "uid-1")
    assert qr_login._parse_qr_action("package-stale-qr:poll:uid-2") == ("", "")
    assert qr_login._parse_qr_action("service-stale-qr:poll:uid-3") == ("", "")
    assert qr_login._parse_qrsel_action("live-qrsel:pick:token-1:web") == ("pick", "token-1", "web")
    assert qr_login._parse_qrsel_action("package-stale-qrsel:pick:token-2:web") == ("", "", "")
    assert qr_login._parse_qrsel_action("service-stale-qrsel:pick:token-3:web") == ("", "", "")

    asyncio.run(qr_login.handle_cloud115_qrcode_login(chat_id=11, user_id=22))

    assert events[0][0] == "live-send"
    reply_markup = events[0][1]["reply_markup"]
    assert reply_markup["inline_keyboard"][0][0]["callback_data"].startswith("live-qrsel:pick:")
    assert reply_markup["inline_keyboard"][-1][0]["callback_data"].startswith("live-qrsel:cancel:")
    assert session_manager.create_calls[0]["scope"] == "115qrsmeta"
    assert session_manager.create_calls[0]["ttl_sec"] == 600
    assert session_manager.create_calls[0]["data"] == {
        "chat_id": 11,
        "message_id": 456,
        "user_id": 22,
        "default_app": "ios",
    }

    asyncio.run(qr_login._handle_qr_meta_missing(11, 456))

    assert events[1] == (
        "live-edit-clear",
        {
            "chat_id": 11,
            "message_id": 456,
            "text": "⏱️ 会话已过期，请重新发送 /115login 获取二维码",
        },
    )


def test_cloud115_qr_login_source_uses_live_service_proxy() -> None:
    source = QR_LOGIN_PATH.read_text(encoding="utf-8")

    assert "from . import service as core" not in source
    assert 'import_module("tg_bot.features.cloud115.login")' in source
    assert 'import_module("integrations.cloud115.qrcode")' in source
    assert "_Cloud115ServiceProxy" not in source
