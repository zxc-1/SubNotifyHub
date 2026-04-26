from __future__ import annotations

import asyncio
from functools import partial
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


CLOUD115_CALLBACK_EXPORTS = [
    "_process_115qr_callback",
    "_process_115qrsel_callback",
    "_process_115dir_callback",
    "_process_115offdir_callback",
    "_process_115dup_callback",
    "_process_115copy_callback",
]
LIVE_CALLBACK_RESULTS = {
    "_process_115qr_callback": "live-qr-callback",
    "_process_115qrsel_callback": "live-qrsel-callback",
    "_process_115dir_callback": "live-dir-callback",
    "_process_115offdir_callback": "live-offdir-callback",
    "_process_115dup_callback": "live-dup-callback",
    "_process_115copy_callback": "live-copy-callback",
}


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _assign_same_callable(module: ModuleType, names: list[str], value: object) -> ModuleType:
    for attr_name in names:
        setattr(module, attr_name, value)
    return module


def _make_cloud115_package_module() -> ModuleType:
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    cloud115_pkg.__file__ = str(PACKAGE_PATH)
    cloud115_pkg.__package__ = "tg_bot.features.cloud115"
    return cloud115_pkg


async def _stale_callback(_cb):  # type: ignore[no-untyped-def]
    return "stale-callback"


async def _callback_result(label: str, cb):  # type: ignore[no-untyped-def]
    return (label, cb)


async def _unexpected_callback(*_args, **_kwargs):  # type: ignore[no-untyped-def]
    raise AssertionError("不应命中 live cloud115.callbacks facade")


async def _tuple_result(label: str, *args, **kwargs):  # type: ignore[no-untyped-def]
    return (label, args, kwargs)


async def _unexpected_handler(*_args, **_kwargs):  # type: ignore[no-untyped-def]
    raise AssertionError("不应命中 live cloud115.handlers facade")


async def _unexpected_command(*_args, **_kwargs):  # type: ignore[no-untyped-def]
    raise AssertionError("不应命中 live cloud115.commands facade")


async def _handle_offline(chat_id, urls, *, wp_path_id_override=None, user_id=0):  # type: ignore[no-untyped-def]
    return ("live-offline", chat_id, list(urls), wp_path_id_override, user_id)


async def _start_offdir_picker(chat_id, user_id, urls, *, edit_message_id=None):  # type: ignore[no-untyped-def]
    return ("live-start-offdir", chat_id, user_id, list(urls), edit_message_id)


async def _start_dir_browser(chat_id, user_id, *, edit_message_id=None):  # type: ignore[no-untyped-def]
    return ("live-start-dir", chat_id, user_id, edit_message_id)


async def _show_queue_overview(chat_id):  # type: ignore[no-untyped-def]
    return ("live-queue-overview", chat_id)


async def _handle_qrcode_login(chat_id, user_id, *, edit_message_id=None):  # type: ignore[no-untyped-def]
    return ("live-qr-login", chat_id, user_id, edit_message_id)


def _build_package_modules() -> dict[str, ModuleType]:
    return {
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_cloud115_package_module(),
    }


def _build_live_base_modules() -> dict[str, ModuleType]:
    callbacks_prefixes = _make_module("tg_bot.callbacks.prefixes")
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
    return {
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.features.cloud115.extract": _make_module(
            "tg_bot.features.cloud115.extract",
            _decode_wrapped_link="live-decode",
            _extract_cloud115_offline_urls="live-private-extract",
            extract_cloud115_offline_urls="live-public-extract",
        ),
        "tg_bot.features.cloud115.offline_file_confirm": _make_module(
            "tg_bot.features.cloud115.offline_file_confirm",
            _process_115file_callback="live-file-callback",
        ),
        "tg_bot.features.cloud115.persistence": _make_module(
            "tg_bot.features.cloud115.persistence",
            _persist_cloud115_cookie="live-cookie",
            _persist_cloud115_dir="live-dir-persist",
        ),
    }


def _build_live_callback_modules() -> dict[str, ModuleType]:
    live_callbacks = _assign_same_callable(
        ModuleType("tg_bot.features.cloud115.callbacks"),
        CLOUD115_CALLBACK_EXPORTS,
        _unexpected_callback,
    )
    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")
    for attr_name, label in LIVE_CALLBACK_RESULTS.items():
        setattr(live_callback_flows, attr_name, partial(_callback_result, label))
    return {
        "tg_bot.features.cloud115.callbacks": live_callbacks,
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
    }


def _build_live_handler_modules() -> dict[str, ModuleType]:
    live_handlers = _assign_same_callable(
        ModuleType("tg_bot.features.cloud115.handlers"),
        ["handle_cloud115_offline", "handle_cmd_dir", "handle_cmd_queue"],
        _unexpected_handler,
    )
    return {
        "tg_bot.features.cloud115.handlers": live_handlers,
    }


def _build_live_view_modules() -> dict[str, ModuleType]:
    stale_view = partial(_tuple_result, "stale-view")
    return {
        "tg_bot.features.cloud115.views": _make_module(
            "tg_bot.features.cloud115.views",
            start_offdir_picker=stale_view,
            _start_dir_browser=stale_view,
        ),
        "tg_bot.features.cloud115.dir_browser": _make_module(
            "tg_bot.features.cloud115.dir_browser",
            _start_dir_browser=_start_dir_browser,
        ),
        "tg_bot.features.cloud115.offdir_picker": _make_module(
            "tg_bot.features.cloud115.offdir_picker",
            start_offdir_picker=_start_offdir_picker,
        ),
        "tg_bot.features.cloud115.queue": _make_module(
            "tg_bot.features.cloud115.queue",
            show_queue_overview=_show_queue_overview,
        ),
    }


