from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/cloud115/callbacks.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_cloud115_callbacks_with_stale_package_aliases(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    calls: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    stale_service = ModuleType("stale_service")
    stale_service._QR_CB_PREFIX = "stale-qr:"
    stale_service._QRSEL_CB_PREFIX = "stale-qrsel:"
    stale_service._DIR_CB_PREFIX = "stale-dir:"
    stale_service._OFFDIR_CB_PREFIX = "stale-offdir:"
    stale_service._DUP_CB_PREFIX = "stale-dup:"
    stale_service._COPY_CB_PREFIX = "stale-copy:"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = ModuleType("CBPrefix")
    prefixes_module.CBPrefix.C115_QR = "live-qr:"
    prefixes_module.CBPrefix.C115_QRSEL = "live-qrsel:"
    prefixes_module.CBPrefix.C115_DIR = "live-dir:"
    prefixes_module.CBPrefix.C115_OFFDIR = "live-offdir:"
    prefixes_module.CBPrefix.C115_DUP = "live-dup:"
    prefixes_module.CBPrefix.C115_COPY = "live-copy:"

    stale_callback_flows = ModuleType("stale_callback_flows")

    async def _stale_qr(_cb):  # type: ignore[no-untyped-def]
        calls.append("stale-qr")

    stale_callback_flows._process_115qr_callback = _stale_qr

    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _record(data: str):  # type: ignore[no-untyped-def]
        calls.append(data)

    async def _qr(cb):  # type: ignore[no-untyped-def]
        await _record(str(cb.get("data") or ""))

    async def _qrsel(cb):  # type: ignore[no-untyped-def]
        await _record(str(cb.get("data") or ""))

    async def _offdir(cb):  # type: ignore[no-untyped-def]
        await _record(str(cb.get("data") or ""))

    async def _dup(cb):  # type: ignore[no-untyped-def]
        await _record(str(cb.get("data") or ""))

    async def _dir(cb):  # type: ignore[no-untyped-def]
        await _record(str(cb.get("data") or ""))

    async def _copy(cb):  # type: ignore[no-untyped-def]
        await _record(str(cb.get("data") or ""))

    live_callback_flows._process_115qr_callback = _qr
    live_callback_flows._process_115qrsel_callback = _qrsel
    live_callback_flows._process_115offdir_callback = _offdir
    live_callback_flows._process_115dup_callback = _dup
    live_callback_flows._process_115dir_callback = _dir
    live_callback_flows._process_115copy_callback = _copy

    callbacks = ModuleType("tg_bot.features.cloud115.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
        "tg_bot.features.cloud115.callbacks": callbacks,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service
    cloud115_pkg.callback_flows = stale_callback_flows

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    return callbacks, calls


def test_cloud115_callbacks_use_direct_live_submodules(monkeypatch) -> None:
    callbacks, calls = _load_cloud115_callbacks_with_stale_package_aliases(monkeypatch)

    assert callbacks._QR_CB_PREFIX == "live-qr:"
    assert callbacks._QRSEL_CB_PREFIX == "live-qrsel:"
    assert callbacks._DIR_CB_PREFIX == "live-dir:"
    assert callbacks._OFFDIR_CB_PREFIX == "live-offdir:"
    assert callbacks._DUP_CB_PREFIX == "live-dup:"
    assert callbacks._COPY_CB_PREFIX == "live-copy:"

    asyncio.run(callbacks._process_115qr_callback({"data": "live-qr:poll:1"}))
    asyncio.run(callbacks._process_115qrsel_callback({"data": "live-qrsel:pick:2:web"}))
    asyncio.run(callbacks._process_115offdir_callback({"data": "live-offdir:pick:3"}))
    asyncio.run(callbacks._process_115dup_callback({"data": "live-dup:skip:4"}))
    asyncio.run(callbacks._process_115dir_callback({"data": "live-dir:open:5"}))
    asyncio.run(callbacks._process_115copy_callback({"data": "live-copy:key"}))

    assert calls == [
        "live-qr:poll:1",
        "live-qrsel:pick:2:web",
        "live-offdir:pick:3",
        "live-dup:skip:4",
        "live-dir:open:5",
        "live-copy:key",
    ]


def test_cloud115_callbacks_source_uses_direct_submodule_helpers() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert "from . import service" not in source
    assert "from . import callback_flows" not in source
    assert 'import_module("tg_bot.callbacks.prefixes")' in source
    assert 'import_module("tg_bot.features.cloud115.callback_flows")' in source
