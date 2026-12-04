from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
TYPE_HUB_CALLBACKS_PATH = ROOT / "tg_bot/features/type_hub/callbacks.py"
HDHIVE_CALLBACKS_PATH = ROOT / "tg_bot/features/hdhive/callbacks.py"


def _install_base_packages(monkeypatch) -> dict[str, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    sys_modules = __import__("sys").modules
    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    return {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
    }


def _load_type_hub_callbacks_module(monkeypatch):
    _install_base_packages(monkeypatch)

    type_hub_pkg = ModuleType("tg_bot.features.type_hub")
    type_hub_pkg.__path__ = []  # type: ignore[attr-defined]
    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )
    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_answer_callback = _noop_async
    # hdhive.callbacks 会话过期时只清按钮，模块顶层导入了 tg_clear_keyboard
    tg_bot_api_module.tg_clear_keyboard = _noop_async

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub:")

    callbacks_module = ModuleType("tg_bot.features.type_hub.callbacks")
    callbacks_module.__file__ = str(TYPE_HUB_CALLBACKS_PATH)
    callbacks_module.__package__ = "tg_bot.features.type_hub"

    sys_modules = __import__("sys").modules
    for name, module in {
        "tg_bot.features.type_hub": type_hub_pkg,
        "core.logging": logging_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.type_hub.callbacks": callbacks_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(
        compile(TYPE_HUB_CALLBACKS_PATH.read_text(encoding="utf-8"), str(TYPE_HUB_CALLBACKS_PATH), "exec"),
        callbacks_module.__dict__,
    )
    return callbacks_module, prefixes_module


def _load_hdhive_callbacks_module(monkeypatch):
    _install_base_packages(monkeypatch)

    hdhive_pkg = ModuleType("tg_bot.features.hdhive")
    hdhive_pkg.__path__ = []  # type: ignore[attr-defined]
    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    stage_timer_module = ModuleType("core.stage_timer")

    class _StageTimer:
        def mark(self, *args, **kwargs) -> None:
            return None

        def total_ms(self) -> int:
            return 0

        def top_slow(self):
            return []

    stage_timer_module.StageTimer = _StageTimer

    answers: list[str] = []
    edit_calls: list[dict[str, object]] = []

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(_cbid, text, *args, **kwargs):
        del args, kwargs
        answers.append(text)

    async def _edit_message_kb(chat_id, message_id, text, reply_markup=None, *args, **kwargs):
        del args, kwargs
        edit_calls.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_edit_message_kb = _edit_message_kb
    tg_bot_api_module.tg_clear_keyboard = _answer_callback

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HDHIVE="hdhive:")

    bg_tasks_module = ModuleType("tg_bot.common.bg_tasks")
    bg_tasks_module.spawn_bg_task = lambda *args, **kwargs: None

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = SimpleNamespace()

    progress_module = ModuleType("tg_bot.common.progress")
    progress_module.TgProgressMessage = SimpleNamespace(ensure=None)

    session_item = SimpleNamespace(
        chat_id=1,
        user_id=3,
        data={"group_data": {}, "media_info": {}},
    )
    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(
        get_item=lambda *args, **kwargs: session_item,
    )

    constants_module = ModuleType("tg_bot.features.hdhive.constants")
    constants_module.HDHIVE_SCOPE = "hdhive"

    service_module = ModuleType("tg_bot.features.hdhive.service")
    service_module.is_115_url = lambda url: "115" in str(url)

    views_module = ModuleType("tg_bot.features.hdhive.views")
    views_module.build_115_auto_message = lambda url, media_info: f"auto:{url}:{media_info}"

    callbacks_module = ModuleType("tg_bot.features.hdhive.callbacks")
    callbacks_module.__file__ = str(HDHIVE_CALLBACKS_PATH)
    callbacks_module.__package__ = "tg_bot.features.hdhive"

    sys_modules = __import__("sys").modules
    for name, module in {
        "tg_bot.features.hdhive": hdhive_pkg,
        "core.logging": logging_module,
        "core.stage_timer": stage_timer_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.bg_tasks": bg_tasks_module,
        "tg_bot.common.callback_guard": callback_guard_module,
        "tg_bot.common.progress": progress_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features.hdhive.constants": constants_module,
        "tg_bot.features.hdhive.service": service_module,
        "tg_bot.features.hdhive.views": views_module,
        "tg_bot.features.hdhive.callbacks": callbacks_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(
        compile(HDHIVE_CALLBACKS_PATH.read_text(encoding="utf-8"), str(HDHIVE_CALLBACKS_PATH), "exec"),
        callbacks_module.__dict__,
    )
    return callbacks_module, prefixes_module, answers, edit_calls


def test_type_hub_callbacks_export_follows_live_prefix_module(monkeypatch) -> None:
    callbacks_module, prefixes_module = _load_type_hub_callbacks_module(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub_new:")

    assert callbacks_module.TYPE_HUB_CB_PREFIX == "type_hub_new:"


def test_type_hub_callbacks_source_does_not_freeze_prefix() -> None:
    source = TYPE_HUB_CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "TYPE_HUB_CB_PREFIX = CBPrefix.TYPE_HUB" not in source


def test_hdhive_callbacks_export_and_gate_follow_live_prefix_module(monkeypatch) -> None:
    callbacks_module, prefixes_module, answers, _edit_calls = _load_hdhive_callbacks_module(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HDHIVE="hdhive_new:")

    assert callbacks_module.HDHIVE_CB_PREFIX == "hdhive_new:"

    asyncio.run(
        callbacks_module.process_hdhive_callback(
            {
                "data": "hdhive:noop:tok-old",
                "id": "cb-old",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )
    asyncio.run(
        callbacks_module.process_hdhive_callback(
            {
                "data": "hdhive_new:noop:tok-new",
                "id": "cb-new",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert answers[0] == "已忽略"
    assert answers[1:] == ["已收到", "未知操作"]


def test_hdhive_handle_resource_result_uses_live_prefix_for_back_button(monkeypatch) -> None:
    callbacks_module, prefixes_module, _answers, edit_calls = _load_hdhive_callbacks_module(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HDHIVE="hdhive_new:")

    asyncio.run(
        callbacks_module._handle_resource_result(
            chat_id=1,
            user_id=3,
            message_id=9,
            tok="tok-1",
            pan_type="115",
            url="https://115.example/s/abc",
            res_info={},
            media_info={"name": "demo"},
        )
    )

    callback_data = edit_calls[-1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]  # type: ignore[index]
    assert callback_data.startswith("hdhive_new:")


def test_hdhive_callbacks_source_does_not_freeze_prefix() -> None:
    source = HDHIVE_CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "HDHIVE_CB_PREFIX = CBPrefix.HDHIVE" not in source
