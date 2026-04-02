from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/cloud115/callbacks.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_cloud115_callbacks_with_live_prefixes(monkeypatch) -> tuple[ModuleType, list[str]]:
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
    prefixes_module.CBPrefix = SimpleNamespace(
        C115_QR="live-qr:",
        C115_QRSEL="live-qrsel:",
        C115_DIR="live-dir:",
        C115_OFFDIR="live-offdir:",
        C115_DUP="live-dup:",
        C115_COPY="live-copy:",
    )

    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _record(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    live_callback_flows._process_115qr_callback = _record
    live_callback_flows._process_115qrsel_callback = _record
    live_callback_flows._process_115offdir_callback = _record
    live_callback_flows._process_115dup_callback = _record
    live_callback_flows._process_115dir_callback = _record
    live_callback_flows._process_115copy_callback = _record

    callbacks = ModuleType("tg_bot.features.cloud115.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.service": ModuleType("tg_bot.features.cloud115.service"),
        "tg_bot.features.cloud115.callback_flows": live_callback_flows,
        "tg_bot.features.cloud115.callbacks": callbacks,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    return callbacks, calls


def test_cloud115_callbacks_use_direct_live_prefixes_and_callback_flows(monkeypatch) -> None:
    callbacks, calls = _load_cloud115_callbacks_with_live_prefixes(monkeypatch)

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


def test_cloud115_callbacks_source_uses_direct_prefixes_module() -> None:
    source = CALLBACKS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.callbacks.prefixes")' in source
    assert "_PREFIX_EXPORTS" in source
    assert "_prefix_attr(name)" in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
