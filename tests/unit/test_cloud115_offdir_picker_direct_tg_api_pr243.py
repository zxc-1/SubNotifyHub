from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"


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
        return {"urls": ["u1"], "stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20}

    def pop(self, scope: str, token: str) -> None:
        self.pop_calls.append((scope, token))


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _make_feature_module(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__file__ = str(MODULE_PATH)
    module.__package__ = "tg_bot.features.cloud115"
    return module


class _Guard:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
        return False


def _record_event(events: list[tuple[str, object]], name: str, payload: object) -> None:
    events.append((name, payload))


async def _stale_answer_callback(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_answer_callback")


async def _stale_clear_keyboard(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_clear_keyboard")


async def _stale_edit_message_kb(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_edit_message_kb")


async def _stale_send_message(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_send_message")


async def _stale_send_message_ret(*_args, **_kwargs):
    raise AssertionError("不应命中 stale cloud115.service.tg_send_message_ret")


async def _answer_callback(events: list[tuple[str, object]], *args):  # type: ignore[no-untyped-def]
    _record_event(events, "answer", args)
    return None


async def _clear_keyboard(events: list[tuple[str, object]], *args):  # type: ignore[no-untyped-def]
    _record_event(events, "clear", args)
    return None


async def _edit_message_kb(
    events: list[tuple[str, object]],
    chat_id: int,
    message_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(
        events,
        "edit",
        {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "reply_markup": reply_markup,
        },
    )
    return None


async def _send_message(
    events: list[tuple[str, object]],
    chat_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(events, "send", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
    return None


async def _send_message_ret(
    events: list[tuple[str, object]],
    chat_id: int,
    text: str,
    *,
    reply_markup=None,
):  # type: ignore[no-untyped-def]
    _record_event(events, "send-ret", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup})
    return None


def _build_package_modules(offdir_picker: ModuleType) -> dict[str, ModuleType]:
    return {
        "core": _make_package("core"),
        "integrations": _make_package("integrations"),
        "integrations.cloud115": _make_package("integrations.cloud115"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.callbacks": _make_package("tg_bot.callbacks"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
        "ports": _make_package("ports"),
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
    }


def _build_dependency_modules(session_manager: _FakeSessionManager) -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda _name: SimpleNamespace(
                warn_once=lambda *args, **kwargs: None,
                detail=lambda *args, **kwargs: None,
                ok=lambda *args, **kwargs: None,
            ),
        ),
        "integrations.cloud115.extract": _make_module(
            "integrations.cloud115.extract",
            _offline_key=lambda url: url,
        ),
        "tg_bot.common.callback_guard": _make_module(
            "tg_bot.common.callback_guard",
            CALLBACK_GUARD=SimpleNamespace(guard=lambda *args, **kwargs: _Guard()),
        ),
        "tg_bot.common.session_manager": _make_module(
            "tg_bot.common.session_manager",
            SESSION_MANAGER=session_manager,
        ),
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(C115_OFFDIR="live-offdir:"),
        ),
        "tg_bot.features.cloud115.browser_flow": _make_module(
            "tg_bot.features.cloud115.browser_flow",
            build_path_text=lambda stack: " / ".join(
                str((item or {}).get("name") or "").strip()
                for item in stack
                if str((item or {}).get("name") or "").strip()
            ),
            cache_visible_folder_names=lambda *args, **kwargs: None,
            fetch_child_folders=lambda *args, **kwargs: _fetch_child_folders(*args, **kwargs),
        ),
        "tg_bot.features.cloud115.flow_types": _make_module(
            "tg_bot.features.cloud115.flow_types",
            Cloud115OffdirContext=type(
                "Cloud115OffdirContext",
                (),
                {"__init__": lambda self, **kwargs: self.__dict__.update(kwargs)},
            ),
        ),
    }


async def _fetch_child_folders(*args, **kwargs):  # type: ignore[no-untyped-def]
    return [], 0


def _build_service_modules(events: list[tuple[str, object]]) -> tuple[dict[str, ModuleType], ModuleType]:
    tg_bot_api = _make_module(
        "ports.tg_bot_api",
        tg_answer_callback=partial(_answer_callback, events),
        tg_clear_keyboard=partial(_clear_keyboard, events),
        tg_edit_message_kb=partial(_edit_message_kb, events),
        tg_send_message=partial(_send_message, events),
        tg_send_message_ret=partial(_send_message_ret, events),
    )
    modules = {
        "tg_bot.features.cloud115.service": _make_module(
            "tg_bot.features.cloud115.service",
            _OFFDIR_SCOPE="live-offdir-scope",
            _OFFDIR_SESSION_TTL_SEC=222,
            tg_answer_callback=_stale_answer_callback,
            tg_clear_keyboard=_stale_clear_keyboard,
            tg_edit_message_kb=_stale_edit_message_kb,
            tg_send_message=_stale_send_message,
            tg_send_message_ret=_stale_send_message_ret,
        ),
        "tg_bot.features.cloud115.persistence": _make_module(
            "tg_bot.features.cloud115.persistence",
            current_cloud115_cookie=lambda: "cookie-live",
        ),
        "tg_bot.features.cloud115.offline_submit": _make_module(
            "tg_bot.features.cloud115.offline_submit",
            handle_cloud115_offline=_stale_send_message_ret,
        ),
        "tg_bot.features.cloud115.callback_flows": _make_module(
            "tg_bot.features.cloud115.callback_flows",
            _process_115offdir_callback=_stale_send_message,
        ),
        "ports.tg_bot_api": tg_bot_api,
    }
    return modules, tg_bot_api


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _attach_stale_service_alias(cloud115_pkg: ModuleType) -> None:
    cloud115_pkg.service = _make_module(
        "stale_service",
        tg_answer_callback=_stale_answer_callback,
        tg_clear_keyboard=_stale_clear_keyboard,
        tg_edit_message_kb=_stale_edit_message_kb,
        tg_send_message=_stale_send_message,
        tg_send_message_ret=_stale_send_message_ret,
    )


def _load_offdir_picker_with_live_tg_api(
    monkeypatch,
) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]], ModuleType]:
    events: list[tuple[str, object]] = []
    session_manager = _FakeSessionManager()
    offdir_picker = _make_feature_module("tg_bot.features.cloud115.offdir_picker")
    modules = _build_package_modules(offdir_picker)
    modules.update(_build_dependency_modules(session_manager))
    service_modules, tg_bot_api = _build_service_modules(events)
    modules.update(service_modules)
    _install_modules(monkeypatch, modules)
    _attach_stale_service_alias(modules["tg_bot.features.cloud115"])
    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offdir_picker.__dict__)
    return offdir_picker, session_manager, events, tg_bot_api


def test_cloud115_offdir_picker_uses_direct_live_tg_api_module(monkeypatch) -> None:
    offdir_picker, session_manager, events, tg_bot_api = _load_offdir_picker_with_live_tg_api(monkeypatch)

    asyncio.run(
        offdir_picker._process_115offdir_callback_impl(
            {
                "id": "qid-1",
                "data": "live-offdir:cancel:token-1",
                "message": {"chat": {"id": 11}, "message_id": 22},
                "from": {"id": 33},
            }
        )
    )

    assert session_manager.require_calls[0]["answer_cb"] is tg_bot_api.tg_answer_callback
    assert session_manager.require_calls[0]["clear_keyboard"] is tg_bot_api.tg_clear_keyboard
    assert session_manager.pop_calls == [("115offdir", "token-1")]
    assert ("answer", ("qid-1", "已取消")) in events
    assert ("clear", (11, 22)) in events
    assert any(
        event == "edit" and payload["chat_id"] == 11 and payload["message_id"] == 22 and payload["text"] == "❌ 已取消本次离线提交" for event, payload in events
    )


def test_cloud115_offdir_picker_source_uses_direct_tg_api_module() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "core.tg_answer_callback" not in source
    assert "core.tg_clear_keyboard" not in source
    assert "core.tg_edit_message_kb" not in source
    assert "core.tg_send_message(" not in source
    assert "core.tg_send_message_ret" not in source
