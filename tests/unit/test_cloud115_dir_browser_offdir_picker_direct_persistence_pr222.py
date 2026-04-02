from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DIR_BROWSER_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"
OFFDIR_PICKER_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"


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

    def get_item(self, scope: str, token: str, *, touch: bool = False):  # type: ignore[no-untyped-def]
        return self.items.get((scope, token))


def _load_dir_browser_and_offdir_picker_with_live_persistence(monkeypatch) -> tuple[ModuleType, ModuleType, list[tuple[str, object]], _FakeSessionManager]:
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
    prefixes_module.CBPrefix = SimpleNamespace(C115_DIR="live-dir:", C115_OFFDIR="live-offdir:")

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
        return [SimpleNamespace(file_id=123, name="电影")], 1

    browser_flow_module.fetch_child_folders = _fetch_child_folders

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types_module.Cloud115DirCallbackContext = type("Cloud115DirCallbackContext", (), {})
    flow_types_module.Cloud115OffdirContext = type("Cloud115OffdirContext", (), {})

    stale_service = ModuleType("stale_service")
    stale_service._DIR_CB_PREFIX = "stale-dir:"
    stale_service._OFFDIR_CB_PREFIX = "stale-offdir:"

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._DIR_CB_PREFIX = "live-dir:"
    live_service._OFFDIR_CB_PREFIX = "live-offdir:"
    live_service._OFFDIR_SCOPE = "live-offdir-scope"

    def _unexpected_get_settings():
        raise AssertionError("不应命中 live cloud115.service.get_settings")

    def _unexpected_current_dir_label():
        raise AssertionError("不应命中 live cloud115.service._current_dir_label")

    async def _unexpected_persist_dir(*_args, **_kwargs):
        raise AssertionError("不应命中 live cloud115.service.persist_cloud115_dir_async")

    async def _noop_answer_callback(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("answer-callback", {"args": args, "kwargs": kwargs}))
        return None

    async def _tg_edit_message_kb(chat_id: int, message_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "edit-message-kb",
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "text": text,
                    "reply_markup": reply_markup,
                },
            )
        )
        return None

    async def _tg_send_message(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send-message", {"chat_id": chat_id, "text": text, "reply_markup": reply_markup}))
        return None

    async def _tg_clear_keyboard(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("clear-keyboard", {"args": args, "kwargs": kwargs}))
        return None

    async def _tg_send_message_ret(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("send-message-ret", {"args": args, "kwargs": kwargs}))
        return None

    live_service.get_settings = _unexpected_get_settings
    live_service._current_dir_label = _unexpected_current_dir_label
    live_service.persist_cloud115_dir_async = _unexpected_persist_dir
    live_service.tg_answer_callback = _noop_answer_callback
    live_service.tg_edit_message_kb = _tg_edit_message_kb
    live_service.tg_send_message = _tg_send_message
    live_service.tg_clear_keyboard = _tg_clear_keyboard
    live_service.tg_edit_message_clear_kb = _tg_edit_message_kb
    live_service.tg_send_message_ret = _tg_send_message_ret

    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    def _current_cloud115_cookie_v2() -> str:
        events.append(("current-cookie", "cookie-live"))
        return "cookie-live"

    def _current_dir_label_v2() -> str:
        events.append(("current-dir-label", "当前目录-v2"))
        return "当前目录-v2"

    async def _persist_cloud115_dir_async_v2(dir_cid: str, dir_name=None):  # type: ignore[no-untyped-def]
        events.append(("persist-dir", {"dir_cid": dir_cid, "dir_name": dir_name}))
        return True

    live_persistence.current_cloud115_cookie = _current_cloud115_cookie_v2
    live_persistence._current_dir_label = _current_dir_label_v2
    live_persistence.persist_cloud115_dir_async = _persist_cloud115_dir_async_v2

    menu_module = ModuleType("tg_bot.common.menu")
    menu_module._send_lixian_menu = _noop_answer_callback

    tg_bot_api = ModuleType("ports.tg_bot_api")
    tg_bot_api.tg_answer_callback = _noop_answer_callback
    tg_bot_api.tg_edit_message_kb = _tg_edit_message_kb
    tg_bot_api.tg_send_message = _tg_send_message
    tg_bot_api.tg_clear_keyboard = _tg_clear_keyboard
    tg_bot_api.tg_send_message_ret = _tg_send_message_ret

    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    dir_browser.__file__ = str(DIR_BROWSER_PATH)
    dir_browser.__package__ = "tg_bot.features.cloud115"

    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    offdir_picker.__file__ = str(OFFDIR_PICKER_PATH)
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
        "tg_bot.common.menu": menu_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow_module,
        "tg_bot.features.cloud115.flow_types": flow_types_module,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.persistence": live_persistence,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")

    exec(compile(DIR_BROWSER_PATH.read_text(encoding="utf-8"), str(DIR_BROWSER_PATH), "exec"), dir_browser.__dict__)
    exec(compile(OFFDIR_PICKER_PATH.read_text(encoding="utf-8"), str(OFFDIR_PICKER_PATH), "exec"), offdir_picker.__dict__)

    return dir_browser, offdir_picker, events, session_manager


