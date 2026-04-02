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


class _FakeSessionManager:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, object]] = []
        self.find_calls: list[dict[str, object]] = []

    def cleanup(self) -> None:
        return None

    def find_active_by_owner(self, scope: str, *, chat_id: int, user_id: int):  # type: ignore[no-untyped-def]
        self.find_calls.append({"scope": scope, "chat_id": chat_id, "user_id": user_id})
        return None

    def create(self, scope: str, **kwargs):  # type: ignore[no-untyped-def]
        self.create_calls.append({"scope": scope, **kwargs})
        return f"token-{len(self.create_calls)}"


def _load_cloud115_service_proxy_modules(monkeypatch) -> tuple[ModuleType, ModuleType, _FakeSessionManager]:
    sys_modules = __import__("sys").modules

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

    extract_module = ModuleType("integrations.cloud115.extract")
    extract_module._offline_key = lambda url: url

    browser_flow_module = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow_module.build_path_text = lambda stack: " / ".join(str((item or {}).get("name") or "") for item in stack)
    browser_flow_module.cache_visible_folder_names = lambda *args, **kwargs: None

    async def _fetch_child_folders(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [], 0

    browser_flow_module.fetch_child_folders = _fetch_child_folders

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types_module.Cloud115DirCallbackContext = type("Cloud115DirCallbackContext", (), {})
    flow_types_module.Cloud115OffdirContext = type("Cloud115OffdirContext", (), {})

    stale_service = ModuleType("stale_service")
    stale_service._DIR_CB_PREFIX = "stale-dir:"
    stale_service._OFFDIR_CB_PREFIX = "stale-offdir:"
    stale_service._DIR_SCOPE = "stale-dir-scope"
    stale_service._OFFDIR_SCOPE = "stale-offdir-scope"
    stale_service._DIR_SESSION_TTL_SEC = 11
    stale_service._OFFDIR_SESSION_TTL_SEC = 22

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._DIR_CB_PREFIX = "live-dir:"
    live_service._OFFDIR_CB_PREFIX = "live-offdir:"
    live_service._OFFDIR_SCOPE = "live-offdir-scope"
    live_service._DIR_SESSION_TTL_SEC = 111
    live_service._OFFDIR_SESSION_TTL_SEC = 222
    live_service._current_dir_label = lambda: "当前目录"
    live_service.get_settings = lambda: SimpleNamespace(CLOUD115_COOKIE="cookie")

    async def _noop_async(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    live_service.tg_clear_keyboard = _noop_async
    live_service.tg_edit_message_kb = _noop_async
    live_service.tg_send_message = _noop_async
    live_service.tg_answer_callback = _noop_async
    live_service.tg_edit_message_clear_kb = _noop_async
    live_service.persist_cloud115_dir_async = _noop_async
    live_service.handle_cloud115_offline = _noop_async
    live_service.tg_send_message_ret = _noop_async

    menu_module = ModuleType("tg_bot.common.menu")
    menu_module._send_lixian_menu = _noop_async

    tg_bot_api = ModuleType("ports.tg_bot_api")
    tg_bot_api.tg_answer_callback = _noop_async
    tg_bot_api.tg_clear_keyboard = _noop_async
    tg_bot_api.tg_edit_message_kb = _noop_async
    tg_bot_api.tg_send_message = _noop_async
    tg_bot_api.tg_send_message_ret = _noop_async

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
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(DIR_BROWSER_PATH.read_text(encoding="utf-8"), str(DIR_BROWSER_PATH), "exec"), dir_browser.__dict__)
    exec(compile(OFFDIR_PICKER_PATH.read_text(encoding="utf-8"), str(OFFDIR_PICKER_PATH), "exec"), offdir_picker.__dict__)

    return dir_browser, offdir_picker, session_manager


def test_cloud115_dir_browser_and_offdir_picker_use_live_service_submodule(monkeypatch) -> None:
    dir_browser, offdir_picker, session_manager = _load_cloud115_service_proxy_modules(monkeypatch)
    render_calls: list[tuple[str, int, int, int | None, str]] = []

    async def _render_dir_browser_v2(chat_id: int, user_id: int, message_id: int, token: str):  # type: ignore[no-untyped-def]
        render_calls.append(("dir", chat_id, user_id, message_id, token))
        return None

    async def _render_offdir_browser_v2(chat_id: int, user_id: int, *, edit_message_id: int | None, token: str):  # type: ignore[no-untyped-def]
        render_calls.append(("offdir", chat_id, user_id, edit_message_id, token))
        return None

    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render_dir_browser_v2)
    monkeypatch.setattr(offdir_picker, "_render_offdir_browser", _render_offdir_browser_v2)

    assert dir_browser._parse_action("live-dir:open:token-1:42") == ("open", "token-1", "token-1:42")
    assert (
        dir_browser._build_dir_rows(
            token="token-1",
            stack=[{"cid": 0, "name": "根目录"}],
            folders=[],
            offset=0,
            page=20,
            total=0,
        )[0][0]["callback_data"]
        == "live-dir:default:token-1"
    )

    assert asyncio.run(dir_browser._start_dir_browser(100, 200, edit_message_id=300)) is None
    assert render_calls[0] == ("dir", 100, 200, 300, "token-1")
    assert session_manager.create_calls[0]["scope"] == "115dir"
    assert session_manager.create_calls[0]["ttl_sec"] == 600

    assert offdir_picker._parse_action("live-offdir:open:token-2:7") == ("open", "token-2", ["open", "token-2", "7"])
    assert (
        offdir_picker._build_offdir_rows(
            token="token-2",
            stack=[{"cid": 0, "name": "根目录"}],
            folders=[],
            current_cid=0,
            offset=0,
            page=20,
            total=0,
        )[0][0]["callback_data"]
        == "live-offdir:pick:token-2"
    )

    assert asyncio.run(offdir_picker.start_offdir_picker(400, 500, ["u1"], edit_message_id=600)) is None
    assert render_calls[1] == ("offdir", 400, 500, 600, "token-2")
    assert session_manager.find_calls[0]["scope"] == "115offdir"
    assert session_manager.create_calls[1]["scope"] == "115offdir"
    assert session_manager.create_calls[1]["ttl_sec"] == 600


def test_cloud115_dir_browser_and_offdir_picker_sources_use_service_proxy() -> None:
    dir_browser_source = DIR_BROWSER_PATH.read_text(encoding="utf-8")
    offdir_picker_source = OFFDIR_PICKER_PATH.read_text(encoding="utf-8")

    assert "from . import service as core" not in dir_browser_source
    assert "from . import service as core" not in offdir_picker_source
    assert 'import_module("tg_bot.features.cloud115.service")' not in dir_browser_source
    assert 'import_module("tg_bot.features.cloud115.service")' not in offdir_picker_source
    assert 'import_module("tg_bot.common.menu")' in dir_browser_source
    assert "_Cloud115ServiceProxy" not in dir_browser_source
    assert "_Cloud115ServiceProxy" not in offdir_picker_source
