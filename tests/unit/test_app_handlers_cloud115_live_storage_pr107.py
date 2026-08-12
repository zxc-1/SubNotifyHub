from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/handlers_cloud115.py"


def _load_handlers_cloud115_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        CLOUD115_OFFLINE_FLOW_TIMEOUT=60.0,
        TG_BUDGET_OFFLINE_MAX_SEC=60.0,
        TG_BUDGET_TOTAL_SEC=20.0,
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_edit_message = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async
    tg_bot_api_module.tg_delete_message = _noop_async

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = type(
        "FakeOutMessage",
        (),
        {"plain": staticmethod(lambda text: SimpleNamespace(text=text, reply_markup=None))},
    )

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: None)

    cloud115_module = ModuleType("tg_bot.features.cloud115")
    cloud115_module.handle_cloud115_qrcode_login = _noop_async
    cloud115_module.handle_cloud115_offline = _noop_async
    cloud115_module.start_offdir_picker = _noop_async

    storage_module = ModuleType("tg_bot.storage")
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "direct"

    handlers_module = ModuleType("tg_bot.app.handlers_cloud115")
    handlers_module.__file__ = str(MODULE_PATH)
    handlers_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.features": features_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features.cloud115": cloud115_module,
        "tg_bot.storage": storage_module,
        "tg_bot.app.handlers_cloud115": handlers_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), handlers_module.__dict__)
    return handlers_module, modules


def test_handlers_cloud115_storage_mode_follows_live_storage_module(monkeypatch) -> None:
    handlers_module, modules = _load_handlers_cloud115_with_fake_modules(monkeypatch)
    calls: list[tuple[str, dict]] = []

    async def _start_picker_v2(**kwargs):
        calls.append(("picker", kwargs))

    async def _fake_send_message_ret(chat_id: int, text: str):
        calls.append(("message", {"chat_id": chat_id, "text": text}))
        return 55

    modules["tg_bot.storage"].get_lixian_dir_pick_mode = lambda _user_id: "ask"
    modules["tg_bot.features.cloud115"].start_offdir_picker = _start_picker_v2
    handlers_module.tg_send_message_ret = _fake_send_message_ret

    asyncio.run(
        handlers_module.run_cloud115_offline_submit(
            chat_id=10,
            user_id=20,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
        )
    )

    assert calls == [
        ("message", {"chat_id": 10, "text": "📥 ⏳ 已收到 1 条离线任务，正在加载目录…"}),
        (
            "picker",
            {
                "chat_id": 10,
                "user_id": 20,
                "urls": ["magnet:?xt=urn:btih:abc"],
                "edit_message_id": 55,
            },
        ),
    ]


def test_handlers_cloud115_source_does_not_keep_static_storage_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..storage import get_lixian_dir_pick_mode" not in source
