from __future__ import annotations

import asyncio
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


def _load_offdir_picker_with_live_tg_api(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]], ModuleType]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    extract_module = ModuleType("integrations.cloud115.extract")
    extract_module._offline_key = lambda url: url

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        async def __aenter__(self) -> bool:
            return True

        async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
            return False

    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _Guard())

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_OFFDIR="live-offdir:")

    browser_flow_module = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow_module.build_path_text = lambda stack: " / ".join(
        str((item or {}).get("name") or "").strip() for item in stack if str((item or {}).get("name") or "").strip()
    )
    browser_flow_module.cache_visible_folder_names = lambda *args, **kwargs: None

    async def _fetch_child_folders(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [], 0

    browser_flow_module.fetch_child_folders = _fetch_child_folders

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Cloud115OffdirContext:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            self.__dict__.update(kwargs)

    flow_types_module.Cloud115OffdirContext = _Cloud115OffdirContext

    stale_service = ModuleType("stale_service")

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

    stale_service.tg_answer_callback = _stale_answer_callback
    stale_service.tg_clear_keyboard = _stale_clear_keyboard
    stale_service.tg_edit_message_kb = _stale_edit_message_kb
    stale_service.tg_send_message = _stale_send_message
    stale_service.tg_send_message_ret = _stale_send_message_ret

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._OFFDIR_SCOPE = "live-offdir-scope"
    live_service._OFFDIR_SESSION_TTL_SEC = 222
    live_service.tg_answer_callback = _stale_answer_callback
    live_service.tg_clear_keyboard = _stale_clear_keyboard
    live_service.tg_edit_message_kb = _stale_edit_message_kb
    live_service.tg_send_message = _stale_send_message
    live_service.tg_send_message_ret = _stale_send_message_ret

    persistence_module = ModuleType("tg_bot.features.cloud115.persistence")
    persistence_module.current_cloud115_cookie = lambda: "cookie-live"

    offline_submit_module = ModuleType("tg_bot.features.cloud115.offline_submit")
    offline_submit_module.handle_cloud115_offline = _stale_send_message_ret

    callback_flows_module = ModuleType("tg_bot.features.cloud115.callback_flows")
    callback_flows_module._process_115offdir_callback = _stale_send_message

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*args):  # type: ignore[no-untyped-def]
        events.append(("answer", args))
        return None

    async def _clear_keyboard(*args):  # type: ignore[no-untyped-def]
        events.append(("clear", args))
        return None

    async def _edit_message_kb(chat_id: int, message_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "edit",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "reply_markup": reply_markup,
                },
            )
        )
        return None

    async def _send_message(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return None

    async def _send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send-ret", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return None

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_clear_keyboard = _clear_keyboard
    tg_bot_api.tg_edit_message_kb = _edit_message_kb
    tg_bot_api.tg_send_message = _send_message
    tg_bot_api.tg_send_message_ret = _send_message_ret

    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    offdir_picker.__file__ = str(MODULE_PATH)
    offdir_picker.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.logging": logging_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.extract": extract_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow_module,
        "tg_bot.features.cloud115.flow_types": flow_types_module,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.persistence": persistence_module,
        "tg_bot.features.cloud115.offline_submit": offline_submit_module,
        "tg_bot.features.cloud115.callback_flows": callback_flows_module,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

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
