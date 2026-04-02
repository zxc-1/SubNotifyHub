from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DIR_BROWSER_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeItem:
    def __init__(self, data: dict[str, object]) -> None:
        self.data = data


class _FakeSessionManager:
    def __init__(self) -> None:
        self.items: dict[tuple[str, str], _FakeItem] = {}
        self.require_calls: list[dict[str, object]] = []
        self.create_calls: list[dict[str, object]] = []

    def cleanup(self) -> None:
        return None

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return "token-created"

    def get_item(self, scope: str, token: str, *, touch: bool = False):  # type: ignore[no-untyped-def]
        return self.items.get((scope, token))

    async def require_callback(self, scope: str, token: str, **kwargs):  # type: ignore[no-untyped-def]
        self.require_calls.append({"scope": scope, "token": token, **kwargs})
        item = self.items.get((scope, token))
        return None if item is None else item.data


def _load_dir_browser_with_live_tg_api(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]], ModuleType]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
    )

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
    prefixes_module.CBPrefix = SimpleNamespace(C115_DIR="live-dir:")

    browser_flow_module = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow_module.build_path_text = lambda stack: " / ".join(
        str((item or {}).get("name") or "").strip() for item in stack if str((item or {}).get("name") or "").strip()
    )
    browser_flow_module.cache_visible_folder_names = lambda meta, folders: meta.setdefault(
        "name_map",
        {str(getattr(folder, "file_id", 0)): str(getattr(folder, "name", "") or "") for folder in folders},
    )

    async def _fetch_child_folders(*, cookie: str, current_cid: int, offset: int, page: int):  # type: ignore[no-untyped-def]
        events.append(
            (
                "fetch-child-folders",
                {
                    "cookie": cookie,
                    "current_cid": current_cid,
                    "offset": offset,
                    "page": page,
                },
            )
        )
        return [SimpleNamespace(file_id=42, name="电影")], 1

    browser_flow_module.fetch_child_folders = _fetch_child_folders

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Cloud115DirCallbackContext:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            self.__dict__.update(kwargs)

    flow_types_module.Cloud115DirCallbackContext = _Cloud115DirCallbackContext

    stale_service = ModuleType("stale_service")

    async def _stale_answer_callback(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_answer_callback")

    async def _stale_clear_keyboard(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_clear_keyboard")

    async def _stale_edit_message_kb(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_edit_message_kb")

    async def _stale_send_message(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_send_message")

    stale_service.tg_answer_callback = _stale_answer_callback
    stale_service.tg_clear_keyboard = _stale_clear_keyboard
    stale_service.tg_edit_message_kb = _stale_edit_message_kb
    stale_service.tg_send_message = _stale_send_message

    live_service = ModuleType("tg_bot.features.cloud115.service")

    persistence_module = ModuleType("tg_bot.features.cloud115.persistence")
    persistence_module.current_cloud115_cookie = lambda: "cookie-live"
    persistence_module._current_dir_label = lambda: "当前目录-v2"
    persistence_module.persist_cloud115_dir_async = _stale_send_message

    menu_module = ModuleType("tg_bot.common.menu")
    menu_module._send_lixian_menu = _stale_send_message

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

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_clear_keyboard = _clear_keyboard
    tg_bot_api.tg_edit_message_kb = _edit_message_kb
    tg_bot_api.tg_send_message = _send_message

    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    dir_browser.__file__ = str(DIR_BROWSER_PATH)
    dir_browser.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.common.menu": menu_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow_module,
        "tg_bot.features.cloud115.flow_types": flow_types_module,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.persistence": persistence_module,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(DIR_BROWSER_PATH.read_text(encoding="utf-8"), str(DIR_BROWSER_PATH), "exec"), dir_browser.__dict__)
    return dir_browser, session_manager, events, tg_bot_api


def test_cloud115_dir_browser_uses_direct_live_tg_api_module(monkeypatch) -> None:
    dir_browser, session_manager, events, tg_bot_api = _load_dir_browser_with_live_tg_api(monkeypatch)

    session_manager.items[("115dir", "token-dir")] = _FakeItem({"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20})

    asyncio.run(dir_browser._render_dir_browser(chat_id=11, user_id=22, message_id=33, token="token-dir"))
    asyncio.run(dir_browser._start_dir_browser(44, 55, edit_message_id=None))
    asyncio.run(
        dir_browser._process_115dir_callback(
            {
                "id": "qid-1",
                "data": "live-dir:noop:token-dir",
                "message": {"chat": {"id": 66}, "message_id": 77},
                "from": {"id": 88},
            }
        )
    )

    assert session_manager.require_calls[0]["answer_cb"] is tg_bot_api.tg_answer_callback
    assert session_manager.require_calls[0]["clear_keyboard"] is tg_bot_api.tg_clear_keyboard
    assert any(event == "edit" and payload["chat_id"] == 11 and payload["message_id"] == 33 for event, payload in events)
    assert any(event == "send" and payload["chat_id"] == 44 for event, payload in events)
    assert ("answer", ("qid-1", "未知操作")) in events


def test_cloud115_dir_browser_source_uses_direct_tg_api_module() -> None:
    source = DIR_BROWSER_PATH.read_text(encoding="utf-8")

    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert 'import_module("tg_bot.common.menu")' in source
    assert "core.tg_answer_callback" not in source
    assert "core.tg_clear_keyboard" not in source
    assert "core.tg_edit_message_kb" not in source
    assert "core.tg_send_message" not in source
