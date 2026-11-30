from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

import douban_hotlist.config_state  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
COMMANDS_PATH = ROOT / "tg_bot/features/hotlist/commands.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_hotlist_commands_with_fake_ui_modules(monkeypatch) -> tuple[ModuleType, ModuleType]:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    hotlist_pkg = _make_package("tg_bot.features.hotlist")
    core_pkg = _make_package("core")
    douban_hotlist_pkg = _make_package("douban_hotlist")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        detail=lambda *args, **kwargs: None,
        warn=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )

    rules_module = ModuleType("douban_hotlist.rules")
    rules_module.format_auto_rules = lambda _rules: "rules"
    rules_module.read_auto_rules = lambda _filters: {}
    rules_module.read_top_n = lambda _filters: 0

    store_module = ModuleType("douban_hotlist.store")
    store_module.add_ignore = lambda *args, **kwargs: None
    store_module.count_ignores = lambda *args, **kwargs: 0
    store_module.delete_subscription = lambda *args, **kwargs: False
    store_module.get_subscription = lambda *args, **kwargs: None
    store_module.list_ignores = lambda *args, **kwargs: []
    store_module.list_subscriptions = lambda *args, **kwargs: []
    store_module.patch_subscription_filters = lambda *args, **kwargs: None
    store_module.remove_ignore = lambda *args, **kwargs: False
    store_module.create_subscription = lambda *args, **kwargs: True

    utils_module = ModuleType("douban_hotlist.utils")
    utils_module.canonical_list_url = lambda url: url
    utils_module.canonical_subject_url = lambda url: url
    utils_module.extract_list_key = lambda url: f"lk:{url}"
    utils_module.extract_subject_id = lambda url: 0

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(TG_CHAT_ID=0)

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_send_message = _noop_async

    rule_logic_module = ModuleType("tg_bot.features.hotlist.rule_logic")
    rule_logic_module.apply_rule_tokens = lambda rules, tokens: rules
    rule_logic_module.collect_deleted_rule_keys = lambda _tokens: []
    rule_logic_module.remove_rule_keys = lambda rules, _keys: rules

    commands = ModuleType("tg_bot.features.hotlist.commands")
    commands.__file__ = str(COMMANDS_PATH)
    commands.__package__ = "tg_bot.features.hotlist"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": hotlist_pkg,
        "core": core_pkg,
        "douban_hotlist": douban_hotlist_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "douban_hotlist.rules": rules_module,
        "douban_hotlist.store": store_module,
        "douban_hotlist.utils": utils_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.features.hotlist.rule_logic": rule_logic_module,
        "tg_bot.features.hotlist.commands": commands,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(COMMANDS_PATH.read_text(encoding="utf-8"), str(COMMANDS_PATH), "exec"), commands.__dict__)
    return commands, hotlist_pkg


def test_hotlist_commands_use_direct_live_ui_pages_submodule(monkeypatch) -> None:
    commands, hotlist_pkg = _load_hotlist_commands_with_fake_ui_modules(monkeypatch)
    sys_modules = __import__("sys").modules
    seen: list[tuple[str, int, int, str, int | None]] = []

    stale_ui = ModuleType("tg_bot.features.hotlist.ui")

    async def _stale_show_hotlist_root(**_kwargs) -> None:
        raise AssertionError("不应命中 stale hotlist.ui.show_hotlist_root")

    async def _stale_show_hotlist_builtins_menu(**_kwargs) -> None:
        raise AssertionError("不应命中 stale hotlist.ui.show_hotlist_builtins_menu")

    stale_ui.show_hotlist_root = _stale_show_hotlist_root
    stale_ui.show_hotlist_builtins_menu = _stale_show_hotlist_builtins_menu

    live_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")

    async def _live_show_hotlist_root(*, chat_id: int, user_id: int, chat_type: str, message_id: int | None = None) -> None:
        seen.append(("root", chat_id, user_id, chat_type, message_id))

    async def _live_show_hotlist_builtins_menu(
        *,
        chat_id: int,
        user_id: int,
        chat_type: str,
        page: int,
        message_id: int | None = None,
    ) -> None:
        seen.append((f"builtins:{page}", chat_id, user_id, chat_type, message_id))

    live_ui_pages.show_hotlist_root = _live_show_hotlist_root
    live_ui_pages.show_hotlist_builtins_menu = _live_show_hotlist_builtins_menu

    hotlist_pkg.ui = stale_ui
    hotlist_pkg.ui_pages = live_ui_pages

    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui", stale_ui)
    monkeypatch.setitem(sys_modules, "tg_bot.features.hotlist.ui_pages", live_ui_pages)

    asyncio.run(commands.handle_cmd_hotlist(42, 7, "private", ""))
    asyncio.run(commands.handle_cmd_hotlist_builtin(42, 7, "private", "/hotlist_builtin"))

    assert seen == [
        ("root", 42, 7, "private", None),
        ("builtins:0", 42, 7, "private", None),
    ]


def test_hotlist_commands_source_does_not_keep_ui_facade_imports() -> None:
    source = COMMANDS_PATH.read_text(encoding="utf-8")

    assert "from .ui import show_hotlist_root" not in source
    assert "from .ui import show_hotlist_builtins_menu" not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source
