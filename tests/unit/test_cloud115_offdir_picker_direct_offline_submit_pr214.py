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


class _Msg:
    def __init__(self, text: str, reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup


def test_offdir_picker_run_submit_result_uses_live_offline_submit_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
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
    )

    browser_flow_module = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow_module.build_path_text = lambda stack: " / ".join(str((item or {}).get("name") or "") for item in stack)
    browser_flow_module.cache_visible_folder_names = lambda *args, **kwargs: None

    async def _fetch_child_folders(*args, **kwargs):  # type: ignore[no-untyped-def]
        return [], 0

    browser_flow_module.fetch_child_folders = _fetch_child_folders

    flow_types_module = ModuleType("tg_bot.features.cloud115.flow_types")
    flow_types_module.Cloud115OffdirContext = type("Cloud115OffdirContext", (), {})

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._OFFDIR_CB_PREFIX = "live-offdir:"
    live_service._OFFDIR_SCOPE = "live-offdir-scope"
    live_service._OFFDIR_SESSION_TTL_SEC = 222
    live_service.get_settings = lambda: SimpleNamespace(CLOUD115_COOKIE="cookie")

    async def _tg_clear_keyboard(chat_id: int, message_id: int):  # type: ignore[no-untyped-def]
        events.append(("clear", (chat_id, message_id)))
        return None

    # Telegram 确认改成功返回 True；None 表示结果说不准，回执那次会改发新消息
    async def _tg_edit_message_kb(chat_id: int, message_id: int, text: str, *, reply_markup):  # type: ignore[no-untyped-def]
        events.append(("edit-kb", (chat_id, message_id, text, reply_markup)))
        return True

    async def _tg_edit_message(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("edit", (chat_id, message_id, text)))
        return True

    async def _tg_send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send", (chat_id, text, reply_markup)))
        return None

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.handle_cloud115_offline")

    live_service.tg_clear_keyboard = _stale_service_call
    live_service.tg_edit_message_kb = _stale_service_call
    live_service.tg_send_message_ret = _stale_service_call
    live_service.handle_cloud115_offline = _stale_service_call

    tg_bot_api = ModuleType("ports.tg_bot_api")
    tg_bot_api.tg_clear_keyboard = _tg_clear_keyboard
    tg_bot_api.tg_edit_message_kb = _tg_edit_message_kb
    tg_bot_api.tg_edit_message = _tg_edit_message
    tg_bot_api.tg_send_message_ret = _tg_send_message_ret

    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")

    async def _live_handle_cloud115_offline(chat_id: int, urls: list[str], *, wp_path_id_override=None, user_id=0):  # type: ignore[no-untyped-def]
        events.append(("offline-submit", (chat_id, list(urls), wp_path_id_override, user_id)))
        return [_Msg("回执一"), _Msg("回执二", reply_markup={"k": 1})]

    live_offline_submit.handle_cloud115_offline = _live_handle_cloud115_offline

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
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow_module,
        "tg_bot.features.cloud115.flow_types": flow_types_module,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.offline_submit": live_offline_submit,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = ModuleType("stale_service_alias")
    cloud115_pkg.offline_submit = ModuleType("stale_offline_submit_alias")

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offdir_picker.__dict__)

    asyncio.run(
        offdir_picker._run_submit_result(
            100,
            200,
            "📥 已选择目录，正在提交…",
            ["u1", "u2"],
            user_id=300,
            wp_path_id_override=400,
        )
    )

    # 首条回执（无键盘）覆盖占位消息，复用同一条，不再遗留"正在提交…"气泡；
    # 其余回执（带键盘）才新发。
    assert events == [
        ("clear", (100, 200)),
        ("edit-kb", (100, 200, "📥 已选择目录，正在提交…", {"inline_keyboard": []})),
        ("offline-submit", (100, ["u1", "u2"], 400, 300)),
        ("edit", (100, 200, "回执一")),
        ("send", (100, "回执二", {"k": 1})),
    ]


def test_offdir_picker_source_uses_direct_offline_submit_for_submit_result() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("ports.tg_bot_api")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in source
    assert "msgs = await _offline_submit_module().handle_cloud115_offline(" in source
