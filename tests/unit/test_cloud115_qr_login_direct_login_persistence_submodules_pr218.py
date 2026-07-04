from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
QR_LOGIN_PATH = ROOT / "tg_bot/features/cloud115/qr_login.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


class _FakeSessionManager:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, object]] = []
        self.pop_calls: list[tuple[str, str]] = []

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return f"token-{len(self.create_calls)}"

    def pop(self, scope: str, token: str):  # type: ignore[no-untyped-def]
        self.pop_calls.append((scope, token))
        return None


def _build_package_modules() -> dict[str, ModuleType]:
    return {
        "core": _make_package("core"),
        "ports": _make_package("ports"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
    }


def _make_logging_module(events: list[tuple[str, object]]) -> ModuleType:
    return _make_module(
        "core.logging",
        get_biz_logger=lambda _name: SimpleNamespace(
            warn_once=lambda *args, **kwargs: None,
            detail=lambda *args, **kwargs: None,
            ok=lambda *args, **kwargs: None,
        ),
        log_run=lambda *_args, **kwargs: events.append(("log-run", kwargs)),
        log_ok=lambda *_args, **kwargs: events.append(("log-ok", kwargs)),
    )


def _make_tg_bot_api_module(events: list[tuple[str, object]]) -> ModuleType:
    module = ModuleType("ports.tg_bot_api")

    async def _delete_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("delete", args))
        return None

    module.tg_delete_message = _delete_message
    return module


def _build_dependency_modules(
    events: list[tuple[str, object]],
    session_manager: _FakeSessionManager,
) -> tuple[dict[str, ModuleType], ModuleType]:
    tg_bot_api_module = _make_tg_bot_api_module(events)

    class _PassThroughGuard:
        @asynccontextmanager
        async def guard(self, key, *, ttl_sec: float = 90.0):
            del key, ttl_sec
            yield True

    modules = {
        "core.env_utils": _make_module(
            "core.env_utils",
            env_str=lambda *_args, **_kwargs: "",
        ),
        "core.logging": _make_logging_module(events),
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common.session_manager": _make_module(
            "tg_bot.common.session_manager",
            SESSION_MANAGER=session_manager,
        ),
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(C115_QR="live-qr:", C115_QRSEL="live-qrsel:"),
        ),
        "tg_bot.common.callback_guard": _make_module(
            "tg_bot.common.callback_guard",
            CALLBACK_GUARD=_PassThroughGuard(),
        ),
    }
    return modules, tg_bot_api_module


