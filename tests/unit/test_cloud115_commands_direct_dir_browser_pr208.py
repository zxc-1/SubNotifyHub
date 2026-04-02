from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
COMMANDS_PATH = ROOT / "tg_bot/features/cloud115/commands.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_commands_use_direct_live_dir_browser_and_queue_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    stale_views = ModuleType("tg_bot.features.cloud115.views")

    async def _stale_start_dir_browser(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.views facade")

    stale_views._start_dir_browser = _stale_start_dir_browser

    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")

    async def _live_start_dir_browser(*args, **kwargs):
        return ("live-dir-browser", args, kwargs)

    async def _live_show_queue_overview(*args, **kwargs):
        return ("live-queue", args, kwargs)

    live_dir_browser._start_dir_browser = _live_start_dir_browser
    live_queue.show_queue_overview = _live_show_queue_overview

    commands_module = ModuleType("tg_bot.features.cloud115.commands")
    commands_module.__file__ = str(COMMANDS_PATH)
    commands_module.__package__ = "tg_bot.features.cloud115"

    cloud115_pkg.views = stale_views
    cloud115_pkg.dir_browser = ModuleType("stale_dir_browser_alias")
    cloud115_pkg.queue = ModuleType("stale_queue_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.views", stale_views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", live_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.queue", live_queue)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.commands", commands_module)

    exec(compile(COMMANDS_PATH.read_text(encoding="utf-8"), str(COMMANDS_PATH), "exec"), commands_module.__dict__)

    assert asyncio.run(commands_module._handle_cmd_dir(7, 8)) == (
        "live-dir-browser",
        (7, 8),
        {"edit_message_id": None},
    )
    assert asyncio.run(commands_module._handle_cmd_queue(9)) == ("live-queue", (9,), {})


def test_cloud115_commands_source_does_not_keep_views_helper_for_dir_command() -> None:
    source = COMMANDS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.views")' not in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.queue")' in source
    assert "return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)" in source
