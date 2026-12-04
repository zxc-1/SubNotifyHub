from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

import douban_hotlist.config_state  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/hotlist/ui_router_flow.py"


class _Biz:
    def detail(self, *_args, **_kwargs) -> None:
        return None


def _load_hotlist_ui_router_flow_with_fake_modules(monkeypatch) -> ModuleType:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _Biz()

    client_module = ModuleType("douban_hotlist.client")
    client_module.fetch_text = lambda *_args, **_kwargs: ""

    models_module = ModuleType("douban_hotlist.models")
    models_module.HotlistItem = object

    notify_module = ModuleType("douban_hotlist.notify")
    notify_module.build_preview_message = lambda *_args, **_kwargs: ""

    parser_module = ModuleType("douban_hotlist.parser")
    parser_module.parse_hotlist_page = lambda *_args, **_kwargs: []

    store_module = ModuleType("douban_hotlist.store")
    for name in [
        "add_ignore",
        "count_ignores",
        "delete_subscription",
        "get_snapshot",
        "get_subscription",
        "patch_subscription_filters",
        "create_subscription",
    ]:
        setattr(store_module, name, lambda *_args, **_kwargs: None)

    utils_module = ModuleType("douban_hotlist.utils")
    utils_module.canonical_list_url = lambda list_key: f"https://example.com/{list_key}"
    utils_module.extract_subject_id = lambda *_args, **_kwargs: ""

    tg_bot_api = ModuleType("ports.tg_bot_api")

    async def _noop_async(*_args, **_kwargs):
        return None

    tg_bot_api.tg_answer_callback = _noop_async
    tg_bot_api.tg_edit_message_kb = _noop_async
    tg_bot_api.tg_send_message = _noop_async

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    callback_tokens_module = ModuleType("tg_bot.storage.tables.callback_tokens")
    callback_tokens_module.get_payload = lambda *_args, **_kwargs: {}
    callback_tokens_module.put_payload = lambda *_args, **_kwargs: ""

    pending_rule_input_module = ModuleType("tg_bot.storage.tables.pending_rule_input")
    pending_rule_input_module.upsert_pending_rule_input = lambda **_kwargs: None

    rule_logic_module = ModuleType("tg_bot.features.hotlist.rule_logic")
    rule_logic_module.apply_rule_assignment = lambda *_args, **_kwargs: None
    rule_logic_module.clear_rule_field = lambda *_args, **_kwargs: None
    rule_logic_module.toggle_rule_flag = lambda *_args, **_kwargs: None

    snapshot_module = ModuleType("tg_bot.features.hotlist.snapshot")
    snapshot_module.items_from_snapshot = lambda *_args, **_kwargs: []

    ui_format_module = ModuleType("tg_bot.features.hotlist.ui_format")
    ui_format_module._read_flags = lambda *_args, **_kwargs: {}
    ui_format_module._render_hotlist_sub_receipt_text = lambda *_args, **_kwargs: ""

    ui_keyboard_module = ModuleType("tg_bot.features.hotlist.ui_keyboard")
    ui_keyboard_module._build_keyboard = lambda *_args, **_kwargs: {}

    ui_pages_module = ModuleType("tg_bot.features.hotlist.ui_pages")
    ui_pages_module._owner_chat_id = lambda chat_id: chat_id

    async def _noop_render(*_args, **_kwargs):
        return None

    for name in [
        "_render_hotlist_panel_in_message",
        "_render_rules_panel_in_message",
        "show_hotlist_add_help",
        "show_hotlist_builtins_menu",
        "show_hotlist_config_page",
        "show_hotlist_menu",
        "show_hotlist_preview",
        "show_hotlist_root",
        "show_hotlist_rules_hint",
    ]:
        setattr(ui_pages_module, name, _noop_render)

    flow_module = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    flow_module.__file__ = str(MODULE_PATH)
    flow_module.__package__ = "tg_bot.features.hotlist"

    modules = {
        "core": core_pkg,
        "core.logging": logging_module,
        "douban_hotlist": douban_pkg,
        "douban_hotlist.client": client_module,
        "douban_hotlist.models": models_module,
        "douban_hotlist.notify": notify_module,
        "douban_hotlist.parser": parser_module,
        "douban_hotlist.store": store_module,
        "douban_hotlist.utils": utils_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api,
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "tg_bot.storage.tables.callback_tokens": callback_tokens_module,
        "tg_bot.storage.tables.pending_rule_input": pending_rule_input_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.features.hotlist.rule_logic": rule_logic_module,
        "tg_bot.features.hotlist.snapshot": snapshot_module,
        "tg_bot.features.hotlist.ui_format": ui_format_module,
        "tg_bot.features.hotlist.ui_keyboard": ui_keyboard_module,
        "tg_bot.features.hotlist.ui_pages": ui_pages_module,
        "tg_bot.features.hotlist.ui_router_flow": flow_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), flow_module.__dict__)
    return flow_module


def test_hotlist_ui_router_flow_rule_input_uses_direct_pending_rule_storage_submodule(monkeypatch) -> None:
    flow_module = _load_hotlist_ui_router_flow_with_fake_modules(monkeypatch)
    seen: list[str] = []
    sent: list[tuple[int, str]] = []
    answered: list[tuple[str, str]] = []
    sys_modules = __import__("sys").modules

    def _stale_upsert_pending_rule_input(**_kwargs):
        seen.append("stale-upsert")

    def _live_upsert_pending_rule_input(**_kwargs):
        seen.append("live-upsert")

    sys_modules["tg_bot.storage"].upsert_pending_rule_input = _stale_upsert_pending_rule_input
    sys_modules["tg_bot.storage.tables.pending_rule_input"].upsert_pending_rule_input = _live_upsert_pending_rule_input

    async def _fake_answer_callback(cb_id: str, text: str) -> None:
        answered.append((cb_id, text))

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    flow_module.tg_answer_callback = _fake_answer_callback
    flow_module.tg_send_message = _fake_send_message

    ctx = flow_module.HotlistCallbackContext(
        cb_id="cb-1",
        chat_id=100,
        user_id=200,
        message_id=300,
        token="token-1",
        action=flow_module.HotlistAction(name="radd", arg="kw_white"),
        view="rules",
        chat_type="private",
    )
    view_state = flow_module.HotlistViewState(
        owner_id=999,
        chat_type="private",
        list_key="movie",
        list_url="https://example.com/movie",
        panel_back_token="back-1",
        token="panel-1",
        view="rules",
    )

    asyncio.run(flow_module._store_pending_rule_input(ctx, view_state))

    assert seen == ["live-upsert"]
    assert answered == [("cb-1", "…")]
    assert sent == [(100, "✍️ 请输入内容（多个请用逗号分隔，支持中文逗号/分号），我会把它们追加到规则里。\n发送“清空”可清空该项。")]


def test_hotlist_ui_router_flow_source_does_not_keep_storage_package_root_import_for_pending_rule_input() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import upsert_pending_rule_input" not in source
