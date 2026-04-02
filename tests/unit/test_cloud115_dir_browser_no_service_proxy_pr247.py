from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"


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
        self.create_calls: list[dict[str, object]] = []
        self.require_calls: list[dict[str, object]] = []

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


async def _noop_async(*_args, **_kwargs):
    return None


def _load_dir_browser_without_service_proxy(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]]]:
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
        detail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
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
    browser_flow_module.build_path_text = lambda stack: " / ".join(str((item or {}).get("name") or "") for item in stack)
    browser_flow_module.cache_visible_folder_names = lambda *args, **kwargs: None
    browser_flow_module.fetch_child_folders = _noop_async

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")

    class _Cloud115DirCallbackContext:
        def __init__(self, **kwargs):  # type: ignore[no-untyped-def]
            self.__dict__.update(kwargs)

    flow_types_module.Cloud115DirCallbackContext = _Cloud115DirCallbackContext

    stale_service = ModuleType("stale_service")
    stale_service._DIR_SCOPE = "package-stale-dir-scope"
    stale_service._DIR_SESSION_TTL_SEC = 11

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._DIR_SCOPE = "live-dir-scope"
    live_service._DIR_SESSION_TTL_SEC = 111

    persistence_module = ModuleType("tg_bot.features.cloud115.persistence")
    persistence_module.current_cloud115_cookie = lambda: "cookie-live"
    persistence_module._current_dir_label = lambda: "当前目录-v2"
    persistence_module.persist_cloud115_dir_async = _noop_async

    menu_module = ModuleType("tg_bot.common.menu")

    async def _send_lixian_menu(chat_id: int, user_id: int, *, edit_message_id: int | None = None):  # type: ignore[no-untyped-def]
        events.append(
            (
                "menu",
                {
                    "chat_id": chat_id,
                    "user_id": user_id,
                    "edit_message_id": edit_message_id,
                },
            )
        )
        return None

    menu_module._send_lixian_menu = _send_lixian_menu

    tg_bot_api = ModuleType("ports.tg_bot_api")
    tg_bot_api.tg_answer_callback = _noop_async
    tg_bot_api.tg_clear_keyboard = _noop_async
    tg_bot_api.tg_edit_message_kb = _noop_async
    tg_bot_api.tg_edit_message_clear_kb = _noop_async
    tg_bot_api.tg_send_message = _noop_async

    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    dir_browser.__file__ = str(MODULE_PATH)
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

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), dir_browser.__dict__)
    return dir_browser, session_manager, events


def test_dir_browser_uses_local_scope_constants_and_direct_menu_module(monkeypatch) -> None:
    dir_browser, session_manager, events = _load_dir_browser_without_service_proxy(monkeypatch)
    render_calls: list[tuple[int, int, int, str]] = []

    async def _render_dir_browser(chat_id: int, user_id: int, message_id: int, token: str):  # type: ignore[no-untyped-def]
        render_calls.append((chat_id, user_id, message_id, token))
        return None

    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render_dir_browser)

    assert asyncio.run(dir_browser._start_dir_browser(100, 200, edit_message_id=300)) is None
    assert render_calls == [(100, 200, 300, "token-created")]
    assert session_manager.create_calls[0]["scope"] == "115dir"
    assert session_manager.create_calls[0]["ttl_sec"] == 600

    session_manager.items[("115dir", "token-dir")] = _FakeItem({"stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20})
    assert (
        asyncio.run(
            dir_browser._process_115dir_callback(
                {
                    "id": "qid-1",
                    "data": "live-dir:back:token-dir",
                    "message": {"chat": {"id": 400}, "message_id": 500},
                    "from": {"id": 600},
                }
            )
        )
        is None
    )
    assert session_manager.require_calls[0]["scope"] == "115dir"
    assert events == [("menu", {"chat_id": 400, "user_id": 600, "edit_message_id": 500})]


def test_dir_browser_source_drops_dead_service_proxy() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "_menu_module()" in source
    assert 'import_module("tg_bot.common.menu")' in source
    assert "_Cloud115ServiceProxy" not in source
    assert "core = _Cloud115ServiceProxy()" not in source
