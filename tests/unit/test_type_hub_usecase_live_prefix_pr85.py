from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
USECASE_PATH = ROOT / "tg_bot/features/type_hub/type_hub_usecase.py"


def _load_type_hub_usecase_with_fake_prefix_modules(monkeypatch):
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

    answers: list[str] = []
    cleared: list[tuple[int, int]] = []
    edited: list[tuple[int, int, str]] = []
    sent_keyboards: list[dict] = []

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(_cbid, text, *args, **kwargs):
        del args, kwargs
        answers.append(text)

    async def _clear_keyboard(chat_id, message_id, *args, **kwargs):
        del args, kwargs
        cleared.append((chat_id, message_id))

    async def _edit_message_clear_kb(chat_id, message_id, text, *args, **kwargs):
        del args, kwargs
        edited.append((chat_id, message_id, text))

    async def _send_message_ret(_chat_id, _text, reply_markup=None, *args, **kwargs):
        del args, kwargs
        sent_keyboards.append(reply_markup or {})
        return 99

    tg_bot_api_module.tg_answer_callback = _answer_callback
    tg_bot_api_module.tg_clear_keyboard = _clear_keyboard
    tg_bot_api_module.tg_edit_message_clear_kb = _edit_message_clear_kb
    tg_bot_api_module.tg_send_message_ret = _send_message_ret

    async def _noop_async(*args, **kwargs):
        return None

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

    session_items: dict[str, SimpleNamespace] = {}

    def _create(scope, token, chat_id, user_id, message_id, data, ttl_sec, sliding):
        del scope, ttl_sec, sliding
        session_items[token] = SimpleNamespace(
            chat_id=chat_id,
            user_id=user_id,
            message_id=message_id,
            data=dict(data),
        )

    def _get_item(_scope, token, touch=True):
        del touch
        return session_items.get(token)

    popped_tokens: list[str] = []

    def _pop(_scope, token):
        popped_tokens.append(token)
        return session_items.pop(token, None)

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(
        create=_create,
        get_item=_get_item,
        pop=_pop,
        cleanup=lambda: None,
    )

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub:")

    callback_guard_module = ModuleType("tg_bot.common.callback_guard")
    callback_guard_module.CALLBACK_GUARD = SimpleNamespace()

    hdhive_handlers = ModuleType("tg_bot.features.hdhive.handlers")
    hdhive_handlers.handle_hdhive_link = _noop_async

    type_hub_ui_module = ModuleType("tg_bot.features.type_hub.type_hub_ui")
    type_hub_ui_module.build_type_hub_keyboard = lambda prefix, tok: {"inline_keyboard": [[{"text": "share", "callback_data": f"{prefix}share:{tok}"}]]}
    type_hub_ui_module.build_type_hub_text = lambda *args, **kwargs: "type-hub"

    usecase = ModuleType("tg_bot.features.type_hub.type_hub_usecase")
    usecase.__file__ = str(USECASE_PATH)
    usecase.__package__ = "tg_bot.features.type_hub"

    sys_modules = __import__("sys").modules
    for name, module in {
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
        "tg_bot.features.hdhive.handlers": hdhive_handlers,
        "tg_bot.features.type_hub.type_hub_ui": type_hub_ui_module,
        "tg_bot.features.type_hub.type_hub_usecase": usecase,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(USECASE_PATH.read_text(encoding="utf-8"), str(USECASE_PATH), "exec"), usecase.__dict__)
    return usecase, prefixes_module, answers, sent_keyboards, cleared, edited, popped_tokens, session_items


def test_type_hub_usecase_summary_keyboard_follows_live_prefix_module(monkeypatch) -> None:
    usecase, prefixes_module, _answers, sent_keyboards, _cleared, _edited, _popped, _session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )

    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub_new:")

    asyncio.run(
        usecase.send_type_hub_summary(
            chat_id=1,
            user_id=2,
            chat_type="private",
            share_urls=["https://share.example/1"],
            offline_urls=[],
            hdhive_urls=[],
        )
    )

    callback_data = sent_keyboards[-1]["inline_keyboard"][0][0]["callback_data"]
    assert callback_data.startswith("type_hub_new:")


def test_type_hub_usecase_gate_follows_live_prefix_module(monkeypatch) -> None:
    usecase, prefixes_module, answers, _sent_keyboards, _cleared, edited, popped_tokens, session_items = _load_type_hub_usecase_with_fake_prefix_modules(
        monkeypatch
    )

    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub_new:")
    session_items["tok-new"] = SimpleNamespace(
        chat_id=1,
        user_id=3,
        message_id=2,
        data={"done": False},
    )

    asyncio.run(
        usecase.process_type_hub_callback(
            {
                "data": "type_hub:close:tok-old",
                "id": "cb-old",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )
    asyncio.run(
        usecase.process_type_hub_callback(
            {
                "data": "type_hub_new:close:tok-new",
                "id": "cb-new",
                "message": {"chat": {"id": 1}, "message_id": 2},
                "from": {"id": 3},
            }
        )
    )

    assert answers == ["已忽略", "已收到，后台处理中…"]
    assert edited[-1] == (1, 2, "❌ 已取消")
    assert popped_tokens == ["tok-new"]


def test_type_hub_usecase_source_does_not_freeze_prefix() -> None:
    source = USECASE_PATH.read_text(encoding="utf-8")

    assert "from ...callbacks.prefixes import CBPrefix" not in source
    assert "_PREFIX = CBPrefix.TYPE_HUB" not in source
