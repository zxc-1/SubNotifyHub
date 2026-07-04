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


class _CountingGuard:
    """Stub CALLBACK_GUARD: first caller for a key wins, concurrent callers get False."""

    def __init__(self) -> None:
        self.active: set[str] = set()
        self.keys_seen: list[str] = []

    @asynccontextmanager
    async def guard(self, key: str, *, ttl_sec: float = 90.0):
        del ttl_sec
        self.keys_seen.append(key)
        if key in self.active:
            yield False
            return
        self.active.add(key)
        try:
            yield True
        finally:
            self.active.discard(key)


def _load_qr_login(monkeypatch, *, guard, exchange_calls, expired_calls, success_calls):
    sys_modules = __import__("sys").modules

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")

    env_utils_module = ModuleType("core.env_utils")
    env_utils_module.env_str = lambda *_a, **_k: ""

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *a, **k: None,
        detail=lambda *a, **k: None,
        ok=lambda *a, **k: None,
    )
    logging_module.log_run = lambda *a, **k: None
    logging_module.log_ok = lambda *a, **k: None

    async def _answer_callback(qid, text):
        return None

    async def _clear_keyboard(chat_id, message_id):
        return None

    async def _edit_caption(chat_id, message_id, text, *, reply_markup=None):
        return None

    tg_bot_api_module = ModuleType("ports.tg_bot_api")
    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_clear_keyboard = _clear_keyboard
    tg_bot_api_module.tg_edit_message_caption_kb = _edit_caption

    async def _delete_message(*a, **k):
        return None

    tg_bot_api_module.tg_delete_message = _delete_message

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(pop=lambda scope, token: None)

    guard_module = ModuleType("tg_bot.common.callback_guard")
    guard_module.CALLBACK_GUARD = guard

    login_module = ModuleType("tg_bot.features.cloud115.login")

    async def _poll_status(uid):
        # Yield control so a concurrent poll can attempt the guard while we hold it.
        await asyncio.sleep(0)
        # "signed/confirmed" -> ready to exchange cookie
        return {"phase": "signed"}

    async def _exchange_cookie(uid):
        exchange_calls.append(uid)
        # Simulate: after the first successful exchange the session is gone,
        # so a concurrent second exchange raises session_not_found.
        if len(exchange_calls) == 1:
            return "UID=1; CID=2"
        raise RuntimeError("session_not_found")

    login_module.poll_qrcode_status = _poll_status
    login_module.exchange_qrcode_for_cookie = _exchange_cookie

    persistence_module = ModuleType("tg_bot.features.cloud115.persistence")

    async def _persist(cookie):
        return True

    persistence_module.persist_cloud115_cookie_async = _persist

    qrcode_module = ModuleType("integrations.cloud115.qrcode")
    qrcode_module.QR_SESSIONS = {}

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
        "tg_bot.features.cloud115.login": login_module,
        "tg_bot.features.cloud115.persistence": persistence_module,
        "tg_bot.features.cloud115.qr_login": qr_login,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.qrcode": qrcode_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)

    async def _fake_success(chat_id, message_id, uid, cookie):
        success_calls.append(uid)

    async def _fake_expired(chat_id, message_id, uid, *, answer_qid=None):
        expired_calls.append(uid)

    monkeypatch.setattr(qr_login, "_handle_qr_cookie_success", _fake_success)
    monkeypatch.setattr(qr_login, "_mark_qr_expired", _fake_expired)
    return qr_login


def test_concurrent_poll_exchanges_only_once(monkeypatch) -> None:
    """M8: 同一 uid 并发 poll，只有一次进入 exchange；不得把'登录成功'覆盖成'已过期'。"""
    guard = _CountingGuard()
    exchange_calls: list[str] = []
    expired_calls: list[str] = []
    success_calls: list[str] = []
    qr_login = _load_qr_login(
        monkeypatch,
        guard=guard,
        exchange_calls=exchange_calls,
        expired_calls=expired_calls,
        success_calls=success_calls,
    )

    async def _run() -> None:
        await asyncio.gather(
            qr_login._handle_qr_poll(chat_id=1, message_id=2, qid="q1", uid="uid-x"),
            qr_login._handle_qr_poll(chat_id=1, message_id=2, qid="q2", uid="uid-x"),
        )

    asyncio.run(_run())

    # Guard must serialize: at most one exchange, exactly one success, zero expiry-overwrites.
    assert len(exchange_calls) == 1, f"exchange must run once under guard, got {exchange_calls}"
    assert success_calls == ["uid-x"], f"login success must stick, got {success_calls}"
    assert expired_calls == [], f"concurrent duplicate must NOT overwrite to expired, got {expired_calls}"
    # And the guard key must be bound to the uid.
    assert any("uid-x" in k for k in guard.keys_seen), f"guard key must bind uid, got {guard.keys_seen}"
