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
        self.require_calls: list[dict[str, object]] = []
        self.pop_calls: list[tuple[str, str]] = []

    async def require_callback(self, scope: str, token: str, **kwargs):  # type: ignore[no-untyped-def]
        self.require_calls.append({"scope": scope, "token": token, **kwargs})
        return {"app": "ios"}

    def pop(self, scope: str, token: str) -> None:
        self.pop_calls.append((scope, token))


STALE_TG_API_EXPORTS = [
    "tg_answer_callback",
    "tg_clear_keyboard",
    "tg_send_message",
    "tg_send_message_ret",
    "tg_send_photo_ret",
    "tg_edit_message",
    "tg_edit_message_kb",
    "tg_edit_message_caption_kb",
    "tg_edit_message_clear_kb",
]


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _make_logging_module() -> ModuleType:
    return _make_module(
        "core.logging",
        get_biz_logger=lambda _name: SimpleNamespace(
            warn_once=lambda *args, **kwargs: None,
            detail=lambda *args, **kwargs: None,
            ok=lambda *args, **kwargs: None,
        ),
        log_run=lambda *_args, **_kwargs: None,
        log_ok=lambda *_args, **_kwargs: None,
    )


def _make_stale_api(export_name: str):
    async def _stale(*_args, **_kwargs):
        raise AssertionError(f"不应命中 stale cloud115.service.{export_name}")

    return _stale


def _make_stale_service_module(name: str) -> ModuleType:
    module = ModuleType(name)
    for export_name in STALE_TG_API_EXPORTS:
        setattr(module, export_name, _make_stale_api(export_name))
    return module


def _build_tg_bot_api(events: list[tuple[str, object]]) -> ModuleType:
    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*args):  # type: ignore[no-untyped-def]
        events.append(("answer", args))
        return None

    async def _clear_keyboard(*args):  # type: ignore[no-untyped-def]
        events.append(("clear", args))
        return None

    async def _send_message(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return None

    async def _send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send-ret", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return 456

    async def _send_photo_ret(chat_id: int, png: bytes, *, caption: str, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send-photo-ret", {"chat_id": chat_id, "png": png, "caption": caption, "reply_markup": reply_markup}))
        return 654

    async def _edit_message(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("edit", {"chat_id": chat_id, "message_id": message_id, "text": text}))
        return None

    async def _edit_message_kb(chat_id: int, message_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("edit-kb", {"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup}))
        return None

    async def _edit_message_caption_kb(chat_id: int, message_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("edit-caption-kb", {"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup}))
        return None

    async def _edit_message_clear_kb(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("edit-clear-kb", {"chat_id": chat_id, "message_id": message_id, "text": text}))
        return None

    async def _delete_message(*args):  # type: ignore[no-untyped-def]
        events.append(("delete", args))
        return None

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_clear_keyboard = _clear_keyboard
    tg_bot_api.tg_send_message = _send_message
    tg_bot_api.tg_send_message_ret = _send_message_ret
    tg_bot_api.tg_send_photo_ret = _send_photo_ret
    tg_bot_api.tg_edit_message = _edit_message
    tg_bot_api.tg_edit_message_kb = _edit_message_kb
    tg_bot_api.tg_edit_message_caption_kb = _edit_message_caption_kb
    tg_bot_api.tg_edit_message_clear_kb = _edit_message_clear_kb
    tg_bot_api.tg_delete_message = _delete_message
    return tg_bot_api


def _build_package_modules(
    qr_login: ModuleType,
    stale_service: ModuleType,
    live_service: ModuleType,
) -> dict[str, ModuleType]:
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    cloud115_pkg.service = stale_service
    return {
        "core": _make_package("core"),
        "ports": _make_package("ports"),
        "integrations": _make_package("integrations"),
        "integrations.cloud115": _make_package("integrations.cloud115"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.qr_login": qr_login,
    }


def _build_dependency_modules(
    session_manager: _FakeSessionManager,
    tg_bot_api: ModuleType,
    qrcode_module: ModuleType,
) -> dict[str, ModuleType]:
    return {
        "core.env_utils": _make_module(
            "core.env_utils",
            env_str=lambda *_args, **_kwargs: "",
        ),
        "core.logging": _make_logging_module(),
        "ports.tg_bot_api": tg_bot_api,
        "integrations.cloud115.qrcode": qrcode_module,
        "tg_bot.common.session_manager": _make_module(
            "tg_bot.common.session_manager",
            SESSION_MANAGER=session_manager,
        ),
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(C115_QR="live-qr:", C115_QRSEL="live-qrsel:"),
        ),
    }


def _make_qr_login_module() -> ModuleType:
    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    qr_login.__file__ = str(QR_LOGIN_PATH)
    qr_login.__package__ = "tg_bot.features.cloud115"
    return qr_login


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_qr_login_with_live_tg_api(
    monkeypatch,
) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]], ModuleType, ModuleType]:
    events: list[tuple[str, object]] = []
    session_manager = _FakeSessionManager()
    qr_login = _make_qr_login_module()
    stale_service = _make_stale_service_module("stale_service")
    live_service = _make_stale_service_module("tg_bot.features.cloud115.service")
    tg_bot_api = _build_tg_bot_api(events)
    qrcode_module = _make_module(
        "integrations.cloud115.qrcode",
        QR_SESSIONS={"uid-1": {"app": "ios"}},
    )
    modules: dict[str, ModuleType] = {}
    modules.update(_build_package_modules(qr_login, stale_service, live_service))
    modules.update(_build_dependency_modules(session_manager, tg_bot_api, qrcode_module))
    _install_modules(monkeypatch, modules)
    exec(compile(QR_LOGIN_PATH.read_text(encoding="utf-8"), str(QR_LOGIN_PATH), "exec"), qr_login.__dict__)
    return qr_login, session_manager, events, tg_bot_api, qrcode_module


def test_cloud115_qr_login_uses_direct_live_tg_api_module(monkeypatch) -> None:
    qr_login, session_manager, events, tg_bot_api, qrcode_module = _load_qr_login_with_live_tg_api(monkeypatch)

    asyncio.run(
        qr_login._process_115qr_callback_impl(
            {
                "id": "qid-1",
                "data": "live-qr:cancel:uid-1",
                "message": {"chat": {"id": 11}, "message_id": 22},
                "from": {"id": 33},
            }
        )
    )

    assert session_manager.require_calls[0]["answer_cb"] is tg_bot_api.tg_answer_callback
    assert session_manager.require_calls[0]["clear_keyboard"] is tg_bot_api.tg_clear_keyboard
    assert session_manager.pop_calls == [("115qrmeta", "uid-1")]
    assert qrcode_module.QR_SESSIONS == {}
    assert ("answer", ("qid-1", "处理中…")) in events
    assert ("delete", (11, 22)) in events
    assert ("send", {"chat_id": 11, "text": "❌ 已取消", "reply_markup": None}) in events


def test_cloud115_qr_login_source_uses_direct_tg_api_module() -> None:
    source = QR_LOGIN_PATH.read_text(encoding="utf-8")

    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("integrations.cloud115.qrcode")' in source
    assert "core.tg_answer_callback" not in source
    assert "core.tg_clear_keyboard" not in source
    assert "core.tg_send_message(" not in source
    assert "core.tg_send_message_ret" not in source
    assert "core.tg_send_photo_ret" not in source
    assert "core.tg_edit_message(" not in source
    assert "core.tg_edit_message_kb" not in source
    assert "core.tg_edit_message_caption_kb" not in source
    assert "core.tg_edit_message_clear_kb" not in source
    assert "_Cloud115ServiceProxy" not in source
