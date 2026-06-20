from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
QR_LOGIN_PATH = ROOT / "tg_bot/features/cloud115/qr_login.py"


def _pkg(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _SessionManager:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], dict[str, object]] = {("115qrsmeta", "tok-1"): {"default_app": "web"}}
        self.popped: list[tuple[str, str]] = []

    def create(self, *_args, **_kwargs):  # type: ignore[no-untyped-def]
        return "created"

    def pop(self, scope: str, token: str):  # type: ignore[no-untyped-def]
        self.popped.append((scope, token))
        return self.data.pop((scope, token), None)

    async def require_callback(self, scope: str, token: str, **kwargs):  # type: ignore[no-untyped-def]
        meta = self.data.get((scope, token))
        if meta is None:
            await kwargs["answer_cb"]("qid", kwargs.get("expire_text") or "expired")
            return None
        return dict(meta)


def _load_module(monkeypatch):
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []
    session = _SessionManager()

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
    )
    logging_module.log_run = lambda *_args, **kwargs: events.append(("log-run", kwargs))
    logging_module.log_ok = lambda *_args, **kwargs: events.append(("log-ok", kwargs))

    env_utils = ModuleType("core.env_utils")
    env_utils.env_str = lambda *_args, **_kwargs: ""

    tg_api = ModuleType("ports.tg_bot_api")

    async def _answer(qid: str, text: str, *args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("answer", {"qid": qid, "text": text}))

    async def _clear(chat_id: int, message_id: int):  # type: ignore[no-untyped-def]
        events.append(("clear", {"chat_id": chat_id, "message_id": message_id}))

    async def _edit(chat_id: int, message_id: int, text: str, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("edit", {"chat_id": chat_id, "message_id": message_id, "text": text, "kwargs": kwargs}))

    async def _edit_clear(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("edit-clear", {"chat_id": chat_id, "message_id": message_id, "text": text}))

    async def _delete(chat_id: int, message_id: int):  # type: ignore[no-untyped-def]
        events.append(("delete", {"chat_id": chat_id, "message_id": message_id}))

    async def _send_photo(chat_id: int, png: bytes, *, caption: str, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send-photo", {"chat_id": chat_id, "caption": caption, "reply_markup": reply_markup}))
        return 900

    async def _send_message(chat_id: int, text: str, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("send-message", {"chat_id": chat_id, "text": text, "kwargs": kwargs}))
        return 901

    tg_api.tg_answer_callback = _answer
    tg_api.tg_clear_keyboard = _clear
    tg_api.tg_edit_message = _edit
    tg_api.tg_edit_message_clear_kb = _edit_clear
    tg_api.tg_delete_message = _delete
    tg_api.tg_send_photo_ret = _send_photo
    tg_api.tg_send_message = _send_message
    tg_api.tg_send_message_ret = _send_message

    login = ModuleType("tg_bot.features.cloud115.login")
    login.current_qrcode_login_app = lambda: "web"

    async def _start_qrcode_login(*, app: str):
        events.append(("login-start", {"app": app}))
        return {"uid": f"uid-{len([e for e in events if e[0] == 'login-start'])}", "qr_png_base64": "cG5n"}

    login.start_qrcode_login = _start_qrcode_login

    prefixes = ModuleType("tg_bot.callbacks.prefixes")
    prefixes.CBPrefix = SimpleNamespace(C115_QR="115qr:", C115_QRSEL="115qrs:")

    session_mod = ModuleType("tg_bot.common.session_manager")
    session_mod.SESSION_MANAGER = session

    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    qr_login.__file__ = str(QR_LOGIN_PATH)
    qr_login.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": _pkg("core"),
        "core.logging": logging_module,
        "core.env_utils": env_utils,
        "ports": _pkg("ports"),
        "ports.tg_bot_api": tg_api,
        "tg_bot": _pkg("tg_bot"),
        "tg_bot.common": _pkg("tg_bot.common"),
        "tg_bot.common.session_manager": session_mod,
        "tg_bot.callbacks": _pkg("tg_bot.callbacks"),
        "tg_bot.callbacks.prefixes": prefixes,
        "tg_bot.features": _pkg("tg_bot.features"),
        "tg_bot.features.cloud115": _pkg("tg_bot.features.cloud115"),
        "tg_bot.features.cloud115.login": login,
        "tg_bot.features.cloud115.qr_login": qr_login,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, session, events


def test_qrsel_pick_consumes_selection_session_before_generating_qr(monkeypatch) -> None:
    qr_login, session, events = _load_module(monkeypatch)
    cb = {
        "id": "qid-1",
        "data": "115qrs:pick:tok-1:android",
        "from": {"id": 22},
        "message": {"message_id": 33, "chat": {"id": 11}},
    }

    asyncio.run(qr_login._process_115qrsel_callback_impl(cb))
    asyncio.run(qr_login._process_115qrsel_callback_impl(cb))

    assert session.popped == [("115qrsmeta", "tok-1")]
    assert [payload for kind, payload in events if kind == "login-start"] == [{"app": "android"}]
