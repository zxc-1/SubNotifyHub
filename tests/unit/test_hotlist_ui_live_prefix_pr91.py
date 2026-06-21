from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
UI_KEYBOARD_PATH = ROOT / "tg_bot/features/hotlist/ui_keyboard.py"
UI_FORMAT_PATH = ROOT / "tg_bot/features/hotlist/ui_format.py"
UI_PAGES_PATH = ROOT / "tg_bot/features/hotlist/ui_pages.py"


def _load_hotlist_ui_keyboard_with_fake_prefix_modules(monkeypatch):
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

    module = ModuleType("tg_bot.features.hotlist.ui_keyboard")
    module.__file__ = str(UI_KEYBOARD_PATH)
    module.__package__ = "tg_bot.features.hotlist"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.hotlist.ui_keyboard": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(UI_KEYBOARD_PATH.read_text(encoding="utf-8"), str(UI_KEYBOARD_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def _load_hotlist_ui_format_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_pkg = ModuleType("tg_bot.features.hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    douban_pkg = ModuleType("douban_hotlist")
    douban_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    rules_module = ModuleType("douban_hotlist.rules")
    rules_module.format_auto_rules = lambda rules: f"rules:{rules}"
    rules_module.read_auto_rules = lambda filters: dict(filters or {})
    rules_module.read_backfill_cursor = lambda filters: int((filters or {}).get("backfill_cursor") or 0)
    rules_module.read_flags = lambda filters: (True, False, True)
    rules_module.read_page_size = lambda filters: int((filters or {}).get("page_size") or 20)
    rules_module.read_sub_policy = lambda filters: str((filters or {}).get("sub_policy") or "new_only")
    rules_module.read_top_n = lambda filters: (filters or {}).get("top_n")

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    module = ModuleType("tg_bot.features.hotlist.ui_format")
    module.__file__ = str(UI_FORMAT_PATH)
    module.__package__ = "tg_bot.features.hotlist"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "douban_hotlist": douban_pkg,
        "core": core_pkg,
        "core.logging": logging_module,
        "douban_hotlist.rules": rules_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.hotlist.ui_format": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(UI_FORMAT_PATH.read_text(encoding="utf-8"), str(UI_FORMAT_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def _load_hotlist_ui_pages_with_fake_modules(monkeypatch):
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

    async def _fetch_text(_url):
        return "<html></html>"

    client_module.fetch_text = _fetch_text

    notify_module = ModuleType("douban_hotlist.notify")
    notify_module.build_preview_message = lambda **kwargs: f"preview:{kwargs.get('list_title') or ''}"

    parser_module = ModuleType("douban_hotlist.parser")
    parser_module.parse_hotlist_page = lambda list_url, _html: SimpleNamespace(items=[], list_title="榜单", list_url=list_url)

    rules_module = ModuleType("douban_hotlist.rules")
    rules_module.read_auto_rules = lambda filters: dict(filters or {})
    rules_module.format_auto_rules = lambda rules: str(rules or {})

    store_module = ModuleType("douban_hotlist.store")
    store_module.count_ignores = lambda **kwargs: 0
    store_module.get_snapshot = lambda list_key: {"list_title": f"榜单-{list_key}"}
    store_module.get_subscription = lambda **kwargs: None
    store_module.list_subscriptions = lambda **kwargs: []

    builtins_module = ModuleType("douban_hotlist.builtins")
    builtins_module.get_builtin_lists = lambda: []

    utils_module = ModuleType("douban_hotlist.utils")
    utils_module.canonical_list_url = lambda key: f"https://movie.douban.com/subject_collection/{key}/"
    utils_module.extract_list_key = lambda url: str(url).rstrip("/").split("/")[-1] or "hk"

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(
        TG_CHAT_ID=0,
        HOTLIST_POLL_INTERVAL_SEC=1800,
        HOTLIST_AUTO_CREATE_SUBS=True,
    )

    edit_calls: list[dict[str, object]] = []

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _edit_message_kb(chat_id, message_id, text, reply_markup=None):
        edit_calls.append(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "reply_markup": reply_markup,
            }
        )

    async def _send_message_ret(chat_id, text, reply_markup=None):
        edit_calls.append(
            {
                "chat_id": chat_id,
                "message_id": 0,
                "text": text,
                "reply_markup": reply_markup,
            }
        )
        return 9000 + len(edit_calls)

    tg_bot_api_module.tg_edit_message_kb = _edit_message_kb
    tg_bot_api_module.tg_send_message_ret = _send_message_ret

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    callback_tokens_module = ModuleType("tg_bot.storage.tables.callback_tokens")
    token_counter = {"value": 0}

    def _put_payload(payload, ttl_sec=3600):
        del payload, ttl_sec
        token_counter["value"] += 1
        return f"tok-{token_counter['value']}"

    callback_tokens_module.put_payload = _put_payload

    ui_format_module = ModuleType("tg_bot.features.hotlist.ui_format")
    ui_format_module._read_flags = lambda **kwargs: (True, False, True, None, "", "new_only", 20, 0)

    ui_keyboard_module = ModuleType("tg_bot.features.hotlist.ui_keyboard")
    ui_keyboard_module._build_keyboard = lambda **kwargs: []

    rules_page_module = ModuleType("tg_bot.features.hotlist.rules_page")
    rules_page_module.HotlistRulesPageState = SimpleNamespace

    def _render_rules_panel_page(state, *, token, page):  # type: ignore[no-untyped-def]
        del token, page
        return f"block={state.block_unrated};strict={state.strict}", []

    rules_page_module.render_rules_panel_page = _render_rules_panel_page

    module = ModuleType("tg_bot.features.hotlist.ui_pages")
    module.__file__ = str(UI_PAGES_PATH)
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
        "douban_hotlist.notify": notify_module,
        "douban_hotlist.parser": parser_module,
        "douban_hotlist.rules": rules_module,
        "douban_hotlist.store": store_module,
        "douban_hotlist.builtins": builtins_module,
        "douban_hotlist.utils": utils_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.storage.tables.callback_tokens": callback_tokens_module,
        "tg_bot.features.hotlist.ui_format": ui_format_module,
        "tg_bot.features.hotlist.ui_keyboard": ui_keyboard_module,
        "tg_bot.features.hotlist.rules_page": rules_page_module,
        "tg_bot.features.hotlist.ui_pages": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(UI_PAGES_PATH.read_text(encoding="utf-8"), str(UI_PAGES_PATH), "exec"), module.__dict__)
    return module, prefixes_module, store_module, builtins_module, edit_calls


