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


def _load_hotlist_package_with_stale_aliases(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HOTLIST="hotlist:")

    stale_callbacks = ModuleType("stale_callbacks")

    async def _stale_callback(_cb):  # type: ignore[no-untyped-def]
        seen.append("stale-callback")
        return "stale-callback"

    stale_callbacks.handle_hotlist_callback = _stale_callback

    stale_handlers = ModuleType("stale_handlers")

    async def _stale_handler(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-handler")
        return "stale-handler"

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

    stale_commands = ModuleType("stale_commands")

    async def _stale_command(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-command")
        return "stale-command"

    stale_commands.handle_cmd_hotlist_rules = _stale_command
    stale_commands.handle_cmd_hotlist_rule = _stale_command

    stale_views = ModuleType("stale_views")

    async def _stale_preview(**_kwargs):  # type: ignore[no-untyped-def]
        seen.append("stale-preview")
        return "stale-preview"

    stale_views.show_hotlist_preview = _stale_preview
    stale_views.is_douban_hotlist_url = lambda _url: (_ for _ in ()).throw(AssertionError("不应命中 stale views"))

    live_flow = ModuleType("tg_bot.features.hotlist.ui_router_flow")

    async def _live_callback(cb):  # type: ignore[no-untyped-def]
        seen.append(f"callback:{cb['data']}")
        return ("live-callback", cb)

    live_flow.handle_hotlist_callback = _live_callback

    live_commands = ModuleType("tg_bot.features.hotlist.commands")

    async def _live_command(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        seen.append(f"command:{chat_id}:{user_id}:{chat_type}:{text}")
        return "live-command"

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

    live_ui_pages = ModuleType("tg_bot.features.hotlist.ui_pages")

    async def _live_preview(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"preview:{kwargs['url']}:{kwargs['chat_type']}")
        return "live-preview"

    def _live_match(url):  # type: ignore[no-untyped-def]
        seen.append(f"match:{url}")
        return url.startswith("https://movie.douban.com/")

    live_ui_pages.show_hotlist_preview = _live_preview
    live_ui_pages.is_douban_hotlist_url = _live_match

    package = ModuleType("tg_bot.features.hotlist")
    package.__file__ = str(PACKAGE_PATH)
    package.__package__ = "tg_bot.features.hotlist"
    package.__path__ = []  # type: ignore[attr-defined]

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hotlist": package,
        "tg_bot.features.hotlist.callbacks": stale_callbacks,
        "tg_bot.features.hotlist.ui_router_flow": live_flow,
        "tg_bot.features.hotlist.commands": live_commands,
        "tg_bot.features.hotlist.views": stale_views,
        "tg_bot.features.hotlist.ui_pages": live_ui_pages,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package.callbacks = stale_callbacks
    package.ui_router_flow = ModuleType("stale_flow")
    package.handlers = stale_handlers
    package.commands = stale_commands
    package.views = stale_views
    package.ui_pages = ModuleType("stale_ui_pages")

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package.__dict__)
    return package, seen


def test_hotlist_package_wrappers_use_direct_live_submodules(monkeypatch) -> None:
    package, seen = _load_hotlist_package_with_stale_aliases(monkeypatch)

    assert asyncio.run(package.handle_hotlist_callback({"data": "hotlist:menu"})) == (
        "live-callback",
        {"data": "hotlist:menu"},
    )
    assert asyncio.run(package.handle_cmd_hotlist(1, 2, "private", "a")) == "live-command"
    assert asyncio.run(package.handle_cmd_hotlist_rules(3, 4, "group", "b")) == "live-command"
    assert (
        asyncio.run(
            package.show_hotlist_preview(
                chat_id=5,
                user_id=6,
                chat_type="private",
                url="https://movie.douban.com/chart",
                message_id=7,
            )
        )
        == "live-preview"
    )
    assert package.is_douban_hotlist_url("https://movie.douban.com/top250") is True
    assert seen == [
        "callback:hotlist:menu",
        "command:1:2:private:a",
        "command:3:4:group:b",
        "preview:https://movie.douban.com/chart:private",
        "match:https://movie.douban.com/top250",
    ]


def test_hotlist_package_source_uses_direct_submodule_helpers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source
    assert "from . import commands" not in source
    assert "from . import views" not in source
    assert 'import_module("tg_bot.features.hotlist.callbacks")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_router_flow")' in source
    assert 'import_module("tg_bot.features.hotlist.handlers")' not in source
    assert 'import_module("tg_bot.features.hotlist.commands")' in source
    assert 'import_module("tg_bot.features.hotlist.views")' not in source
    assert 'import_module("tg_bot.features.hotlist.ui_pages")' in source
    assert "return await _ui_router_flow_module().handle_hotlist_callback(cb)" in source
    assert "return await _commands_module().handle_cmd_hotlist(chat_id, user_id, chat_type, text)" in source
    assert "return await _commands_module().handle_cmd_hotlist_rules(chat_id, user_id, chat_type, text)" in source
    assert "return await _ui_pages_module().show_hotlist_preview(" in source
    assert "return _ui_pages_module().is_douban_hotlist_url(url)" in source
