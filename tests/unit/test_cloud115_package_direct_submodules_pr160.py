from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


class _FakeReg:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, str]] = []

    def add_prefix(self, prefix, handler, *, name: str) -> None:  # type: ignore[no-untyped-def]
        self.calls.append((prefix, handler, name))


def _load_cloud115_package_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    cloud115_pkg.__file__ = str(PACKAGE_PATH)
    cloud115_pkg.__package__ = "tg_bot.features.cloud115"

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = type(
        "CBPrefix",
        (),
        {
            "C115_QR": "live-qr:",
            "C115_QRSEL": "live-qrsel:",
            "C115_DIR": "live-dir:",
            "C115_OFFDIR": "live-offdir:",
            "C115_DUP": "live-dup:",
            "C115_COPY": "live-copy:",
            "C115_FILE": "live-file:",
        },
    )

    stale_extract = ModuleType("stale_extract")
    stale_extract._decode_wrapped_link = "stale-decode"
    stale_extract._extract_cloud115_offline_urls = "stale-private-extract"
    stale_extract.extract_cloud115_offline_urls = "stale-public-extract"

    live_extract = ModuleType("tg_bot.features.cloud115.extract")
    live_extract._decode_wrapped_link = "live-decode"
    live_extract._extract_cloud115_offline_urls = "live-private-extract"
    live_extract.extract_cloud115_offline_urls = "live-public-extract"

    stale_offline_file_confirm = ModuleType("stale_offline_file_confirm")
    stale_offline_file_confirm._process_115file_callback = "stale-file-callback"

    live_offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    live_offline_file_confirm._process_115file_callback = "live-file-callback"

    stale_service = ModuleType("stale_service")
    stale_service._QR_CB_PREFIX = "stale-qr:"
    stale_service._QRSEL_CB_PREFIX = "stale-qrsel:"
    stale_service._DIR_CB_PREFIX = "stale-dir:"
    stale_service._OFFDIR_CB_PREFIX = "stale-offdir:"
    stale_service._DUP_CB_PREFIX = "stale-dup:"
    stale_service._COPY_CB_PREFIX = "stale-copy:"

    stale_persistence = ModuleType("stale_persistence")
    stale_persistence._persist_cloud115_cookie = "stale-cookie"
    stale_persistence._persist_cloud115_dir = "stale-dir-persist"

    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")
    live_persistence._persist_cloud115_cookie = "live-cookie"
    live_persistence._persist_cloud115_dir = "live-dir-persist"

    stale_callbacks = ModuleType("stale_callbacks")
    stale_callback_flows = ModuleType("stale_callback_flows")

    async def _stale_callback(_cb):  # type: ignore[no-untyped-def]
        return "stale-callback"

    stale_callbacks._process_115qr_callback = _stale_callback
    stale_callbacks._process_115qrsel_callback = _stale_callback
    stale_callbacks._process_115dir_callback = _stale_callback
    stale_callbacks._process_115offdir_callback = _stale_callback
    stale_callbacks._process_115dup_callback = _stale_callback
    stale_callbacks._process_115copy_callback = _stale_callback
    stale_callback_flows._process_115qr_callback = _stale_callback
    stale_callback_flows._process_115qrsel_callback = _stale_callback
    stale_callback_flows._process_115dir_callback = _stale_callback
    stale_callback_flows._process_115offdir_callback = _stale_callback
    stale_callback_flows._process_115dup_callback = _stale_callback
    stale_callback_flows._process_115copy_callback = _stale_callback

    live_callbacks = ModuleType("tg_bot.features.cloud115.callbacks")
    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _qr(cb):  # type: ignore[no-untyped-def]
        return ("live-qr-callback", cb)

    async def _qrsel(cb):  # type: ignore[no-untyped-def]
        return ("live-qrsel-callback", cb)

    async def _dir(cb):  # type: ignore[no-untyped-def]
        return ("live-dir-callback", cb)

    async def _offdir(cb):  # type: ignore[no-untyped-def]
        return ("live-offdir-callback", cb)

    async def _dup(cb):  # type: ignore[no-untyped-def]
        return ("live-dup-callback", cb)

    async def _copy(cb):  # type: ignore[no-untyped-def]
        return ("live-copy-callback", cb)

    async def _unexpected_callback(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 live cloud115.callbacks facade")

    live_callbacks._process_115qr_callback = _unexpected_callback
    live_callbacks._process_115qrsel_callback = _unexpected_callback
    live_callbacks._process_115dir_callback = _unexpected_callback
    live_callbacks._process_115offdir_callback = _unexpected_callback
    live_callbacks._process_115dup_callback = _unexpected_callback
    live_callbacks._process_115copy_callback = _unexpected_callback
    live_callback_flows._process_115qr_callback = _qr
    live_callback_flows._process_115qrsel_callback = _qrsel
    live_callback_flows._process_115dir_callback = _dir
    live_callback_flows._process_115offdir_callback = _offdir
    live_callback_flows._process_115dup_callback = _dup
    live_callback_flows._process_115copy_callback = _copy

    stale_handlers = ModuleType("stale_handlers")

    async def _stale_handler(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("stale-handler", args, kwargs)

    stale_handlers.handle_cloud115_offline = _stale_handler

    live_handlers = ModuleType("tg_bot.features.cloud115.handlers")

    async def _unexpected_handler(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 live cloud115.handlers facade")

    live_handlers.handle_cloud115_offline = _unexpected_handler
    live_handlers.handle_cmd_dir = _unexpected_handler
    live_handlers.handle_cmd_queue = _unexpected_handler

    stale_views = ModuleType("stale_views")
    stale_dir_browser = ModuleType("stale_dir_browser")
    stale_offdir_picker = ModuleType("stale_offdir_picker")
    stale_queue = ModuleType("stale_queue")

    async def _stale_view(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("stale-view", args, kwargs)

    stale_views.start_offdir_picker = _stale_view
    stale_views._start_dir_browser = _stale_view
    stale_dir_browser._start_dir_browser = _stale_view
    stale_offdir_picker.start_offdir_picker = _stale_view

    live_views = ModuleType("tg_bot.features.cloud115.views")
    live_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    live_offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    live_queue = ModuleType("tg_bot.features.cloud115.queue")

    async def _start_offdir_picker(chat_id, user_id, urls, *, edit_message_id=None):  # type: ignore[no-untyped-def]
        return ("live-start-offdir", chat_id, user_id, list(urls), edit_message_id)

    async def _start_dir_browser(chat_id, user_id, *, edit_message_id=None):  # type: ignore[no-untyped-def]
        return ("live-start-dir", chat_id, user_id, edit_message_id)

    live_views.start_offdir_picker = _stale_view
    live_views._start_dir_browser = _stale_view
    live_dir_browser._start_dir_browser = _start_dir_browser
    live_offdir_picker.start_offdir_picker = _start_offdir_picker

    async def _show_queue_overview(chat_id):  # type: ignore[no-untyped-def]
        return ("live-queue-overview", chat_id)

    live_queue.show_queue_overview = _show_queue_overview

    stale_qr_login = ModuleType("stale_qr_login")

    async def _stale_qr_login(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("stale-qr-login", args, kwargs)

    stale_qr_login.handle_cloud115_qrcode_login = _stale_qr_login

    live_qr_login = ModuleType("tg_bot.features.cloud115.qr_login")

    async def _handle_qrcode_login(chat_id, user_id, *, edit_message_id=None):  # type: ignore[no-untyped-def]
        return ("live-qr-login", chat_id, user_id, edit_message_id)

    live_qr_login.handle_cloud115_qrcode_login = _handle_qrcode_login

    stale_commands = ModuleType("stale_commands")

    async def _stale_cmd(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("stale-cmd", args, kwargs)

    stale_commands._handle_cmd_dir = _stale_cmd
    stale_commands._handle_cmd_queue = _stale_cmd

    live_commands = ModuleType("tg_bot.features.cloud115.commands")
    stale_offline_submit = ModuleType("stale_offline_submit")
    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")

    async def _unexpected_command(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("不应命中 live cloud115.commands facade")

    async def _handle_offline(chat_id, urls, *, wp_path_id_override=None, user_id=0):  # type: ignore[no-untyped-def]
        return ("live-offline", chat_id, list(urls), wp_path_id_override, user_id)

    live_commands._handle_cmd_dir = _unexpected_command
    live_commands._handle_cmd_queue = _unexpected_command
    live_offline_submit.handle_cloud115_offline = _handle_offline

    modules = {
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.features.cloud115.extract": live_extract,
        "tg_bot.features.cloud115.offline_file_confirm": live_offline_file_confirm,
        "tg_bot.features.cloud115.persistence": live_persistence,
        "tg_bot.features.cloud115.offline_submit": live_offline_submit,
        "tg_bot.features.cloud115.callbacks": live_callbacks,
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
        "tg_bot.features.cloud115.handlers": live_handlers,
        "tg_bot.features.cloud115.views": live_views,
        "tg_bot.features.cloud115.dir_browser": live_dir_browser,
        "tg_bot.features.cloud115.offdir_picker": live_offdir_picker,
        "tg_bot.features.cloud115.queue": live_queue,
        "tg_bot.features.cloud115.qr_login": live_qr_login,
        "tg_bot.features.cloud115.commands": live_commands,
    }

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.extract = stale_extract
    cloud115_pkg.offline_file_confirm = stale_offline_file_confirm
    cloud115_pkg.persistence = stale_persistence
    cloud115_pkg.service = stale_service
    cloud115_pkg.offline_submit = stale_offline_submit
    cloud115_pkg.callbacks = stale_callbacks
    cloud115_pkg.callback_flows = stale_callback_flows
    cloud115_pkg.handlers = stale_handlers
    cloud115_pkg.views = stale_views
    cloud115_pkg.dir_browser = stale_dir_browser
    cloud115_pkg.offdir_picker = stale_offdir_picker
    cloud115_pkg.queue = stale_queue
    cloud115_pkg.qr_login = stale_qr_login
    cloud115_pkg.commands = stale_commands

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), cloud115_pkg.__dict__)
    return cloud115_pkg, modules


def test_cloud115_package_uses_direct_live_submodules(monkeypatch) -> None:
    package, modules = _load_cloud115_package_with_stale_package_aliases(monkeypatch)

    live_extract = modules["tg_bot.features.cloud115.extract"]
    live_offline_file_confirm = modules["tg_bot.features.cloud115.offline_file_confirm"]
    live_callback_flows = modules["tg_bot.features.cloud115.callback_flows"]

    assert package._decode_wrapped_link == live_extract._decode_wrapped_link
    assert package._extract_cloud115_offline_urls == live_extract._extract_cloud115_offline_urls
    assert package.extract_cloud115_offline_urls == live_extract.extract_cloud115_offline_urls
    assert package._process_115file_callback == live_offline_file_confirm._process_115file_callback
    assert package._QR_CB_PREFIX == "live-qr:"
    assert package._QRSEL_CB_PREFIX == "live-qrsel:"
    assert package._DIR_CB_PREFIX == "live-dir:"
    assert package._OFFDIR_CB_PREFIX == "live-offdir:"
    assert package._DUP_CB_PREFIX == "live-dup:"
    assert package._COPY_CB_PREFIX == "live-copy:"
    assert package.QR_CB_PREFIX == "live-qr:"
    assert package.COPY_CB_PREFIX == "live-copy:"
    assert package._persist_cloud115_cookie == "live-cookie"
    assert package._persist_cloud115_dir == "live-dir-persist"

    reg = _FakeReg()
    package.register_callbacks(reg)
    assert reg.calls[0] == ("live-qrsel:", package.process_115qrsel_callback, "115_qrsel")
    assert reg.calls[-1] == ("live-file:", live_offline_file_confirm._process_115file_callback, "115_file")

    assert asyncio.run(package._process_115qr_callback({"data": "qr"})) == ("live-qr-callback", {"data": "qr"})
    assert asyncio.run(package.process_115copy_callback({"data": "copy"})) == ("live-copy-callback", {"data": "copy"})
    assert asyncio.run(package.handle_cloud115_offline(1, ["u1"], wp_path_id_override=2, user_id=3)) == (
        "live-offline",
        1,
        ["u1"],
        2,
        3,
    )
    assert asyncio.run(package.start_offdir_picker(4, 5, ["u2"], edit_message_id=6)) == (
        "live-start-offdir",
        4,
        5,
        ["u2"],
        6,
    )
    assert asyncio.run(package.handle_cloud115_qrcode_login(7, 8, edit_message_id=9)) == ("live-qr-login", 7, 8, 9)
    assert asyncio.run(package._handle_cmd_dir(10, 11)) == ("live-start-dir", 10, 11, None)
    assert asyncio.run(package.handle_cmd_dir(12, 13)) == ("live-start-dir", 12, 13, None)
    assert asyncio.run(package._handle_cmd_queue(14)) == ("live-queue-overview", 14)
    assert asyncio.run(package.handle_cmd_queue(15)) == ("live-queue-overview", 15)
    assert asyncio.run(package._start_dir_browser(16, 17, edit_message_id=18)) == ("live-start-dir", 16, 17, 18)

    assert live_callback_flows._process_115dir_callback is not None


def test_cloud115_package_source_uses_direct_submodule_helpers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from . import extract" not in source
    assert "from . import offline_file_confirm" not in source
    assert "from . import service" not in source
    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source
    assert "from . import views" not in source
    assert "from . import qr_login" not in source
    assert "from . import commands" not in source
    assert 'import_module("tg_bot.features.cloud115.extract")' in source
    assert 'import_module("tg_bot.features.cloud115.offline_file_confirm")' in source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in source
    assert 'import_module("tg_bot.features.cloud115.callbacks")' not in source
    assert 'import_module("tg_bot.features.cloud115.callback_flows")' in source
    assert 'import_module("tg_bot.features.cloud115.handlers")' not in source
    assert 'import_module("tg_bot.features.cloud115.views")' not in source
    assert 'import_module("tg_bot.features.cloud115.dir_browser")' in source
    assert 'import_module("tg_bot.features.cloud115.offdir_picker")' in source
    assert 'import_module("tg_bot.features.cloud115.qr_login")' in source
    assert 'import_module("tg_bot.features.cloud115.queue")' in source
    assert 'import_module("tg_bot.features.cloud115.commands")' not in source
