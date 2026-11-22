from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
RULES_PAGE_PATH = ROOT / "tg_bot/features/hotlist/rules_page.py"
ROUTER_FLOW_PATH = ROOT / "tg_bot/features/hotlist/ui_router_flow.py"
PACKAGE_PATH = ROOT / "tg_bot/features/hotlist/__init__.py"


class _Registry:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, str]] = []

    def add_prefix(self, prefix, handler, *, name: str) -> None:
        self.calls.append((prefix, handler, name))


def _load_rules_page_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    module = ModuleType("tg_bot.features.hotlist.rules_page")
    module.__file__ = str(RULES_PAGE_PATH)
    module.__package__ = "tg_bot.features.hotlist"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.hotlist.rules_page": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(RULES_PAGE_PATH.read_text(encoding="utf-8"), str(RULES_PAGE_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def _load_ui_router_flow_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    client_module = ModuleType("douban_hotlist.client")
    client_module.fetch_text = object()

    models_module = ModuleType("douban_hotlist.models")
    models_module.HotlistItem = object()

    notify_module = ModuleType("douban_hotlist.notify")
    notify_module.build_preview_message = object()

    parser_module = ModuleType("douban_hotlist.parser")
    parser_module.parse_hotlist_page = object()

    config_state_module = ModuleType("douban_hotlist.config_state")
    config_state_module.CONFIG_WRITE_ERRORS = (ValueError, LookupError)
    config_state_module.SubscriptionNotFoundError = LookupError

    store_module = ModuleType("douban_hotlist.store")
    store_module.add_ignore = object()
    store_module.count_ignores = object()
    store_module.create_subscription = object()
    store_module.delete_subscription = object()
    store_module.get_snapshot = object()
    store_module.get_subscription = object()
    store_module.patch_subscription_filters = object()
    store_module.upsert_subscription = object()

    utils_module = ModuleType("douban_hotlist.utils")
    utils_module.canonical_list_url = lambda key: f"https://example.com/{key}"
    utils_module.extract_subject_id = lambda url: str(url)

    tg_bot_api_module = ModuleType("ports.tg_bot_api")
    tg_bot_api_module.tg_answer_callback = object()
    tg_bot_api_module.tg_edit_message_kb = object()
    tg_bot_api_module.tg_send_message = object()

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    callback_tokens_module = ModuleType("tg_bot.storage.tables.callback_tokens")
    callback_tokens_module.get_payload = lambda token: None
    callback_tokens_module.put_payload = lambda payload, ttl_sec=3600: "tok"

    rule_logic_module = ModuleType("tg_bot.features.hotlist.rule_logic")
    rule_logic_module.apply_rule_assignment = object()
    rule_logic_module.clear_rule_field = object()
    rule_logic_module.toggle_rule_flag = object()

    snapshot_module = ModuleType("tg_bot.features.hotlist.snapshot")
    snapshot_module.items_from_snapshot = object()

    ui_format_module = ModuleType("tg_bot.features.hotlist.ui_format")
    ui_format_module._read_flags = object()
    ui_format_module._render_hotlist_sub_receipt_text = object()

    ui_keyboard_module = ModuleType("tg_bot.features.hotlist.ui_keyboard")
    ui_keyboard_module._build_keyboard = object()

    ui_pages_module = ModuleType("tg_bot.features.hotlist.ui_pages")
    ui_pages_module._owner_chat_id = object()
    ui_pages_module._render_hotlist_panel_in_message = object()
    ui_pages_module._render_rules_panel_in_message = object()
    ui_pages_module.show_hotlist_add_help = object()
    ui_pages_module.show_hotlist_builtins_menu = object()
    ui_pages_module.show_hotlist_config_page = object()
    ui_pages_module.show_hotlist_menu = object()
    ui_pages_module.show_hotlist_preview = object()
    ui_pages_module.show_hotlist_root = object()
    ui_pages_module.show_hotlist_rules_hint = object()

    module = ModuleType("tg_bot.features.hotlist.ui_router_flow")
    module.__file__ = str(ROUTER_FLOW_PATH)
    module.__package__ = "tg_bot.features.hotlist"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "douban_hotlist": douban_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "douban_hotlist.client": client_module,
        "douban_hotlist.config_state": config_state_module,
        "douban_hotlist.models": models_module,
        "douban_hotlist.notify": notify_module,
        "douban_hotlist.parser": parser_module,
        "douban_hotlist.store": store_module,
        "douban_hotlist.utils": utils_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.storage.tables.callback_tokens": callback_tokens_module,
        "tg_bot.features.hotlist.rule_logic": rule_logic_module,
        "tg_bot.features.hotlist.snapshot": snapshot_module,
        "tg_bot.features.hotlist.ui_format": ui_format_module,
        "tg_bot.features.hotlist.ui_keyboard": ui_keyboard_module,
        "tg_bot.features.hotlist.ui_pages": ui_pages_module,
        "tg_bot.features.hotlist.ui_router_flow": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(ROUTER_FLOW_PATH.read_text(encoding="utf-8"), str(ROUTER_FLOW_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def _load_hotlist_package_with_fake_prefix_module(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    feature_registry = ModuleType("tg_bot.app.feature_registry")
    feature_registry.CallbackRegistry = object()
    feature_registry.CommandRegistry = object()
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__file__ = str(PACKAGE_PATH)
    hotlist_pkg.__package__ = "tg_bot.features.hotlist"
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.app.feature_registry": feature_registry,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), hotlist_pkg.__dict__)
    return hotlist_pkg, prefixes_module


def test_hotlist_rules_page_buttons_follow_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module = _load_rules_page_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist_new:")
    state = module.HotlistRulesPageState(
        list_title="高分电影",
        list_key="hk",
        cur_rating=8.0,
        block_unrated=True,
        cur_atop=5,
        y_min=2010,
        y_max=2024,
        kw_w=["悬疑"],
        kw_b=["综艺"],
        tg_w=["movie"],
        tg_b=["reality"],
        strict=True,
        rules_one="min_rating>=8",
        now_ts="2026-03-27 12:00:00",
    )

    _, keyboard = module.render_rules_panel_page(state, token="tok-1", page="main")

    assert keyboard[0][0]["callback_data"] == "hotlist_new:rpage:tok-1:rating"
    assert keyboard[-1][0]["callback_data"] == "hotlist_new:ruleclear:tok-1"
    assert keyboard[-1][1]["callback_data"] == "hotlist_new:main:tok-1"


def test_hotlist_rules_page_runtime_guidance_uses_comma_only_keyword_and_tag_input(monkeypatch) -> None:
    module, _prefixes_module = _load_rules_page_with_fake_prefix_modules(monkeypatch)
    state = module.HotlistRulesPageState(
        list_title="高分电影",
        list_key="hk",
        cur_rating=8.0,
        block_unrated=True,
        cur_atop=5,
        y_min=2010,
        y_max=2024,
        kw_w=["悬疑"],
        kw_b=["综艺"],
        tg_w=["movie"],
        tg_b=["reality"],
        strict=True,
        rules_one="min_rating>=8",
        now_ts="2026-03-27 12:00:00",
    )

    kw_text, _ = module.render_rules_panel_page(state, token="tok-1", page="kw")
    tag_text, _ = module.render_rules_panel_page(state, token="tok-1", page="tag")

    assert "说明：输入文本来设置（多个请用逗号分隔，支持中文逗号/分号）。" in kw_text
    assert "说明：输入文本来设置（多个请用逗号分隔，支持中文逗号/分号）。" in tag_text
    assert "逗号/空格分隔" not in kw_text
    assert "逗号/空格分隔" not in tag_text


def test_hotlist_ui_router_flow_parses_live_prefix(monkeypatch) -> None:
    module, prefixes_module = _load_ui_router_flow_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist_new:")

    ctx = module.parse_hotlist_callback(
        {
            "id": "cb-1",
            "data": "hotlist_new:open:tok-2:v=weird",
            "from": {"id": 7},
            "message": {"message_id": 11, "chat": {"id": 42}},
        }
    )

    assert ctx is not None
    assert ctx.token == "tok-2"
    assert ctx.action.name == "open"
    assert ctx.view == "main"


def test_hotlist_package_register_callbacks_uses_live_prefix(monkeypatch) -> None:
    package, prefixes_module = _load_hotlist_package_with_fake_prefix_module(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist_new:")

    reg = _Registry()
    package.register_callbacks(reg)

    assert reg.calls[0][0] == "hotlist_new:"
    assert reg.calls[0][2] == "hotlist"


def test_hotlist_router_rules_sources_do_not_freeze_prefix() -> None:
    rules_source = RULES_PAGE_PATH.read_text(encoding="utf-8")
    router_source = ROUTER_FLOW_PATH.read_text(encoding="utf-8")
    package_source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in rules_source
    assert rules_source.count("CBPrefix.HOTLIST") == 1
    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in router_source
    assert router_source.count("CBPrefix.HOTLIST") == 1
    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in package_source