def _build_stale_service(events: list[tuple[str, object]]) -> ModuleType:
    stale_service = _make_module(
        "stale_service",
        _QR_CB_PREFIX="stale-qr:",
        _QR_META_SCOPE="stale-qr-scope",
        _QR_META_TTL_SEC=111,
        QR_SESSIONS={},
        logger=object(),
        get_settings=lambda: SimpleNamespace(CLOUD115_QR_APP="android", CLOUD115_COOKIE=""),
    )

    async def _stale_send_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("stale-send-message", {"args": args, "kwargs": kwargs}))
        return None

    async def _stale_send_photo_ret(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("stale-send-photo", {"args": args, "kwargs": kwargs}))
        return 0

    async def _stale_send_message_ret(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("stale-send-message-ret", {"args": args, "kwargs": kwargs}))
        return 0

    async def _stale_answer_callback(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("stale-answer", {"args": args, "kwargs": kwargs}))
        return None

    async def _stale_start_qrcode_login(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service._start_qrcode_login")

    async def _stale_persist_cookie(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.persist_cloud115_cookie_async")

    stale_service.tg_send_message = _stale_send_message
    stale_service.tg_send_photo_ret = _stale_send_photo_ret
    stale_service.tg_send_message_ret = _stale_send_message_ret
    stale_service.tg_answer_callback = _stale_answer_callback
    stale_service._start_qrcode_login = _stale_start_qrcode_login
    stale_service.persist_cloud115_cookie_async = _stale_persist_cookie
    return stale_service


def _build_live_service(
    events: list[tuple[str, object]],
    tg_bot_api_module: ModuleType,
) -> ModuleType:
    live_service = _make_module(
        "tg_bot.features.cloud115.service",
        _QR_CB_PREFIX="live-qr:",
        _QR_META_SCOPE="live-qr-scope",
        _QR_META_TTL_SEC=222,
        QR_SESSIONS={},
        logger=object(),
        get_settings=lambda: SimpleNamespace(CLOUD115_QR_APP="ios", CLOUD115_COOKIE=""),
    )

    async def _live_send_message(chat_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("live-send-message", {"chat_id": chat_id, "text": text}))
        return None

    async def _live_send_photo_ret(chat_id: int, png: bytes, *, caption: str, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "live-send-photo",
                {
                    "chat_id": chat_id,
                    "png": png,
                    "caption": caption,
                    "reply_markup": reply_markup,
                },
            )
        )
        return 456

    async def _live_send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("live-send-message-ret", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return 654

    async def _live_answer_callback(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("live-answer", {"args": args, "kwargs": kwargs}))
        return None

    async def _poll_status(uid: str):
        events.append(("poll-status", uid))
        return {"phase": "signed"}

    async def _exchange_cookie(uid: str):
        events.append(("exchange-cookie", uid))
        return "UID=1; CID=2"

    live_service.tg_send_message = _live_send_message
    live_service.tg_send_photo_ret = _live_send_photo_ret
    live_service.tg_send_message_ret = _live_send_message_ret
    live_service.tg_answer_callback = _live_answer_callback
    live_service.poll_qrcode_status = _poll_status
    live_service.exchange_qrcode_for_cookie = _exchange_cookie
    tg_bot_api_module.tg_send_message = _live_send_message
    tg_bot_api_module.tg_send_photo_ret = _live_send_photo_ret
    tg_bot_api_module.tg_send_message_ret = _live_send_message_ret
    tg_bot_api_module.tg_answer_callback = _live_answer_callback
    return live_service


def _build_live_login(events: list[tuple[str, object]]) -> ModuleType:
    live_login = ModuleType("tg_bot.features.cloud115.login")

    async def _start_qrcode_login(*args, **kwargs):
        events.append(("login-start", {"args": args, "kwargs": kwargs}))
        return {
            "uid": "uid-live",
            "qr_png_base64": "cW5n",
        }

    async def _poll_status(uid: str):
        events.append(("login-poll", uid))
        return {"phase": "signed"}

    async def _exchange_cookie(uid: str):
        events.append(("login-exchange", uid))
        return "UID=1; CID=2"

    def _current_qrcode_login_app():
        events.append(("current-login-app", None))
        return "ios"

    live_login.current_qrcode_login_app = _current_qrcode_login_app
    live_login.start_qrcode_login = _start_qrcode_login
    live_login.poll_qrcode_status = _poll_status
    live_login.exchange_qrcode_for_cookie = _exchange_cookie
    return live_login


def _build_live_persistence(events: list[tuple[str, object]]) -> ModuleType:
    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    async def _persist_cookie(*args, **kwargs):
        events.append(("persist-cookie", {"args": args, "kwargs": kwargs}))
        return True

    live_persistence.persist_cloud115_cookie_async = _persist_cookie
    return live_persistence


def _make_qr_login_module() -> ModuleType:
    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    qr_login.__file__ = str(QR_LOGIN_PATH)
    qr_login.__package__ = "tg_bot.features.cloud115"
    return qr_login


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _attach_stale_aliases(cloud115_pkg: ModuleType, stale_service: ModuleType) -> None:
    cloud115_pkg.service = stale_service
    cloud115_pkg.login = ModuleType("stale_login_alias")
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")


def _load_qr_login_with_live_login_and_persistence(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]], _FakeSessionManager]:
    events: list[tuple[str, object]] = []
    session_manager = _FakeSessionManager()
    package_modules = _build_package_modules()
    dependency_modules, tg_bot_api_module = _build_dependency_modules(events, session_manager)
    qr_login = _make_qr_login_module()
    modules = {
        **package_modules,
        **dependency_modules,
        "tg_bot.features.cloud115.service": _build_live_service(events, tg_bot_api_module),
        "tg_bot.features.cloud115.login": _build_live_login(events),
        "tg_bot.features.cloud115.persistence": _build_live_persistence(events),
        "tg_bot.features.cloud115.qr_login": qr_login,
    }
    _install_modules(monkeypatch, modules)
    _attach_stale_aliases(
        package_modules["tg_bot.features.cloud115"],
        _build_stale_service(events),
    )
    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, events, session_manager


def test_cloud115_qr_login_uses_direct_live_login_and_persistence_submodules(monkeypatch) -> None:
    qr_login, events, session_manager = _load_qr_login_with_live_login_and_persistence(monkeypatch)

    asyncio.run(qr_login._send_cloud115_qrcode(chat_id=11, user_id=22, app="web"))

    assert ("login-start", {"args": (), "kwargs": {"app": "web"}}) in events
    assert session_manager.create_calls[0]["scope"] == "115qrmeta"
    assert session_manager.create_calls[0]["ttl_sec"] == 1200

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

    asyncio.run(qr_login._handle_qr_poll(chat_id=33, message_id=44, qid="qid-1", uid="uid-1"))

    assert ("persist-cookie", {"args": ("UID=1; CID=2",), "kwargs": {}}) in events
    assert (
        "cookie-success",
        {
            "chat_id": 33,
            "message_id": 44,
            "uid": "uid-1",
            "cookie": "UID=1; CID=2",
        },
    ) in events


def test_cloud115_qr_login_source_uses_direct_login_and_persistence_helpers() -> None:
    source = QR_LOGIN_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.login")' in source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert "await _login_module().start_qrcode_login(app=app2)" in source
    assert "await _persistence_module().persist_cloud115_cookie_async(cookie)" in source
    assert "core._start_qrcode_login(app=app2)" not in source
    assert "core.persist_cloud115_cookie_async(cookie)" not in source
