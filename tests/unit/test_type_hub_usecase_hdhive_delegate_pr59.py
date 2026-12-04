from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

from core.suppress import safe_hash8

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/type_hub/type_hub_usecase.py"


def _load_type_hub_usecase_with_fake_hdhive_handlers(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    type_hub_pkg = ModuleType("tg_bot.features.type_hub")
    type_hub_pkg.__path__ = []  # type: ignore[attr-defined]
    hdhive_pkg = ModuleType("tg_bot.features.hdhive")
    hdhive_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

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

    async def _noop_async(*args, **kwargs):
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

    hdhive_handlers = ModuleType("tg_bot.features.hdhive.handlers")

    async def _hdhive_v1(*args, **kwargs):
        return ("hdhive-v1", args, kwargs)

    hdhive_handlers.handle_hdhive_link = _hdhive_v1

    type_hub_ui_module = ModuleType("tg_bot.features.type_hub.type_hub_ui")
    type_hub_ui_module.build_type_hub_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    type_hub_ui_module.build_type_hub_text = lambda *args, **kwargs: "type-hub"

    usecase = ModuleType("tg_bot.features.type_hub.type_hub_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.type_hub"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.type_hub", type_hub_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hdhive", hdhive_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.app", app_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks", callbacks_pkg)
    monkeypatch.setitem(sys_modules, "core", core_pkg)
    monkeypatch.setitem(sys_modules, "ports", ports_pkg)
    monkeypatch.setitem(sys_modules, "core.logging", logging_module)
    monkeypatch.setitem(sys_modules, "core.stage_timer", stage_timer_module)
    monkeypatch.setitem(sys_modules, "core.suppress", suppress_module)
    monkeypatch.setitem(sys_modules, "ports.tg_bot_api", tg_bot_api_module)
    monkeypatch.setitem(sys_modules, "tg_bot.app.handlers_cloud115", handlers_cloud115_module)
    monkeypatch.setitem(sys_modules, "tg_bot.app.handlers_share", handlers_share_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.bg_tasks", bg_tasks_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.progress", progress_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.session_manager", session_manager_module)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.callback_guard", callback_guard_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hdhive.handlers", hdhive_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.type_hub.type_hub_ui", type_hub_ui_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.type_hub.type_hub_usecase", usecase)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, hdhive_handlers


def test_type_hub_usecase_hdhive_helper_follows_live_module(monkeypatch) -> None:
    usecase, hdhive_handlers = _load_type_hub_usecase_with_fake_hdhive_handlers(monkeypatch)

    async def _hdhive_v2(*args, **kwargs):
        return ("hdhive-v2", args, kwargs)

    hdhive_handlers.handle_hdhive_link = _hdhive_v2

    assert asyncio.run(usecase.handle_hdhive_link(chat_id=1, url="https://example.com")) == (
        "hdhive-v2",
        (),
        {"chat_id": 1, "url": "https://example.com"},
    )


def test_type_hub_usecase_source_does_not_keep_static_hdhive_import() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from ..hdhive.handlers import handle_hdhive_link" not in source
