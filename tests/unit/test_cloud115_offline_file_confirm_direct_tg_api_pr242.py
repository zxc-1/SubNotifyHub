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


class _FakeSessionManager:
    def __init__(self) -> None:
        self.require_calls: list[dict[str, object]] = []

    async def require_callback(self, scope: str, token: str, **kwargs):  # type: ignore[no-untyped-def]
        self.require_calls.append({"scope": scope, "token": token, **kwargs})
        return None

    def pop(self, scope: str, token: str) -> None:
        return None


def _load_offline_file_confirm_with_live_tg_api(monkeypatch) -> tuple[ModuleType, _FakeSessionManager, ModuleType]:
    sys_modules = __import__("sys").modules

    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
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

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    async def _clear_keyboard(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api.tg_answer_callback = _noop_async
    tg_bot_api.tg_edit_message = _noop_async
    tg_bot_api.tg_edit_message_clear_kb = _noop_async
    tg_bot_api.tg_edit_message_kb = _noop_async
    tg_bot_api.tg_send_message_ret = _noop_async
    tg_bot_api.tg_delete_message = _noop_async
    tg_bot_api.tg_clear_keyboard = _clear_keyboard

    outmsg = ModuleType("tg_bot.common.outmsg")
    outmsg.TgOutMessage = _TgOutMessage

    session_manager = _FakeSessionManager()
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_FILE="live-file:")

    user_settings_module = ModuleType("tg_bot.storage.tables.user_settings")
    user_settings_module.get_lixian_dir_pick_mode = lambda _user_id: "ask"

    stale_service = ModuleType("stale_service")

    async def _stale_clear_keyboard(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.tg_clear_keyboard")

    stale_service.tg_clear_keyboard = _stale_clear_keyboard

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service.tg_clear_keyboard = _stale_clear_keyboard

    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    live_offdir_picker.start_offdir_picker = _noop_async

    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    live_offline_submit.handle_cloud115_offline = _noop_async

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
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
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

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offline_file_confirm.__dict__)
    return offline_file_confirm, session_manager, tg_bot_api


def test_offline_file_confirm_uses_direct_live_tg_api_clear_keyboard(monkeypatch) -> None:
    offline_file_confirm, session_manager, tg_bot_api = _load_offline_file_confirm_with_live_tg_api(monkeypatch)

    asyncio.run(
        offline_file_confirm._process_115file_callback(
            {
                "data": "live-file:submit:token-3",
                "id": "qid-1",
                "message": {"chat": {"id": 100}, "message_id": 200},
                "from": {"id": 300},
            }
        )
    )

    assert session_manager.require_calls[0]["scope"] == "115file"
    assert session_manager.require_calls[0]["token"] == "token-3"
    assert session_manager.require_calls[0]["clear_keyboard"] is tg_bot_api.tg_clear_keyboard


def test_offline_file_confirm_source_uses_direct_tg_api_clear_keyboard() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "clear_keyboard=tg_clear_keyboard" in source
    assert "clear_keyboard=core.tg_clear_keyboard" not in source
