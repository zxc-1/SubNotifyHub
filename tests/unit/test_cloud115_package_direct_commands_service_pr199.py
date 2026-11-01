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


def test_cloud115_package_uses_direct_live_dir_browser_queue_and_offline_submit_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    stale_handlers = ModuleType("tg_bot.features.cloud115.handlers")

    async def _stale_handler(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.handlers facade")

    stale_handlers.handle_cloud115_offline = _stale_handler
    stale_handlers.handle_cmd_dir = _stale_handler
    stale_handlers.handle_cmd_queue = _stale_handler

    stale_service = ModuleType("tg_bot.features.cloud115.service")
    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")
    live_commands = ModuleType("tg_bot.features.cloud115.commands")

    async def _live_handle_cloud115_offline(*args, **kwargs):
        return ("live-offline", args, kwargs)

    async def _live_handle_cmd_dir(*args, **kwargs):
        return ("live-dir-browser", args, kwargs)

    async def _live_handle_cmd_queue(*args, **kwargs):
        return ("live-queue", args, kwargs)

    async def _unexpected_command(*_args, **_kwargs):
        raise AssertionError("不应命中 live cloud115.commands facade")

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service facade")

    stale_service.handle_cloud115_offline = _stale_service_call
    live_offline_submit.handle_cloud115_offline = _live_handle_cloud115_offline
    live_dir_browser._start_dir_browser = _live_handle_cmd_dir
    live_queue.show_queue_overview = _live_handle_cmd_queue
    live_commands._handle_cmd_dir = _unexpected_command
    live_commands._handle_cmd_queue = _unexpected_command

    package_module = ModuleType("tg_bot.features.cloud115")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.cloud115"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.handlers = stale_handlers
    package_module.service = ModuleType("stale_service_alias")
    package_module.offline_submit = ModuleType("stale_offline_submit_alias")
    package_module.commands = ModuleType("stale_commands_alias")
    package_module.dir_browser = ModuleType("stale_dir_browser_alias")
    package_module.queue = ModuleType("stale_queue_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.handlers", stale_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.service", stale_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", live_offline_submit)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.commands", live_commands)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", live_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.queue", live_queue)

    install_cloud115_eager_sibling_fakes(monkeypatch)
    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module.handle_cloud115_offline(1, ["u1"], wp_path_id_override=2, user_id=3)) == (
        "live-offline",
        (1, ["u1"]),
        {"wp_path_id_override": 2, "user_id": 3},
    )
    assert asyncio.run(package_module.handle_cmd_dir(4, 5)) == (
        "live-dir-browser",
        (4, 5),
        {"edit_message_id": None},
    )
    assert asyncio.run(package_module.handle_cmd_queue(6)) == (
        "live-queue",
        (6,),
        {},
    )


def test_cloud115_package_source_does_not_keep_handlers_or_commands_helpers_for_small_commands_and_offline() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.handlers")' not in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline as _handle_cloud115_offline" in source
    assert 'import_module("tg_bot.features.cloud115.commands")' not in source
    assert "from tg_bot.features.cloud115.dir_browser import _start_dir_browser as _start_dir_browser_impl" in source
    assert "from tg_bot.features.cloud115.queue import show_queue_overview" in source
    assert "return await _handle_cloud115_offline(" in source
    assert "return await _start_dir_browser_impl(chat_id, user_id, edit_message_id=None)" in source
    assert "return await show_queue_overview(chat_id)" in source
