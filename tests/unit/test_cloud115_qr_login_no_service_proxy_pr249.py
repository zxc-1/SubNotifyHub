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
        self.pop_calls: list[tuple[str, str]] = []

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return f"token-{len(self.create_calls)}"

    def pop(self, scope: str, token: str) -> None:
        self.pop_calls.append((scope, token))


def _load_qr_login_without_service_proxy(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, ModuleType]:
    sys_modules = __import__("sys").modules

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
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

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_QR="live-qr:", C115_QRSEL="live-qrsel:")

    stale_service = ModuleType("stale_service")
    stale_service._QR_META_SCOPE = "package-stale-qr-scope"
    stale_service._QRSEL_META_SCOPE = "package-stale-qrsel-scope"
    stale_service._QR_META_TTL_SEC = 111
    stale_service._QRSEL_META_TTL_SEC = 222
    stale_service.QR_SESSIONS = {"uid-1": {"app": "ios"}}

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._QR_META_SCOPE = "service-stale-qr-scope"
    live_service._QRSEL_META_SCOPE = "service-stale-qrsel-scope"
    live_service._QR_META_TTL_SEC = 333
    live_service._QRSEL_META_TTL_SEC = 444
    live_service.QR_SESSIONS = {"uid-1": {"app": "ios"}}

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        return 456

    async def _send_photo_ret(chat_id: int, png: bytes, *, caption: str, reply_markup=None):  # type: ignore[no-untyped-def]
        return 654

    async def _delete_message(*_args, **_kwargs):
        return None

    async def _send_message(*_args, **_kwargs):
        return None

    async def _clear_keyboard(*_args, **_kwargs):
        return None

    async def _edit_message_caption_kb(*_args, **_kwargs):
        return None

    async def _edit_message_clear_kb(*_args, **_kwargs):
        return None

    async def _answer_callback(*_args, **_kwargs):
        return None

    tg_bot_api_module.tg_send_message_ret = _send_message_ret
    tg_bot_api_module.tg_send_photo_ret = _send_photo_ret
    tg_bot_api_module.tg_delete_message = _delete_message
    tg_bot_api_module.tg_send_message = _send_message
    tg_bot_api_module.tg_clear_keyboard = _clear_keyboard
    tg_bot_api_module.tg_edit_message_caption_kb = _edit_message_caption_kb
    tg_bot_api_module.tg_edit_message_clear_kb = _edit_message_clear_kb
    tg_bot_api_module.tg_answer_callback = _answer_callback

    live_login = ModuleType("tg_bot.features.cloud115.login")
    live_login.current_qrcode_login_app = lambda: "ios"

    async def _start_qrcode_login(*args, **kwargs):
        return {"uid": "uid-live", "qr_png_base64": "cW5n"}

    live_login.start_qrcode_login = _start_qrcode_login

    qrcode_module = ModuleType("integrations.cloud115.qrcode")
    qrcode_module.QR_SESSIONS = {"uid-1": {"app": "ios"}}

    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    qr_login.__file__ = str(QR_LOGIN_PATH)
    qr_login.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.env_utils": env_utils_module,
        "core.logging": logging_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.qrcode": qrcode_module,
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
    return qr_login, session_manager, qrcode_module


def test_cloud115_qr_login_uses_local_scope_constants_and_direct_qrcode_module(monkeypatch) -> None:
    qr_login, session_manager, qrcode_module = _load_qr_login_without_service_proxy(monkeypatch)

    asyncio.run(qr_login.handle_cloud115_qrcode_login(chat_id=11, user_id=22))
    asyncio.run(qr_login._send_cloud115_qrcode(chat_id=11, user_id=22, app="web"))
    asyncio.run(qr_login._handle_qr_cancel(11, 22, "uid-1"))

    assert session_manager.create_calls[0]["scope"] == "115qrsmeta"
    assert session_manager.create_calls[0]["ttl_sec"] == 600
    assert session_manager.create_calls[1]["scope"] == "115qrmeta"
    assert session_manager.create_calls[1]["ttl_sec"] == 1200
    assert session_manager.pop_calls == [("115qrmeta", "uid-1")]
    assert qrcode_module.QR_SESSIONS == {}


def test_cloud115_qr_login_source_drops_dead_service_proxy() -> None:
    source = QR_LOGIN_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "_Cloud115ServiceProxy" not in source
    assert "core = _Cloud115ServiceProxy()" not in source
    assert 'import_module("integrations.cloud115.qrcode")' in source
