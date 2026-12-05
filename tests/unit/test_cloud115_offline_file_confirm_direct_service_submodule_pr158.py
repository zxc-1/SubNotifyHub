from __future__ import annotations

import asyncio
from collections.abc import Callable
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
        self.pop_calls: list[tuple[str, str]] = []

    async def require_callback(self, scope: str, token: str, **kwargs):  # type: ignore[no-untyped-def]
        self.require_calls.append({"scope": scope, "token": token, **kwargs})
        return None

    def pop(self, scope: str, token: str) -> None:
        self.pop_calls.append((scope, token))


type _EventLog = list[tuple[str, object]]


def _noop(*_args, **_kwargs) -> None:
    return None


def _make_biz_logger() -> SimpleNamespace:
    return SimpleNamespace(
        detail=_noop,
        warn_once=_noop,
        ok=_noop,
        warn=_noop,
        fail=_noop,
    )


def _event_args(*args, **kwargs):  # type: ignore[no-untyped-def]
    return args


def _event_kwargs(*args, **kwargs):  # type: ignore[no-untyped-def]
    return kwargs


def _edit_message_payload(chat_id: int, message_id: int, text: str) -> dict[str, object]:
    return {"chat_id": chat_id, "message_id": message_id, "text": text}


def _make_async_event_recorder(
    events: _EventLog,
    event: str,
    *,
    payload_factory: Callable[..., object] = _event_args,
    return_value=None,
):
    async def _recorder(*args, **kwargs):  # type: ignore[no-untyped-def]
        events.append((event, payload_factory(*args, **kwargs)))
        return return_value

    return _recorder


def _build_package_modules() -> dict[str, ModuleType]:
    return {
        name: _make_package(name)
        for name in (
            "core",
            "ports",
            "tg_bot",
            "tg_bot.common",
            "tg_bot.callbacks",
            "tg_bot.features",
            "tg_bot.features.cloud115",
            "tg_bot.storage",
            "tg_bot.storage.tables",
        )
    }


def _build_tg_bot_api(events: _EventLog) -> ModuleType:
    tg_bot_api = ModuleType("ports.tg_bot_api")
    tg_bot_api.tg_answer_callback = _make_async_event_recorder(events, "answer")
    tg_bot_api.tg_edit_message = _make_async_event_recorder(
        events,
        "edit",
        payload_factory=_edit_message_payload,
    )
    tg_bot_api.tg_edit_message_clear_kb = _make_async_event_recorder(events, "edit-clear")
    tg_bot_api.tg_edit_message_kb = _make_async_event_recorder(events, "edit-kb")
    tg_bot_api.tg_send_message_ret = _make_async_event_recorder(events, "send")
    tg_bot_api.tg_clear_keyboard = _make_async_event_recorder(events, "clear")
    tg_bot_api.tg_delete_message = _make_async_event_recorder(events, "delete")
    return tg_bot_api


def _build_support_modules(
    events: _EventLog,
    session_manager: _FakeSessionManager,
) -> tuple[dict[str, ModuleType], ModuleType]:
    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: _make_biz_logger()

    core_metrics = ModuleType("core.metrics")
    core_metrics.metrics = SimpleNamespace(inc=_noop)

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(CLOUD115_OFFLINE_FLOW_TIMEOUT=30.0)

    tg_bot_api = _build_tg_bot_api(events)

    outmsg = ModuleType("tg_bot.common.outmsg")
    outmsg.TgOutMessage = _TgOutMessage

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = session_manager

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(C115_FILE="live-file:")

    user_settings_module = ModuleType("tg_bot.storage.tables.user_settings")
    user_settings_module.get_lixian_dir_pick_mode = lambda _user_id: "ask"

    return (
        {
            "core.logging": core_logging,
            "core.metrics": core_metrics,
            "ports.settings_provider": settings_provider,
            "ports.tg_bot_api": tg_bot_api,
            "tg_bot.common.outmsg": outmsg,
            "tg_bot.common.session_manager": session_manager_module,
            "tg_bot.callbacks.prefixes": prefixes_module,
            "tg_bot.storage.tables.user_settings": user_settings_module,
        },
        tg_bot_api,
    )


