from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/cloud115/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_handlers_use_direct_live_dir_browser_queue_and_offline_submit_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    common_pkg = _make_package("tg_bot.common")

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = object

    stale_commands = ModuleType("stale_commands")

    async def _stale_cmd(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.commands facade")

    stale_commands._handle_cmd_dir = _stale_cmd
    stale_commands._handle_cmd_queue = _stale_cmd

    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")
    stale_service = ModuleType("stale_service")
    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")

    async def _dir_v2(*args, **kwargs):
        return ("dir-v2", args, kwargs)

    async def _queue_v2(*args, **kwargs):
        return ("queue-v2", args, kwargs)

    async def _offline_v2(*args, **kwargs):
        return [("offline-v2", args, kwargs)]

    live_dir_browser._start_dir_browser = _dir_v2
    live_queue.show_queue_overview = _queue_v2

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service facade")

    stale_service.handle_cloud115_offline = _stale_service_call
    live_offline_submit.handle_cloud115_offline = _offline_v2

    handlers = ModuleType("tg_bot.features.cloud115.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.cloud115"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common.outmsg", outmsg_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.commands", stale_commands)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", live_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.queue", live_queue)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.service", stale_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", live_offline_submit)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.handlers", handlers)
    cloud115_pkg.commands = stale_commands
    cloud115_pkg.dir_browser = ModuleType("stale_dir_browser_alias")
    cloud115_pkg.queue = ModuleType("stale_queue_alias")
    cloud115_pkg.service = ModuleType("stale_service_alias")
    cloud115_pkg.offline_submit = ModuleType("stale_offline_submit_alias")

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert asyncio.run(handlers.handle_cmd_dir(1, 2)) == ("dir-v2", (1, 2), {"edit_message_id": None})
    assert asyncio.run(handlers.handle_cmd_queue(3)) == ("queue-v2", (3,), {})
    assert asyncio.run(handlers.handle_cloud115_offline(4, ["u1"], wp_path_id_override=5, user_id=6)) == [
        ("offline-v2", (4, ["u1"]), {"wp_path_id_override": 5, "user_id": 6})
    ]


def test_cloud115_handlers_source_does_not_keep_commands_helper_for_small_commands() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.commands")' not in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.queue")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "return await _dir_browser_module()._start_dir_browser(chat_id, user_id, edit_message_id=None)" in source
    assert "return await _queue_module().show_queue_overview(chat_id)" in source
