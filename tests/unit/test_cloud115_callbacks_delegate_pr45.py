from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/cloud115/callbacks.py"


def _load_cloud115_callbacks_with_fake_modules(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    prefixes = ModuleType("tg_bot.callbacks.prefixes")
    prefixes.CBPrefix = ModuleType("CBPrefix")
    prefixes.CBPrefix.C115_QR = object()
    prefixes.CBPrefix.C115_QRSEL = object()
    prefixes.CBPrefix.C115_DIR = object()
    prefixes.CBPrefix.C115_OFFDIR = object()
    prefixes.CBPrefix.C115_DUP = object()
    prefixes.CBPrefix.C115_COPY = object()

    callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")
    callback_flows._process_115qr_callback = object()
    callback_flows._process_115qrsel_callback = object()
    callback_flows._process_115offdir_callback = object()
    callback_flows._process_115dup_callback = object()
    callback_flows._process_115dir_callback = object()
    callback_flows._process_115copy_callback = object()

    callbacks = ModuleType("tg_bot.features.cloud115.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.cloud115"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks", callbacks_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.callback_flows", callback_flows)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.callbacks", callbacks)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    return callbacks, prefixes, callback_flows


def test_cloud115_callbacks_follow_live_prefix_exports(monkeypatch) -> None:
    callbacks, prefixes, _callback_flows = _load_cloud115_callbacks_with_fake_modules(monkeypatch)

    new_qr = object()
    new_qrsel = object()
    new_dir = object()
    new_offdir = object()
    new_dup = object()
    new_copy = object()

    prefixes.CBPrefix.C115_QR = new_qr
    prefixes.CBPrefix.C115_QRSEL = new_qrsel
    prefixes.CBPrefix.C115_DIR = new_dir
    prefixes.CBPrefix.C115_OFFDIR = new_offdir
    prefixes.CBPrefix.C115_DUP = new_dup
    prefixes.CBPrefix.C115_COPY = new_copy

    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from .service import (" not in callbacks_source

    assert callbacks._QR_CB_PREFIX is new_qr
    assert callbacks._QRSEL_CB_PREFIX is new_qrsel
    assert callbacks._DIR_CB_PREFIX is new_dir
    assert callbacks._OFFDIR_CB_PREFIX is new_offdir
    assert callbacks._DUP_CB_PREFIX is new_dup
    assert callbacks._COPY_CB_PREFIX is new_copy
