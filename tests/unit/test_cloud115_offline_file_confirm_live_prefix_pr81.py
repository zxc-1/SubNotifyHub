from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/offline_file_confirm.py"


class _Biz:
    def detail(self, *_args, **_kwargs) -> None:
        return None

    def warn_once(self, *_args, **_kwargs) -> None:
        return None

    def ok(self, *_args, **_kwargs) -> None:
        return None

    def warn(self, *_args, **_kwargs) -> None:
        return None

    def fail(self, *_args, **_kwargs) -> None:
        return None


class _Metrics:
    def inc(self, *_args, **_kwargs) -> None:
        return None


class _TgOutMessage:
    def __init__(self, text: str = "", reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup

    @staticmethod
    def plain(text: str):
        return _TgOutMessage(text=text)


def _load_offline_file_confirm_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType]:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_common_pkg = ModuleType("tg_bot.common")
    tg_bot_common_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_callbacks_pkg = ModuleType("tg_bot.callbacks")
    tg_bot_callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_features_pkg = ModuleType("tg_bot.features")
    tg_bot_features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_pkg = ModuleType("tg_bot.storage")
    tg_bot_storage_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    tg_bot_storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]

    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm.__file__ = str(MODULE_PATH)
    offline_file_confirm.__package__ = "tg_bot.features.cloud115"

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: _Biz()

    core_metrics = ModuleType("core.metrics")
    core_metrics.metrics = _Metrics()

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(CLOUD115_OFFLINE_FLOW_TIMEOUT=30.0)

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _noop_async(*_args, **_kwargs):
        return None

    for name in [
        "tg_answer_callback",
        "tg_clear_keyboard",
        "tg_edit_message",
        "tg_edit_message_clear_kb",
        "tg_edit_message_kb",
        "tg_send_message_ret",
        "tg_delete_message",
    ]:
        setattr(tg_bot_api, name, _noop_async)

    outmsg = ModuleType("tg_bot.common.outmsg")
    outmsg.TgOutMessage = _TgOutMessage

    session_manager = ModuleType("tg_bot.common.session_manager")
    session_manager.SESSION_MANAGER = SimpleNamespace(require_callback=_noop_async, pop=lambda *_a, **_k: None)

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_FILE="115file:")

    service = ModuleType("tg_bot.features.cloud115.service")
    service.CBPrefix = SimpleNamespace(C115_FILE="115file:")
    service.tg_clear_keyboard = _noop_async
    service.start_offdir_picker = _noop_async
    service.handle_cloud115_offline = _noop_async

    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    offdir_picker.start_offdir_picker = _noop_async

    offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    offline_submit.handle_cloud115_offline = _noop_async

    modules = {
        "core": core_pkg,
        "core.logging": core_logging,
        "core.metrics": core_metrics,
        "ports": ports_pkg,
        "ports.settings_provider": settings_provider,
        "ports.tg_bot_api": tg_bot_api,
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.callbacks": tg_bot_callbacks_pkg,
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.common.outmsg": outmsg,
        "tg_bot.common.session_manager": session_manager,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": service,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "tg_bot.features.cloud115.offline_submit": offline_submit,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
        "tg_bot.storage": tg_bot_storage_pkg,
        "tg_bot.storage.tables": tg_bot_storage_tables_pkg,
    }

    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offline_file_confirm.__dict__)
    return offline_file_confirm, callbacks_prefixes


def test_offline_file_confirm_parser_follows_live_prefix_module(monkeypatch) -> None:
    offline_file_confirm, callbacks_prefixes = _load_offline_file_confirm_with_fake_modules(monkeypatch)

    new_prefix = "115file-new:"
    callbacks_prefixes.CBPrefix = SimpleNamespace(C115_FILE=new_prefix)

    assert offline_file_confirm.FILE_CB_PREFIX == new_prefix
    assert f"{offline_file_confirm.FILE_CB_PREFIX}submit:token-1" == f"{new_prefix}submit:token-1"
    assert offline_file_confirm.FILE_CB_PREFIX.startswith("115file")
    assert offline_file_confirm.FILE_CB_PREFIX.split(":") == ["115file-new", ""]
    assert offline_file_confirm.FILE_CB_PREFIX[:7] == "115file"
    assert list(offline_file_confirm.FILE_CB_PREFIX) == list(new_prefix)
    assert offline_file_confirm._parse_cb(f"{new_prefix}submit:token-1") == ("submit", "token-1")
    assert offline_file_confirm._parse_cb("115file:submit:token-1") == (None, None)


def test_offline_file_confirm_source_does_not_freeze_file_prefix() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "FILE_CB_PREFIX = core.CBPrefix.C115_FILE" not in source
