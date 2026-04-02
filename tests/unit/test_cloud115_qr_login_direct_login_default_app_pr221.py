from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
QR_LOGIN_PATH = ROOT / "tg_bot/features/cloud115/qr_login.py"
LOGIN_PATH = ROOT / "tg_bot/features/cloud115/login.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeSessionManager:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, object]] = []

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return f"{scope}-{len(self.create_calls)}"


def _load_qr_login_with_live_login_default_app(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]]]:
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
    logging_module.log_run = lambda *_args, **kwargs: events.append(("log-run", kwargs))
    logging_module.log_ok = lambda *_args, **kwargs: events.append(("log-ok", kwargs))

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _delete_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("delete", {"args": args, "kwargs": kwargs}))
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
    stale_service._QR_META_SCOPE = "stale-qr-scope"
    stale_service._QRSEL_META_SCOPE = "stale-qrsel-scope"
    stale_service._QR_META_TTL_SEC = 111
    stale_service._QRSEL_META_TTL_SEC = 111
    stale_service.logger = object()

    def _stale_get_settings():
        raise AssertionError("不应命中 stale cloud115.service.get_settings")

    stale_service.get_settings = _stale_get_settings

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._QR_CB_PREFIX = "service-stale-qr:"
    live_service._QRSEL_CB_PREFIX = "service-stale-qrsel:"
    live_service._QR_META_SCOPE = "live-qr-scope"
    live_service._QRSEL_META_SCOPE = "live-qrsel-scope"
    live_service._QR_META_TTL_SEC = 222
    live_service._QRSEL_META_TTL_SEC = 333
    live_service.logger = object()

    async def _live_send_message(chat_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("send-message", {"chat_id": chat_id, "text": text}))
        return None

    async def _live_send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send-message-ret", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return 456

    async def _live_send_photo_ret(chat_id: int, png: bytes, *, caption: str, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "send-photo-ret",
                {
                    "chat_id": chat_id,
                    "png": png,
                    "caption": caption,
                    "reply_markup": reply_markup,
                },
            )
        )
        return 654

    live_service.tg_send_message = _live_send_message
    live_service.tg_send_message_ret = _live_send_message_ret
    live_service.tg_send_photo_ret = _live_send_photo_ret
    tg_bot_api_module.tg_send_message = _live_send_message
    tg_bot_api_module.tg_send_message_ret = _live_send_message_ret
    tg_bot_api_module.tg_send_photo_ret = _live_send_photo_ret

    live_login = ModuleType("tg_bot.features.cloud115.login")

    def _current_qrcode_login_app_v2():
        events.append(("current-login-app", None))
        return "ios"

    async def _start_qrcode_login_v2(*args, **kwargs):
        events.append(("login-start", {"args": args, "kwargs": kwargs}))
        return {"uid": "uid-1", "qr_png_base64": "cW5n"}

    live_login.current_qrcode_login_app = _current_qrcode_login_app_v2
    live_login.start_qrcode_login = _start_qrcode_login_v2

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
    cloud115_pkg.login = ModuleType("stale_login_alias")

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, session_manager, events


def test_cloud115_qr_login_uses_direct_live_login_default_app_helper(monkeypatch) -> None:
    qr_login, session_manager, events = _load_qr_login_with_live_login_default_app(monkeypatch)

    asyncio.run(qr_login.handle_cloud115_qrcode_login(chat_id=11, user_id=22))
    asyncio.run(qr_login._send_cloud115_qrcode(chat_id=11, user_id=22))

    assert ("current-login-app", None) in events
    assert ("login-start", {"args": (), "kwargs": {"app": "ios"}}) in events
    assert session_manager.create_calls[0]["scope"] == "115qrsmeta"
    assert session_manager.create_calls[0]["ttl_sec"] == 600
    assert session_manager.create_calls[0]["data"]["default_app"] == "ios"
    assert session_manager.create_calls[1]["scope"] == "115qrmeta"
    assert session_manager.create_calls[1]["ttl_sec"] == 1200
    assert session_manager.create_calls[1]["data"]["app"] == "ios"
    select_payload = next(payload for kind, payload in events if kind == "send-message-ret")
    qr_payload = next(payload for kind, payload in events if kind == "send-photo-ret")
    assert select_payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"].startswith("live-qrsel:pick:")
    assert qr_payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"].startswith("live-qr:poll:")


def test_cloud115_qr_login_default_app_flow_rejects_stale_service_prefixes(monkeypatch) -> None:
    qr_login, _session_manager, _events = _load_qr_login_with_live_login_default_app(monkeypatch)

    assert qr_login._parse_qr_action("package-stale-qr:poll:uid-1") == ("", "")
    assert qr_login._parse_qr_action("service-stale-qr:poll:uid-2") == ("", "")
    assert qr_login._parse_qrsel_action("package-stale-qrsel:pick:token-1:web") == ("", "", "")
    assert qr_login._parse_qrsel_action("service-stale-qrsel:pick:token-2:web") == ("", "", "")


def test_cloud115_qr_login_and_login_sources_use_direct_login_default_app_helper() -> None:
    qr_source = QR_LOGIN_PATH.read_text(encoding="utf-8")
    login_source = LOGIN_PATH.read_text(encoding="utf-8")

    assert "_login_module().current_qrcode_login_app()" in qr_source
    assert "core.get_settings()" not in qr_source
    assert "def current_qrcode_login_app() -> str:" in login_source
