from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
DIR_BROWSER_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"
OFFDIR_PICKER_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


async def _noop_async(*_args, **_kwargs):
    return None


def _load_dir_browser_and_offdir_picker_with_live_prefixes(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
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

    extract_module = ModuleType("integrations.cloud115.extract")
    extract_module._offline_key = lambda url: url

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")

    class _Guard:
        async def __aenter__(self) -> bool:
            return True

        async def __aexit__(self, exc_type, exc, tb) -> bool:  # type: ignore[no-untyped-def]
            return False

    callback_guard_module.CALLBACK_GUARD = SimpleNamespace(guard=lambda *args, **kwargs: _Guard())

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(
        cleanup=lambda: None,
        find_active_by_owner=lambda *args, **kwargs: None,
        create=lambda *args, **kwargs: "token-1",
        get_item=lambda *args, **kwargs: None,
        pop=lambda *args, **kwargs: None,
        require_callback=_noop_async,
    )

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_DIR="live-dir:", C115_OFFDIR="live-offdir:")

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
    stale_service._DIR_CB_PREFIX = "package-stale-dir:"
    stale_service._OFFDIR_CB_PREFIX = "package-stale-offdir:"

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._DIR_CB_PREFIX = "service-stale-dir:"
    live_service._OFFDIR_CB_PREFIX = "service-stale-offdir:"
    live_service._OFFDIR_SCOPE = "live-offdir-scope"
    live_service._DIR_SESSION_TTL_SEC = 111
    live_service._OFFDIR_SESSION_TTL_SEC = 222
    live_service._send_lixian_menu = _noop_async
    live_service.tg_clear_keyboard = _noop_async
    live_service.tg_edit_message_kb = _noop_async
    live_service.tg_send_message = _noop_async
    live_service.tg_answer_callback = _noop_async
    live_service.tg_edit_message_clear_kb = _noop_async
    live_service.tg_send_message_ret = _noop_async

    persistence_module = ModuleType("tg_bot.features.cloud115.persistence")
    persistence_module.current_cloud115_cookie = lambda: "cookie"
    persistence_module._current_dir_label = lambda: "当前目录"
    persistence_module.persist_cloud115_dir_async = _noop_async

    offline_submit_module = ModuleType("tg_bot.features.cloud115.offline_submit")
    offline_submit_module.handle_cloud115_offline = _noop_async

    callback_flows_module = ModuleType("tg_bot.features.cloud115.callback_flows")
    callback_flows_module._process_115offdir_callback = _noop_async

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
        "tg_bot.features.cloud115.persistence": persistence_module,
        "tg_bot.features.cloud115.offline_submit": offline_submit_module,
        "tg_bot.features.cloud115.callback_flows": callback_flows_module,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(DIR_BROWSER_PATH.read_text(encoding="utf-8"), str(DIR_BROWSER_PATH), "exec"), dir_browser.__dict__)
    exec(compile(OFFDIR_PICKER_PATH.read_text(encoding="utf-8"), str(OFFDIR_PICKER_PATH), "exec"), offdir_picker.__dict__)

    return dir_browser, offdir_picker, prefixes_module


def _callback_data(rows: list[list[dict[str, str]]]) -> list[str]:
    return [button["callback_data"] for row in rows for button in row]


def test_cloud115_dir_browser_and_offdir_picker_use_direct_live_prefixes(monkeypatch) -> None:
    dir_browser, offdir_picker, prefixes_module = _load_dir_browser_and_offdir_picker_with_live_prefixes(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(C115_DIR="live-dir-new:", C115_OFFDIR="live-offdir-new:")

    dir_rows = dir_browser._build_dir_rows(
        token="token-dir",
        stack=[{"cid": 0, "name": "根目录"}],
        folders=[SimpleNamespace(file_id=42, name="电影")],
        offset=0,
        page=20,
        total=21,
    )
    dir_callback_data = _callback_data(dir_rows)

    assert dir_browser._dir_cb_prefix() == "live-dir-new:"
    assert dir_browser._parse_action("live-dir-new:open:token-dir:42") == ("open", "token-dir", "token-dir:42")
    assert dir_browser._parse_action("package-stale-dir:open:token-dir:42") == ("", "", "")
    assert dir_browser._parse_action("service-stale-dir:open:token-dir:42") == ("", "", "")
    assert "live-dir-new:default:token-dir" in dir_callback_data
    assert "live-dir-new:pick:token-dir" in dir_callback_data
    assert "live-dir-new:open:token-dir:42" in dir_callback_data
    assert all(not item.startswith("package-stale-dir:") for item in dir_callback_data)
    assert all(not item.startswith("service-stale-dir:") for item in dir_callback_data)

    offdir_rows = offdir_picker._build_offdir_rows(
        token="token-offdir",
        stack=[{"cid": 0, "name": "根目录"}],
        folders=[SimpleNamespace(file_id=7, name="剧集")],
        current_cid=0,
        offset=0,
        page=20,
        total=21,
    )
    offdir_callback_data = _callback_data(offdir_rows)

    assert offdir_picker._offdir_cb_prefix() == "live-offdir-new:"
    assert offdir_picker._parse_action("live-offdir-new:open:token-offdir:7") == ("open", "token-offdir", ["open", "token-offdir", "7"])
    assert offdir_picker._parse_action("package-stale-offdir:open:token-offdir:7") == ("", "", [])
    assert offdir_picker._parse_action("service-stale-offdir:open:token-offdir:7") == ("", "", [])
    assert "live-offdir-new:pick:token-offdir" in offdir_callback_data
    assert "live-offdir-new:default:token-offdir" in offdir_callback_data
    assert "live-offdir-new:open:token-offdir:7" in offdir_callback_data
    assert all(not item.startswith("package-stale-offdir:") for item in offdir_callback_data)
    assert all(not item.startswith("service-stale-offdir:") for item in offdir_callback_data)


def test_cloud115_dir_browser_and_offdir_picker_sources_use_direct_prefix_helpers() -> None:
    dir_browser_source = DIR_BROWSER_PATH.read_text(encoding="utf-8")
    offdir_picker_source = OFFDIR_PICKER_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.callbacks.prefixes")' in dir_browser_source
    assert 'import_module("tg_bot.callbacks.prefixes")' in offdir_picker_source
    assert 'import_module("tg_bot.features.cloud115.service")' not in dir_browser_source
    assert "_dir_cb_prefix()" in dir_browser_source
    assert "_offdir_cb_prefix()" in offdir_picker_source
    assert "core._DIR_CB_PREFIX" not in dir_browser_source
    assert "core._OFFDIR_CB_PREFIX" not in offdir_picker_source
