from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

from core.suppress import safe_hash8

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/type_hub/type_hub_usecase.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _raise_stale(name: str):
    async def _boom(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError(f"不应命中 stale type_hub helper::{name}")

    return _boom


def _load_type_hub_usecase_with_stale_hdhive_alias(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    type_hub_pkg = _make_package("tg_bot.features.type_hub")
    hdhive_pkg = _make_package("tg_bot.features.hdhive")
    app_pkg = _make_package("tg_bot.app")
    common_pkg = _make_package("tg_bot.common")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        info=lambda *args, **kwargs: None,
    )

    stage_timer_module = ModuleType("core.stage_timer")
    stage_timer_module.StageTimer = lambda: SimpleNamespace(
        mark=lambda *args, **kwargs: None,
        total_ms=lambda: 0,
        top_slow=lambda: [],
    )

    suppress_module = ModuleType("core.suppress")
    suppress_module.suppress = lambda *args, **kwargs: None
    suppress_module.safe_hash8 = safe_hash8

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api_module.tg_answer_callback = _noop_async
    tg_bot_api_module.tg_clear_keyboard = _noop_async
    tg_bot_api_module.tg_edit_message_clear_kb = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    handlers_cloud115_module = ModuleType("tg_bot.app.handlers_cloud115")
    handlers_cloud115_module.run_cloud115_offline_submit = _noop_async

    handlers_share_module = ModuleType("tg_bot.app.handlers_share")
    handlers_share_module.prepare_pending_password_assist = _noop_async
    handlers_share_module.run_share_urls = _noop_async

    bg_tasks_module = ModuleType("tg_bot.common.bg_tasks")
    bg_tasks_module.spawn_bg_task = _noop_async

    progress_module = ModuleType("tg_bot.common.progress")
    progress_module.TgProgressMessage = type(
        "FakeProgress",
        (),
        {"ensure": classmethod(lambda cls, *args, **kwargs: None)},
    )

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace()
    session_manager_module.HANDLED_TEXT = "已处理过，无需再点"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub:")

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = SimpleNamespace()

    type_hub_ui_module = ModuleType("tg_bot.features.type_hub.type_hub_ui")
    type_hub_ui_module.build_type_hub_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    type_hub_ui_module.build_type_hub_text = lambda *args, **kwargs: "type-hub"

    live_hdhive_handlers = ModuleType("tg_bot.features.hdhive.handlers")

    async def _hdhive_live(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("hdhive-live", args, kwargs)

    live_hdhive_handlers.handle_hdhive_link = _hdhive_live

    stale_hdhive_handlers = ModuleType("stale_hdhive_handlers")
    stale_hdhive_handlers.handle_hdhive_link = _raise_stale("hdhive.handlers.handle_hdhive_link")

    module = ModuleType("tg_bot.features.type_hub.type_hub_usecase")
    module.__file__ = str(USECASE_PATH)
    module.__package__ = "tg_bot.features.type_hub"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.type_hub": type_hub_pkg,
        "tg_bot.features.hdhive": hdhive_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "core.stage_timer": stage_timer_module,
        "core.suppress": suppress_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.app.handlers_cloud115": handlers_cloud115_module,
        "tg_bot.app.handlers_share": handlers_share_module,
        "tg_bot.common.bg_tasks": bg_tasks_module,
        "tg_bot.common.progress": progress_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.features.type_hub.type_hub_ui": type_hub_ui_module,
        "tg_bot.features.hdhive.handlers": live_hdhive_handlers,
        "tg_bot.features.type_hub.type_hub_usecase": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    hdhive_pkg.handlers = stale_hdhive_handlers

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), module.__dict__)
    return module


def test_type_hub_usecase_uses_direct_live_hdhive_handlers_submodule(monkeypatch) -> None:
    module = _load_type_hub_usecase_with_stale_hdhive_alias(monkeypatch)

    result = asyncio.run(module.handle_hdhive_link(chat_id=1, url="https://example.com"))

    assert result == ("hdhive-live", (), {"chat_id": 1, "url": "https://example.com"})


def test_type_hub_usecase_source_uses_direct_hdhive_handlers_import() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from ..hdhive import handlers" not in source
    assert 'import_module("tg_bot.features.hdhive.handlers")' in source
