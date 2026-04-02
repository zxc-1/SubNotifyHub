from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
QR_LOGIN_PATH = ROOT / "tg_bot/features/cloud115/qr_login.py"
PERSISTENCE_PATH = ROOT / "tg_bot/features/cloud115/persistence.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeSessionManager:
    def __init__(self) -> None:
        self.pop_calls: list[tuple[str, str]] = []

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        return f"{scope}-{kwargs.get('token', 'x')}"

    def pop(self, scope: str, token: str):  # type: ignore[no-untyped-def]
        self.pop_calls.append((scope, token))
        return None


def _load_qr_login_with_live_persistence(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]], _FakeSessionManager]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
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
        events.append(("delete", {"args": args, "kwargs": kwargs}))
        return None

    tg_bot_api_module.tg_delete_message = _delete_message

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    stale_service = ModuleType("stale_service")
    stale_service._QR_META_SCOPE = "stale-qr-scope"
    stale_service.QR_SESSIONS = {}
    stale_service.logger = object()

    def _stale_get_settings():
        raise AssertionError("不应命中 stale cloud115.service.get_settings")

    class _StaleCloud115Client:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("不应命中 stale cloud115.service.Cloud115Client")

    stale_service.get_settings = _stale_get_settings
    stale_service.Cloud115Client = _StaleCloud115Client

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._QR_META_SCOPE = "live-qr-scope"
    live_service.QR_SESSIONS = {}
    live_service.logger = object()

    async def _send_message(chat_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("send-message", {"chat_id": chat_id, "text": text}))
        return None

    async def _edit_caption(chat_id: int, message_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "edit-caption",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "reply_markup": reply_markup,
                },
            )
        )
        return None

    live_service.tg_send_message = _send_message
    live_service.tg_edit_message_caption_kb = _edit_caption
    tg_bot_api_module.tg_send_message = _send_message
    tg_bot_api_module.tg_edit_message_caption_kb = _edit_caption

    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    def _current_cookie_v2():
        events.append(("current-cookie", None))
        return "UID=1;CID=2"

    async def _verify_cookie_v2(cookie: str):
        events.append(("verify-cookie", cookie))
        return True, "OK"

    live_persistence.current_cloud115_cookie = _current_cookie_v2
    live_persistence.verify_cloud115_cookie_async = _verify_cookie_v2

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
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.persistence": live_persistence,
        "tg_bot.features.cloud115.qr_login": qr_login,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, events, session_manager


def test_cloud115_qr_login_cookie_success_uses_direct_live_persistence_helpers(monkeypatch) -> None:
    qr_login, events, session_manager = _load_qr_login_with_live_persistence(monkeypatch)

    async def _fake_clear_keyboard(chat_id: int, message_id: int, *, detail_message: str) -> None:
        events.append(("clear-keyboard", {"chat_id": chat_id, "message_id": message_id, "detail_message": detail_message}))

    async def _fake_delete_message(chat_id: int, message_id: int, *, detail_message: str) -> bool:
        events.append(("delete-message", {"chat_id": chat_id, "message_id": message_id, "detail_message": detail_message}))
        return True

    monkeypatch.setattr(qr_login, "_safe_clear_keyboard", _fake_clear_keyboard)
    monkeypatch.setattr(qr_login, "_safe_delete_message", _fake_delete_message)

    asyncio.run(qr_login._handle_qr_cookie_success(chat_id=11, message_id=22, uid="uid-1", cookie="UID=1; CID=2"))

    assert ("current-cookie", None) in events
    assert ("verify-cookie", "UID=1;CID=2") in events
    assert ("send-message", {"chat_id": 11, "text": "✅ 登录成功，Cookie 已保存并验证可用"}) in events
    assert session_manager.pop_calls == [("115qrmeta", "uid-1")]


def test_cloud115_qr_login_and_persistence_sources_use_direct_cookie_verify_helpers() -> None:
    qr_source = QR_LOGIN_PATH.read_text(encoding="utf-8")
    persistence_source = PERSISTENCE_PATH.read_text(encoding="utf-8")

    assert "_persistence_module().current_cloud115_cookie()" in qr_source
    assert "return await _persistence_module().verify_cloud115_cookie_async(cookie)" in qr_source
    assert "core.Cloud115Client(cookie)" not in qr_source
    assert "settings = core.get_settings()" not in qr_source

    assert "def current_cloud115_cookie() -> str:" in persistence_source
    assert "async def verify_cloud115_cookie_async(cookie: str) -> tuple[bool, str]:" in persistence_source