def test_hotlist_ui_keyboard_callbacks_follow_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module = _load_hotlist_ui_keyboard_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist_new:")

    main_rows = module._build_keyboard(
        token="tok-1",
        subscribed=True,
        list_url="https://movie.douban.com/subject_collection/hk/",
        notify_new=True,
        notify_auto=False,
        auto_create_on=True,
        preview_subject_ids=[],
        back_token="back-1",
        home_token="home-1",
    )
    more_rows = module._build_keyboard(
        token="tok-2",
        subscribed=True,
        list_url="https://movie.douban.com/subject_collection/hk/",
        notify_new=True,
        notify_auto=False,
        auto_create_on=True,
        preview_subject_ids=[],
        view="more",
    )

    assert main_rows[0][0]["callback_data"] == "hotlist_new:menu:back-1"
    assert main_rows[0][1]["callback_data"] == "hotlist_new:root:home-1"
    assert main_rows[1][1]["callback_data"] == "hotlist_new:more:tok-1:v=main"
    assert more_rows[0][0]["callback_data"] == "hotlist_new:main:tok-2:v=more"


def test_hotlist_ui_format_receipt_toggle_follows_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module = _load_hotlist_ui_format_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist_new:")

    collapsed = module._render_hotlist_sub_receipt_text(
        {
            "list_title": "高分电影",
            "items": [{"title": "A"}, {"title": "B"}, {"title": "C"}, {"title": "D"}],
        },
        expanded=False,
        token="tok-3",
    )[1]
    expanded = module._render_hotlist_sub_receipt_text(
        {
            "list_title": "高分电影",
            "items": [{"title": "A"}, {"title": "B"}, {"title": "C"}, {"title": "D"}],
        },
        expanded=True,
        token="tok-3",
    )[1]

    assert collapsed["inline_keyboard"][0][0]["callback_data"] == "hotlist_new:exp:tok-3"
    assert expanded["inline_keyboard"][0][0]["callback_data"] == "hotlist_new:col:tok-3"