def test_dir_browser_and_offdir_picker_use_live_persistence_submodule(monkeypatch) -> None:
    dir_browser, offdir_picker, events, session_manager = _load_dir_browser_and_offdir_picker_with_live_persistence(monkeypatch)

    session_manager.items[("115dir", "token-dir")] = _FakeItem({"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20})
    session_manager.items[("live-offdir-scope", "token-offdir")] = _FakeItem(
        {"urls": ["u1"], "stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20}
    )

    assert "默认：当前目录-v2" in dir_browser._build_dir_head(stack=[{"cid": 0, "name": "根目录"}], offset=0, page=20)

    asyncio.run(dir_browser._render_dir_browser(chat_id=11, user_id=22, message_id=33, token="token-dir"))
    asyncio.run(offdir_picker._render_offdir_browser(chat_id=44, user_id=55, edit_message_id=66, token="token-offdir"))

    async def _render_dir_browser_v2(chat_id: int, user_id: int, message_id: int, token: str):  # type: ignore[no-untyped-def]
        events.append(
            (
                "render-dir-browser",
                {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "message_id": message_id,
                    "token": token,
                },
            )
        )
        return None

    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render_dir_browser_v2)

    ctx = SimpleNamespace(chat_id=77, user_id=88, message_id=99, qid="qid-1")
    asyncio.run(dir_browser._handle_dir_default(ctx, "token-dir"))
    asyncio.run(
        dir_browser._handle_dir_pick(
            ctx,
            "token-dir",
            {"stack": [{"cid": 0, "name": "根目录"}, {"cid": 123, "name": "电影"}]},
        )
    )

    assert ("current-dir-label", "当前目录-v2") in events
    assert (
        "fetch-child-folders",
        {"cookie": "cookie-live", "current_cid": 0, "offset": 0, "page": 20},
    ) in events
    assert ("persist-dir", {"dir_cid": "0", "dir_name": None}) in events
    assert ("persist-dir", {"dir_cid": "123", "dir_name": "根目录 / 电影"}) in events


def test_dir_browser_and_offdir_picker_sources_use_direct_persistence_helpers() -> None:
    dir_browser_source = DIR_BROWSER_PATH.read_text(encoding="utf-8")
    offdir_picker_source = OFFDIR_PICKER_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.persistence")' in dir_browser_source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in offdir_picker_source
    assert "core.get_settings()" not in dir_browser_source
    assert "core.get_settings()" not in offdir_picker_source
    assert "core.persist_cloud115_dir_async(" not in dir_browser_source
    assert "core._current_dir_label()" not in dir_browser_source
    assert "_persistence_module().current_cloud115_cookie()" in dir_browser_source
    assert "_persistence_module().current_cloud115_cookie()" in offdir_picker_source
