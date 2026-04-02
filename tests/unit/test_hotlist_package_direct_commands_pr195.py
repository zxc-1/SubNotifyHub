from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/hotlist/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_hotlist_package_command_wrappers_use_direct_live_commands_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    package = ModuleType("tg_bot.features.hotlist")
    package.__file__ = str(PACKAGE_PATH)
    package.__package__ = "tg_bot.features.hotlist"
    package.__path__ = []  # type: ignore[attr-defined]

    stale_handlers = ModuleType("tg_bot.features.hotlist.handlers")

    async def _stale_handler(*_args):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 stale hotlist.handlers 命令包装链")

    for name in (
        "handle_cmd_hotlist",
        "handle_cmd_hotlist_add",
        "handle_cmd_hotlist_builtin",
        "handle_cmd_hotlist_del",
        "handle_cmd_hotlist_ignore",
        "handle_cmd_hotlist_ignores",
        "handle_cmd_hotlist_unignore",
        "handle_cmd_hotlist_subs",
    ):
        setattr(stale_handlers, name, _stale_handler)

    live_commands = ModuleType("tg_bot.features.hotlist.commands")

    async def _live_command(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        return ("live-command", chat_id, user_id, chat_type, text)

    for name in (
        "handle_cmd_hotlist",
        "handle_cmd_hotlist_add",
        "handle_cmd_hotlist_builtin",
        "handle_cmd_hotlist_del",
        "handle_cmd_hotlist_ignore",
        "handle_cmd_hotlist_ignores",
        "handle_cmd_hotlist_unignore",
        "handle_cmd_hotlist_subs",
        "handle_cmd_hotlist_rules",
        "handle_cmd_hotlist_rule",
    ):
        setattr(live_commands, name, _live_command)

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": package,
        "tg_bot.features.hotlist.handlers": stale_handlers,
        "tg_bot.features.hotlist.commands": live_commands,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package.handlers = stale_handlers
    package.commands = ModuleType("stale_commands_alias")

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package.__dict__)

    assert asyncio.run(package.handle_cmd_hotlist(1, 2, "private", "ls")) == (
        "live-command",
        1,
        2,
        "private",
        "ls",
    )
    assert asyncio.run(package.handle_cmd_hotlist_builtin(3, 4, "group", "builtin")) == (
        "live-command",
        3,
        4,
        "group",
        "builtin",
    )
    assert asyncio.run(package.handle_cmd_hotlist_rules(5, 6, "group", "rules")) == (
        "live-command",
        5,
        6,
        "group",
        "rules",
    )


def test_hotlist_package_source_does_not_keep_handlers_helper_for_command_wrappers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.hotlist.handlers")' not in source
    assert 'import_module("tg_bot.features.hotlist.commands")' in source
    assert "return await _commands_module().handle_cmd_hotlist(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_add(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_builtin(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_del(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_ignore(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_ignores(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_unignore(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_subs(chat_id, user_id, chat_type, text)" in source
