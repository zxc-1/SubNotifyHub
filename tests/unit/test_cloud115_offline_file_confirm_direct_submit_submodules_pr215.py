from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_file_confirm.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _TgOutMessage:
    def __init__(self, text: str = "", reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup

    @staticmethod
    def plain(text: str):
        return _TgOutMessage(text=text)


def _build_tg_bot_api(events: list[tuple[str, object]]) -> ModuleType:
    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("answer", args))
        return None

    async def _edit_message(chat_id: int, message_id: int, text: str):  # type: ignore[no-untyped-def]
        events.append(("edit", {"chat_id": chat_id, "message_id": message_id, "text": text}))
        # Telegram 确认改成功返回 True；None 表示结果说不准，回执那次会改发新消息
        return True

    async def _edit_message_clear_kb(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("edit-clear", args))
        return None

    async def _edit_message_kb(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("edit-kb", args))
        return None

    async def _send_message_ret(chat_id: int, text: str, *, reply_markup=None):  # type: ignore[no-untyped-def]
        events.append(("send", (chat_id, text, reply_markup)))
        return None

    async def _clear_keyboard(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("clear", args))
        return None

    async def _delete_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("delete", args))
        return None

    tg_bot_api.tg_answer_callback = _answer_callback
    tg_bot_api.tg_clear_keyboard = _clear_keyboard
    tg_bot_api.tg_edit_message = _edit_message
    tg_bot_api.tg_edit_message_clear_kb = _edit_message_clear_kb
    tg_bot_api.tg_edit_message_kb = _edit_message_kb
    tg_bot_api.tg_send_message_ret = _send_message_ret
    tg_bot_api.tg_delete_message = _delete_message
    return tg_bot_api


def test_offline_file_confirm_default_submit_uses_live_offline_submit_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    storage_pkg = _make_package("tg_bot.storage")
    storage_tables_pkg = _make_package("tg_bot.storage.tables")

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )

    core_metrics = ModuleType("core.metrics")
    core_metrics.metrics = SimpleNamespace(inc=lambda *args, **kwargs: None)

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(CLOUD115_OFFLINE_FLOW_TIMEOUT=30.0)

    tg_bot_api = _build_tg_bot_api(events)

    outmsg = ModuleType("tg_bot.common.outmsg")
    outmsg.TgOutMessage = _TgOutMessage

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(require_callback=lambda *args, **kwargs: None, pop=lambda *args, **kwargs: None)

    user_settings_module = ModuleType("tg_bot.storage.tables.user_settings")
    user_settings_module.get_lixian_dir_pick_mode = lambda _user_id: "default"

    stale_service = ModuleType("stale_service")
    stale_service.CBPrefix = SimpleNamespace(C115_FILE="stale-file:")

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service facade")

    stale_service.start_offdir_picker = _stale_service_call
    stale_service.handle_cloud115_offline = _stale_service_call
    stale_service.tg_clear_keyboard = _stale_service_call

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service.CBPrefix = SimpleNamespace(C115_FILE="live-file:")

    async def _live_clear_keyboard(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append(("live-clear", args))
        return None

    live_service.tg_clear_keyboard = _live_clear_keyboard

    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")

    async def _unexpected_picker(*_args, **_kwargs):
        raise AssertionError("默认目录提交不应命中 offdir_picker")

    live_offdir_picker.start_offdir_picker = _unexpected_picker

    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")

    async def _live_handle_cloud115_offline(**kwargs):  # type: ignore[no-untyped-def]
        events.append(("live-offline", kwargs))
        return [_TgOutMessage("首条回执"), _TgOutMessage("第二条回执", reply_markup={"k": 1})]

    live_offline_submit.handle_cloud115_offline = _live_handle_cloud115_offline

    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm.__file__ = str(MODULE_PATH)
    offline_file_confirm.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.logging": core_logging,
        "core.metrics": core_metrics,
        "ports": ports_pkg,
        "ports.settings_provider": settings_provider,
        "ports.tg_bot_api": tg_bot_api,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.common.outmsg": outmsg,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.offdir_picker": live_offdir_picker,
        "tg_bot.features.cloud115.offline_submit": live_offline_submit,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "tg_bot.storage.tables.user_settings": user_settings_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service
    cloud115_pkg.offdir_picker = ModuleType("stale_offdir_picker_alias")
    cloud115_pkg.offline_submit = ModuleType("stale_offline_submit_alias")

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offline_file_confirm.__dict__)

    asyncio.run(
        offline_file_confirm._submit_offline_with_placeholder(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            message_id=30,
        )
    )

    assert events == [
        ("edit", {"chat_id": 10, "message_id": 30, "text": "📥 ⏳ 已收到 1 条离线任务，正在提交到 115…"}),
        (
            "live-offline",
            {
                "chat_id": 10,
                "urls": ["magnet:?xt=urn:btih:abc"],
                "wp_path_id_override": None,
                "user_id": 20,
            },
        ),
        ("edit", {"chat_id": 10, "message_id": 30, "text": "首条回执"}),
        ("send", (10, "第二条回执", {"k": 1})),
    ]


def test_offline_file_confirm_source_uses_direct_submit_submodule_helpers() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "from tg_bot.features.cloud115.offdir_picker import start_offdir_picker" in source
    assert "from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline" in source
    assert "await start_offdir_picker(" in source
    assert "core.start_offdir_picker" not in source
    assert "core.handle_cloud115_offline" not in source
    assert "msgs = await handle_cloud115_offline(" in source