def _build_cloud115_modules(events: _EventLog) -> tuple[dict[str, ModuleType], ModuleType]:
    stale_service = ModuleType("stale_service")
    stale_service.CBPrefix = SimpleNamespace(C115_FILE="stale-file:")
    stale_picker = _make_async_event_recorder(events, "stale-picker", payload_factory=_event_kwargs)
    stale_service.start_offdir_picker = stale_picker
    stale_service.handle_cloud115_offline = stale_picker
    stale_service.tg_clear_keyboard = _make_async_event_recorder(events, "stale-clear")

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service.CBPrefix = SimpleNamespace(C115_FILE="live-file:")
    live_service.tg_clear_keyboard = _make_async_event_recorder(events, "live-clear")

    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    live_offdir_picker.start_offdir_picker = _make_async_event_recorder(
        events,
        "live-picker",
        payload_factory=_event_kwargs,
    )

    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    live_offline_submit.handle_cloud115_offline = _make_async_event_recorder(
        events,
        "live-offline",
        payload_factory=_event_kwargs,
        return_value=[],
    )

    return (
        {
            "tg_bot.features.cloud115.service": live_service,
            "tg_bot.features.cloud115.offdir_picker": live_offdir_picker,
            "tg_bot.features.cloud115.offline_submit": live_offline_submit,
        },
        stale_service,
    )


def _build_offline_file_confirm_module() -> ModuleType:
    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm.__file__ = str(MODULE_PATH)
    offline_file_confirm.__package__ = "tg_bot.features.cloud115"
    return offline_file_confirm


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _wire_stale_cloud115_aliases(cloud115_pkg: ModuleType, stale_service: ModuleType) -> None:
    cloud115_pkg.service = stale_service
    cloud115_pkg.offdir_picker = ModuleType("stale_offdir_picker_alias")
    cloud115_pkg.offline_submit = ModuleType("stale_offline_submit_alias")


def _load_offline_file_confirm_with_fake_modules(
    monkeypatch,
) -> tuple[ModuleType, _FakeSessionManager, list[tuple[str, object]], ModuleType]:
    events: _EventLog = []
    session_manager = _FakeSessionManager()
    package_modules = _build_package_modules()
    support_modules, tg_bot_api = _build_support_modules(events, session_manager)
    cloud115_modules, stale_service = _build_cloud115_modules(events)
    offline_file_confirm = _build_offline_file_confirm_module()

    modules = {
        **package_modules,
        **support_modules,
        **cloud115_modules,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
    }

    _install_modules(monkeypatch, modules)
    _wire_stale_cloud115_aliases(package_modules["tg_bot.features.cloud115"], stale_service)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), offline_file_confirm.__dict__)
    return offline_file_confirm, session_manager, events, tg_bot_api


def test_offline_file_confirm_uses_live_submit_submodules_and_tg_api(monkeypatch) -> None:
    offline_file_confirm, session_manager, events, tg_bot_api = _load_offline_file_confirm_with_fake_modules(monkeypatch)

    assert offline_file_confirm.FILE_CB_PREFIX == "live-file:"
    assert offline_file_confirm._parse_cb("live-file:submit:token-1") == ("submit", "token-1")
    assert offline_file_confirm._parse_cb("stale-file:submit:token-2") == (None, None)

    asyncio.run(
        offline_file_confirm._submit_offline_with_placeholder(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            message_id=30,
        )
    )

    assert events[:2] == [
        ("edit", {"chat_id": 10, "message_id": 30, "text": "📥 ⏳ 已收到 1 条离线任务，正在加载目录…"}),
        (
            "live-picker",
            {
                "chat_id": 10,
                "user_id": 20,
                "urls": ["magnet:?xt=urn:btih:abc"],
                "edit_message_id": 30,
            },
        ),
    ]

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


def test_offline_file_confirm_source_uses_live_service_proxy() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from . import service as core" not in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "from tg_bot.features.cloud115.offdir_picker import start_offdir_picker" in source
    assert "from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline" in source
    assert "_Cloud115ServiceProxy" not in source
