from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/cloud115/views.py"
COMMANDS_PATH = ROOT / "tg_bot/features/cloud115/commands.py"
HANDLERS_PATH = ROOT / "tg_bot/features/cloud115/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_views_and_commands_use_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    stale_dir_browser = ModuleType("stale_dir_browser")
    stale_dir_browser._start_dir_browser = object()
    stale_offdir_picker = ModuleType("stale_offdir_picker")
    stale_offdir_picker.start_offdir_picker = object()
    stale_views = ModuleType("stale_views")

    async def _stale_start_dir_browser(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.views facade")

    stale_views._start_dir_browser = _stale_start_dir_browser
    stale_queue = ModuleType("stale_queue")
    stale_queue.show_queue_overview = object()

    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")

    async def _start_dir_v2(*args, **kwargs):
        return ("dir-v2", args, kwargs)

    async def _start_picker_v2(*args, **kwargs):
        return ("picker-v2", args, kwargs)

    async def _queue_v2(*args, **kwargs):
        return ("queue-v2", args, kwargs)

    live_dir_browser._start_dir_browser = _start_dir_v2
    live_offdir_picker.start_offdir_picker = _start_picker_v2
    live_queue.show_queue_overview = _queue_v2

    views = ModuleType("tg_bot.features.cloud115.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.cloud115"

    commands = ModuleType("tg_bot.features.cloud115.commands")
    commands.__file__ = str(COMMANDS_PATH)
    commands.__package__ = "tg_bot.features.cloud115"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", live_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offdir_picker", live_offdir_picker)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.views", stale_views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.queue", live_queue)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.commands", commands)
    cloud115_pkg.dir_browser = stale_dir_browser
    cloud115_pkg.offdir_picker = stale_offdir_picker
    cloud115_pkg.views = stale_views
    cloud115_pkg.queue = stale_queue

    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)
    exec(compile(COMMANDS_PATH.read_text(encoding="utf-8"), str(COMMANDS_PATH), "exec"), commands.__dict__)

    assert asyncio.run(views._start_dir_browser(1, 2, edit_message_id=3)) == ("dir-v2", (1, 2), {"edit_message_id": 3})
    assert asyncio.run(views.start_offdir_picker(4, 5, ["u1"], edit_message_id=6)) == (
        "picker-v2",
        (4, 5, ["u1"]),
        {"edit_message_id": 6},
    )
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.views", stale_views)
    assert asyncio.run(commands._handle_cmd_dir(7, 8)) == ("dir-v2", (7, 8), {"edit_message_id": None})
    assert asyncio.run(commands._handle_cmd_queue(9)) == ("queue-v2", (9,), {})


def test_cloud115_handlers_use_direct_commands_login_persistence_and_offline_submit_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    common_pkg = _make_package("tg_bot.common")

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = object

    stale_commands = ModuleType("stale_commands")
    stale_dir_browser = ModuleType("stale_dir_browser")
    stale_queue = ModuleType("stale_queue")
    stale_service = ModuleType("stale_service")
    stale_offline_submit = ModuleType("stale_offline_submit")

    async def _stale_command(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.commands facade")

    stale_commands._handle_cmd_dir = _stale_command
    stale_commands._handle_cmd_queue = _stale_command
    stale_offline_submit.handle_cloud115_offline = object()
    stale_service.start_qrcode_login = object()
    stale_service.persist_cloud115_cookie_async = object()
    stale_service.persist_cloud115_dir_async = object()

    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")
    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    live_login = ModuleType("tg_bot.features.cloud115.login")
    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    async def _cmd_dir_v2(*args, **kwargs):
        return ("cmd-dir-v2", args, kwargs)

    async def _queue_v2(*args, **kwargs):
        return ("cmd-queue-v2", args, kwargs)

    async def _offline_v2(*args, **kwargs):
        return [("offline-v2", args, kwargs)]

    async def _login_v2(*args, **kwargs):
        return ("login-v2", args, kwargs)

    async def _cookie_v2(*args, **kwargs):
        return ("cookie-v2", args, kwargs)

    async def _dir_v2(*args, **kwargs):
        return ("persist-dir-v2", args, kwargs)

    live_dir_browser._start_dir_browser = _cmd_dir_v2
    live_queue.show_queue_overview = _queue_v2
    live_offline_submit.handle_cloud115_offline = _offline_v2
    live_login.start_qrcode_login = _login_v2
    live_persistence.persist_cloud115_cookie_async = _cookie_v2
    live_persistence.persist_cloud115_dir_async = _dir_v2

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
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", live_offline_submit)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.login", live_login)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.persistence", live_persistence)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.handlers", handlers)
    cloud115_pkg.commands = stale_commands
    cloud115_pkg.dir_browser = stale_dir_browser
    cloud115_pkg.queue = stale_queue
    cloud115_pkg.offline_submit = stale_offline_submit
    cloud115_pkg.login = object()
    cloud115_pkg.persistence = object()

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert asyncio.run(handlers.handle_cmd_dir(1, 2)) == ("cmd-dir-v2", (1, 2), {"edit_message_id": None})
    assert asyncio.run(handlers.handle_cmd_queue(3)) == ("cmd-queue-v2", (3,), {})
    assert asyncio.run(handlers.handle_cloud115_offline(4, ["u1"], wp_path_id_override=5, user_id=6)) == [
        ("offline-v2", (4, ["u1"]), {"wp_path_id_override": 5, "user_id": 6})
    ]
    assert asyncio.run(handlers.start_qrcode_login()) == ("login-v2", (), {})
    assert asyncio.run(handlers.persist_cloud115_cookie_async("cookie")) == ("cookie-v2", ("cookie",), {})
    assert asyncio.run(handlers.persist_cloud115_dir_async("cid", "目录")) == (
        "persist-dir-v2",
        ("cid", "目录"),
        {},
    )


def test_cloud115_sources_use_direct_submodule_helpers() -> None:
    views_source = VIEWS_PATH.read_text(encoding="utf-8")
    commands_source = COMMANDS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from . import dir_browser" not in views_source
    assert "from . import offdir_picker" not in views_source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in views_source
    assert 'import_module("tg_bot.features.cloud115.offdir_picker")' in views_source

    assert "from . import views" not in commands_source
    assert "from . import queue" not in commands_source
    assert 'import_module("tg_bot.features.cloud115.views")' not in commands_source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in commands_source
    assert 'import_module("tg_bot.features.cloud115.queue")' in commands_source

    assert "from . import commands" not in handlers_source
    assert "from . import service" not in handlers_source
    assert 'import_module("tg_bot.features.cloud115.commands")' not in handlers_source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in handlers_source
    assert 'import_module("tg_bot.features.cloud115.queue")' in handlers_source
    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in handlers_source
    assert 'import_module("tg_bot.features.cloud115.service")' not in handlers_source
    assert 'import_module("tg_bot.features.cloud115.login")' in handlers_source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in handlers_source
