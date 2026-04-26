from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


class _Registry:
    def __init__(self) -> None:
        self.calls: list[tuple[object, object, str]] = []

    def add_prefix(self, prefix, handler, *, name: str) -> None:
        self.calls.append((prefix, handler, name))


def _load_cloud115_package_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__file__ = str(PACKAGE_PATH)
    cloud115_pkg.__package__ = "tg_bot.features.cloud115"
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(
        C115_QR="115qr:",
        C115_QRSEL="115qrs:",
        C115_DIR="115dir:",
        C115_OFFDIR="115offdir:",
        C115_DUP="115dup:",
        C115_COPY="115copy:",
        C115_FILE="115file:",
    )

    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._decode_wrapped_link = object()
    extract._extract_cloud115_offline_urls = object()
    extract.extract_cloud115_offline_urls = object()
    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm._process_115file_callback = object()
    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._persist_cloud115_cookie = object()
    persistence._persist_cloud115_dir = object()
    callbacks = ModuleType("tg_bot.features.cloud115.callbacks")
    handlers = ModuleType("tg_bot.features.cloud115.handlers")
    views = ModuleType("tg_bot.features.cloud115.views")
    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    commands = ModuleType("tg_bot.features.cloud115.commands")
    callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")
    offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    queue = ModuleType("tg_bot.features.cloud115.queue")

    modules = {
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.callbacks": callbacks,
        "tg_bot.features.cloud115.callback_flows": callback_flows,
        "tg_bot.features.cloud115.handlers": handlers,
        "tg_bot.features.cloud115.views": views,
        "tg_bot.features.cloud115.offline_submit": offline_submit,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "tg_bot.features.cloud115.qr_login": qr_login,
        "tg_bot.features.cloud115.commands": commands,
        "tg_bot.features.cloud115.queue": queue,
    }

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), cloud115_pkg.__dict__)
    return cloud115_pkg, modules


def test_cloud115_package_register_callbacks_uses_live_prefix_module(monkeypatch) -> None:
    package, modules = _load_cloud115_package_with_fake_modules(monkeypatch)

    new_prefixes = SimpleNamespace(
        C115_QR=object(),
        C115_QRSEL=object(),
        C115_DIR=object(),
        C115_OFFDIR=object(),
        C115_DUP=object(),
        C115_COPY=object(),
        C115_FILE=object(),
    )
    modules["tg_bot.callbacks.prefixes"].CBPrefix = new_prefixes

    reg = _Registry()
    package.register_callbacks(reg)

    assert reg.calls[0][0] is new_prefixes.C115_QRSEL
    assert reg.calls[1][0] is new_prefixes.C115_QR
    assert reg.calls[2][0] is new_prefixes.C115_DIR
    assert reg.calls[3][0] is new_prefixes.C115_OFFDIR
    assert reg.calls[4][0] is new_prefixes.C115_DUP
    assert reg.calls[5][0] is new_prefixes.C115_COPY
    assert reg.calls[-1][0] is new_prefixes.C115_FILE
