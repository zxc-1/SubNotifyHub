from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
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
        self.pop_calls: list[tuple[str, str]] = []

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        return f"{scope}-{kwargs.get('token', 'x')}"

    def pop(self, scope: str, token: str):  # type: ignore[no-untyped-def]
        self.pop_calls.append((scope, token))
        return None


def _load_qr_login_with_live_login_status(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]], _FakeSessionManager]:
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

    class _PassThroughGuard:
        @asynccontextmanager
        async def guard(self, key, *, ttl_sec=90.0):
            del key, ttl_sec
            yield True

    guard_module = ModuleType("tg_bot.common.callback_guard")
    guard_module.CALLBACK_GUARD = _PassThroughGuard()

    stale_service = ModuleType("stale_service")
    stale_service._QR_META_SCOPE = "stale-qr-scope"
    stale_service.QR_SESSIONS = {}
    stale_service.logger = object()
    stale_service.get_settings = lambda: SimpleNamespace(CLOUD115_COOKIE="")

    async def _stale_poll_status(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.poll_qrcode_status")

    async def _stale_exchange_cookie(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.exchange_qrcode_for_cookie")

    stale_service.poll_qrcode_status = _stale_poll_status
    stale_service.exchange_qrcode_for_cookie = _stale_exchange_cookie

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._QR_META_SCOPE = "live-qr-scope"
    live_service.QR_SESSIONS = {}
    live_service.logger = object()
    live_service.get_settings = lambda: SimpleNamespace(CLOUD115_COOKIE="")
    live_service.Cloud115Client = object

    async def _answer_callback(qid: str, text: str):  # type: ignore[no-untyped-def]
        events.append(("answer", {"qid": qid, "text": text}))
        return None

    async def _clear_keyboard(chat_id: int, message_id: int):  # type: ignore[no-untyped-def]
        events.append(("clear-keyboard", {"chat_id": chat_id, "message_id": message_id}))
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

    live_service.tg_answer_callback = _answer_callback
    live_service.tg_clear_keyboard = _clear_keyboard
    live_service.tg_edit_message_caption_kb = _edit_caption
    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_clear_keyboard = _clear_keyboard
    tg_bot_api_module.tg_edit_message_caption_kb = _edit_caption

    live_login = ModuleType("tg_bot.features.cloud115.login")

    async def _poll_status_v2(uid: str):
        events.append(("login-poll", uid))
        return {"phase": "signed"}

    async def _exchange_cookie_v2(uid: str):
        events.append(("login-exchange", uid))
        return "UID=1; CID=2"

    live_login.poll_qrcode_status = _poll_status_v2
    live_login.exchange_qrcode_for_cookie = _exchange_cookie_v2

    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    async def _persist_cookie_v2(cookie: str):
        events.append(("persist-cookie", cookie))
        return True

    live_persistence.persist_cloud115_cookie_async = _persist_cookie_v2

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
        "tg_bot.common.callback_guard": guard_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.login": live_login,
        "tg_bot.features.cloud115.persistence": live_persistence,
        "tg_bot.features.cloud115.qr_login": qr_login,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service
    cloud115_pkg.login = ModuleType("stale_login_alias")
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, events, session_manager


def test_cloud115_qr_login_poll_flow_uses_direct_live_login_submodule(monkeypatch) -> None:
    qr_login, events, session_manager = _load_qr_login_with_live_login_status(monkeypatch)

    async def _fake_cookie_success(chat_id: int, message_id: int, uid: str, cookie: str) -> None:
        events.append(
            (
                "cookie-success",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "uid": uid,
                    "cookie": cookie,
                },
            )
        )

    monkeypatch.setattr(qr_login, "_handle_qr_cookie_success", _fake_cookie_success)

    asyncio.run(qr_login._handle_qr_poll(chat_id=11, message_id=22, qid="qid-1", uid="uid-1"))

    assert ("login-poll", "uid-1") in events
    assert ("login-exchange", "uid-1") in events
    assert ("persist-cookie", "UID=1; CID=2") in events
    assert (
        "cookie-success",
        {
            "chat_id": 11,
            "message_id": 22,
            "uid": "uid-1",
            "cookie": "UID=1; CID=2",
        },
    ) in events
    assert session_manager.pop_calls == []


def test_cloud115_qr_login_and_login_sources_use_direct_login_poll_exchange_helpers() -> None:
    qr_source = QR_LOGIN_PATH.read_text(encoding="utf-8")
    login_source = LOGIN_PATH.read_text(encoding="utf-8")

    assert "await _login_module().poll_qrcode_status(uid)" in qr_source
    assert "await _login_module().exchange_qrcode_for_cookie(uid)" in qr_source
    assert "core.poll_qrcode_status(uid)" not in qr_source
    assert "core.exchange_qrcode_for_cookie(uid)" not in qr_source

    assert "from integrations.cloud115.qrcode import exchange_qrcode_for_cookie as _exchange_qrcode_for_cookie" in login_source
    assert "from integrations.cloud115.qrcode import poll_qrcode_status as _poll_qrcode_status" in login_source
    assert "async def poll_qrcode_status(uid: str)" in login_source
    assert "async def exchange_qrcode_for_cookie(uid: str)" in login_source