def test_hotlist_ui_pages_callbacks_follow_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module, store_module, builtins_module, edit_calls = _load_hotlist_ui_pages_with_fake_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist_new:")
    store_module.list_subscriptions = lambda **kwargs: [
        {"list_key": f"mine-{index}", "list_url": f"https://movie.douban.com/subject_collection/mine-{index}/", "list_title": f"我的榜单{index}"}
        for index in range(9)
    ]
    builtins_module.get_builtin_lists = lambda: [{"key": f"builtin-{index}", "title": f"内置榜单{index}"} for index in range(9)]

    asyncio.run(module.show_hotlist_root(chat_id=1, user_id=2, chat_type="private", message_id=11))
    asyncio.run(module.show_hotlist_add_help(chat_id=1, user_id=2, chat_type="private", message_id=12))
    asyncio.run(module.show_hotlist_config_page(chat_id=1, user_id=2, chat_type="private", message_id=13))
    asyncio.run(module.show_hotlist_rules_hint(chat_id=1, user_id=2, chat_type="private", message_id=14))
    asyncio.run(module.show_hotlist_menu(chat_id=1, user_id=2, chat_type="private", page=0, message_id=15))
    asyncio.run(module.show_hotlist_builtins_menu(chat_id=1, user_id=2, chat_type="private", page=0, message_id=16))

    root_kb = edit_calls[0]["reply_markup"]["inline_keyboard"]
    add_kb = edit_calls[1]["reply_markup"]["inline_keyboard"]
    cfg_kb = edit_calls[2]["reply_markup"]["inline_keyboard"]
    rules_kb = edit_calls[3]["reply_markup"]["inline_keyboard"]
    menu_kb = edit_calls[4]["reply_markup"]["inline_keyboard"]
    builtins_kb = edit_calls[5]["reply_markup"]["inline_keyboard"]

    assert root_kb[0][0]["callback_data"].startswith("hotlist_new:my:")
    assert root_kb[1][1]["callback_data"].startswith("hotlist_new:rulesmenu:")
    assert add_kb[0][0]["callback_data"].startswith("hotlist_new:root:")
    assert cfg_kb[0][0]["callback_data"].startswith("hotlist_new:root:")
    assert rules_kb[0][0]["callback_data"].startswith("hotlist_new:root:")
    assert menu_kb[0][0]["callback_data"].startswith("hotlist_new:open:")
    assert menu_kb[-2][0]["callback_data"].startswith("hotlist_new:add:")
    assert menu_kb[-2][1]["callback_data"].startswith("hotlist_new:builtins:")
    assert menu_kb[-1][0]["callback_data"].startswith("hotlist_new:root:")
    assert builtins_kb[0][0]["callback_data"].startswith("hotlist_new:bopen:")
    assert builtins_kb[-2][0]["callback_data"].startswith("hotlist_new:builtins:")
    assert builtins_kb[-1][0]["callback_data"].startswith("hotlist_new:menugoto:")
    assert builtins_kb[-1][1]["callback_data"].startswith("hotlist_new:root:")


def test_hotlist_config_page_parses_string_false_auto_create(monkeypatch) -> None:
    module, _prefixes_module, _store_module, _builtins_module, edit_calls = _load_hotlist_ui_pages_with_fake_modules(monkeypatch)
    module.get_settings = lambda: SimpleNamespace(
        TG_CHAT_ID=0,
        HOTLIST_POLL_INTERVAL_SEC=1800,
        HOTLIST_AUTO_CREATE_SUBS="false",
    )

    asyncio.run(module.show_hotlist_config_page(chat_id=1, user_id=2, chat_type="private", message_id=13))

    assert "自动建订阅任务：关闭" in str(edit_calls[-1]["text"])


def test_hotlist_config_page_defaults_corrupt_poll_interval(monkeypatch) -> None:
    module, _prefixes_module, _store_module, _builtins_module, edit_calls = _load_hotlist_ui_pages_with_fake_modules(monkeypatch)
    module.get_settings = lambda: SimpleNamespace(
        TG_CHAT_ID=0,
        HOTLIST_POLL_INTERVAL_SEC="oops",
        HOTLIST_AUTO_CREATE_SUBS=True,
    )

    asyncio.run(module.show_hotlist_config_page(chat_id=1, user_id=2, chat_type="private", message_id=13))

    assert "轮询间隔：3600 秒" in str(edit_calls[-1]["text"])


def test_hotlist_rules_panel_parses_string_false_rule_flags(monkeypatch) -> None:
    module, _prefixes_module, store_module, _builtins_module, edit_calls = _load_hotlist_ui_pages_with_fake_modules(monkeypatch)
    get_subscription = lambda **kwargs: {  # noqa: E731, ARG005
        "filters": {
            "block_unrated": "false",
            "strict_meta": "false",
        }
    }
    store_module.get_subscription = get_subscription
    module.get_subscription = get_subscription

    asyncio.run(
        module.render_rules_panel_in_message(
            chat_id=1,
            user_id=2,
            chat_type="private",
            list_key="mine",
            list_url="https://movie.douban.com/subject_collection/mine/",
            message_id=13,
            token="tok",
        )
    )

    assert edit_calls[-1]["text"] == "block=False;strict=False"


def test_hotlist_ui_sources_do_not_freeze_prefix() -> None:
    keyboard_source = UI_KEYBOARD_PATH.read_text(encoding="utf-8")
    format_source = UI_FORMAT_PATH.read_text(encoding="utf-8")
    pages_source = UI_PAGES_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in keyboard_source
    assert keyboard_source.count("CBPrefix.HOTLIST") == 1
    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in format_source
    assert format_source.count("CBPrefix.HOTLIST") == 1
    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in pages_source
    assert pages_source.count("CBPrefix.HOTLIST") == 1