def _build_live_command_modules() -> dict[str, ModuleType]:
    live_commands = _assign_same_callable(
        ModuleType("tg_bot.features.cloud115.commands"),
        ["_handle_cmd_dir", "_handle_cmd_queue"],
        _unexpected_command,
    )
    return {
        "tg_bot.features.cloud115.commands": live_commands,
        "tg_bot.features.cloud115.offline_submit": _make_module(
            "tg_bot.features.cloud115.offline_submit",
            handle_cloud115_offline=_handle_offline,
        ),
        "tg_bot.features.cloud115.qr_login": _make_module(
            "tg_bot.features.cloud115.qr_login",
            handle_cloud115_qrcode_login=_handle_qrcode_login,
        ),
    }


def _build_live_modules() -> dict[str, ModuleType]:
    modules: dict[str, ModuleType] = {}
    modules.update(_build_live_base_modules())
    modules.update(_build_live_callback_modules())
    modules.update(_build_live_handler_modules())
    modules.update(_build_live_view_modules())
    modules.update(_build_live_command_modules())
    return modules


def _build_stale_package_aliases() -> dict[str, ModuleType]:
    stale_view = partial(_tuple_result, "stale-view")
    stale_handler = partial(_tuple_result, "stale-handler")
    stale_qr_login = partial(_tuple_result, "stale-qr-login")
    stale_command = partial(_tuple_result, "stale-cmd")
    stale_callbacks = _assign_same_callable(ModuleType("stale_callbacks"), CLOUD115_CALLBACK_EXPORTS, _stale_callback)
    stale_callback_flows = _assign_same_callable(
        ModuleType("stale_callback_flows"),
        CLOUD115_CALLBACK_EXPORTS,
        _stale_callback,
    )
    return {
        "extract": _make_module(
            "stale_extract",
            _decode_wrapped_link="stale-decode",
            _extract_cloud115_offline_urls="stale-private-extract",
            extract_cloud115_offline_urls="stale-public-extract",
        ),
        "offline_file_confirm": _make_module(
            "stale_offline_file_confirm",
            _process_115file_callback="stale-file-callback",
        ),
        "service": _make_module(
            "stale_service",
            _QR_CB_PREFIX="stale-qr:",
            _QRSEL_CB_PREFIX="stale-qrsel:",
            _DIR_CB_PREFIX="stale-dir:",
            _OFFDIR_CB_PREFIX="stale-offdir:",
            _DUP_CB_PREFIX="stale-dup:",
            _COPY_CB_PREFIX="stale-copy:",
        ),
        "persistence": _make_module(
            "stale_persistence",
            _persist_cloud115_cookie="stale-cookie",
            _persist_cloud115_dir="stale-dir-persist",
        ),
        "offline_submit": _make_module("stale_offline_submit"),
        "callbacks": stale_callbacks,
        "callback_flows": stale_callback_flows,
        "handlers": _make_module(
            "stale_handlers",
            handle_cloud115_offline=stale_handler,
        ),
        "views": _make_module(
            "stale_views",
            start_offdir_picker=stale_view,
            _start_dir_browser=stale_view,
        ),
        "dir_browser": _make_module(
            "stale_dir_browser",
            _start_dir_browser=stale_view,
        ),
        "offdir_picker": _make_module(
            "stale_offdir_picker",
            start_offdir_picker=stale_view,
        ),
        "queue": _make_module("stale_queue"),
        "qr_login": _make_module(
            "stale_qr_login",
            handle_cloud115_qrcode_login=stale_qr_login,
        ),
        "commands": _make_module(
            "stale_commands",
            _handle_cmd_dir=stale_command,
            _handle_cmd_queue=stale_command,
        ),
    }


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _attach_stale_package_aliases(cloud115_pkg: ModuleType, stale_modules: dict[str, ModuleType]) -> None:
    for attr_name, module in stale_modules.items():
        setattr(cloud115_pkg, attr_name, module)


def _load_cloud115_package_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    package_modules = _build_package_modules()
    cloud115_pkg = package_modules["tg_bot.features.cloud115"]
    live_modules = _build_live_modules()
    _install_modules(monkeypatch, {**package_modules, **live_modules})
    _attach_stale_package_aliases(cloud115_pkg, _build_stale_package_aliases())
    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), cloud115_pkg.__dict__)
    return cloud115_pkg, live_modules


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
    assert "from tg_bot.features.cloud115.extract import (" in source
    assert "from tg_bot.features.cloud115.offline_file_confirm import _process_115file_callback" in source
    assert "from tg_bot.features.cloud115.persistence import _persist_cloud115_cookie, _persist_cloud115_dir" in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline as _handle_cloud115_offline" in source
    assert 'import_module("tg_bot.features.cloud115.callbacks")' not in source
    assert "from tg_bot.features.cloud115.callback_flows import" in source
    assert 'import_module("tg_bot.features.cloud115.handlers")' not in source
    assert 'import_module("tg_bot.features.cloud115.views")' not in source
    assert "from tg_bot.features.cloud115.dir_browser import _start_dir_browser as _start_dir_browser_impl" in source
    assert "from tg_bot.features.cloud115.offdir_picker import start_offdir_picker as _start_offdir_picker" in source
    assert "from tg_bot.features.cloud115.qr_login import handle_cloud115_qrcode_login as _handle_cloud115_qrcode_login" in source
    assert "from tg_bot.features.cloud115.queue import show_queue_overview" in source
    assert 'import_module("tg_bot.features.cloud115.commands")' not in source
