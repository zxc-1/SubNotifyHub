from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.cloud115_package_stub_support import install_cloud115_eager_sibling_fakes

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_package_uses_direct_live_dir_browser_and_queue_submodules_for_small_commands(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    stale_commands = ModuleType("stale_commands")

    async def _stale_command(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.commands facade")

    stale_commands._handle_cmd_dir = _stale_command
    stale_commands._handle_cmd_queue = _stale_command

    live_commands = ModuleType("tg_bot.features.cloud115.commands")

    async def _unexpected_command(*_args, **_kwargs):
        raise AssertionError("不应命中 live cloud115.commands facade")

    live_commands._handle_cmd_dir = _unexpected_command
    live_commands._handle_cmd_queue = _unexpected_command

    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")

    async def _dir_v2(*args, **kwargs):
        return ("dir-v2", args, kwargs)

    async def _queue_v2(*args, **kwargs):
        return ("queue-v2", args, kwargs)

    live_dir_browser._start_dir_browser = _dir_v2
    live_queue.show_queue_overview = _queue_v2

    package_module = ModuleType("tg_bot.features.cloud115")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.cloud115"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.commands = stale_commands
    package_module.dir_browser = ModuleType("stale_dir_browser_alias")
    package_module.queue = ModuleType("stale_queue_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.commands", live_commands)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", live_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.queue", live_queue)

    install_cloud115_eager_sibling_fakes(monkeypatch)
    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module._handle_cmd_dir(1, 2)) == ("dir-v2", (1, 2), {"edit_message_id": None})
    assert asyncio.run(package_module.handle_cmd_dir(3, 4)) == ("dir-v2", (3, 4), {"edit_message_id": None})
    assert asyncio.run(package_module._handle_cmd_queue(5)) == ("queue-v2", (5,), {})
    assert asyncio.run(package_module.handle_cmd_queue(6)) == ("queue-v2", (6,), {})


def test_cloud115_package_source_does_not_keep_commands_helper_for_small_command_wrappers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.commands")' not in source
    assert "from tg_bot.features.cloud115.dir_browser import _start_dir_browser as _start_dir_browser_impl" in source
    assert "from tg_bot.features.cloud115.queue import show_queue_overview" in source
    assert "return await _start_dir_browser_impl(chat_id, user_id, edit_message_id=None)" in source
    assert "return await show_queue_overview(chat_id)" in source
