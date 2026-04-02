from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CALLBACK_FLOWS_PATH = ROOT / "tg_bot/features/cloud115/callback_flows.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_callback_flows_with_fake_modules(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    calls: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    stale_service = ModuleType("stale_service")
    stale_service._DUP_CB_PREFIX = "stale-dup:"
    stale_service._OFFDIR_CB_PREFIX = "stale-offdir:"
    stale_service._DIR_CB_PREFIX = "stale-dir:"
    stale_service._COPY_CB_PREFIX = "stale-copy:"
    stale_service._QR_CB_PREFIX = "stale-qr:"
    stale_service._QRSEL_CB_PREFIX = "stale-qrsel:"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = ModuleType("CBPrefix")
    prefixes_module.CBPrefix.C115_DUP = "live-dup:"
    prefixes_module.CBPrefix.C115_OFFDIR = "live-offdir:"
    prefixes_module.CBPrefix.C115_DIR = "live-dir:"
    prefixes_module.CBPrefix.C115_COPY = "live-copy:"
    prefixes_module.CBPrefix.C115_QR = "live-qr:"
    prefixes_module.CBPrefix.C115_QRSEL = "live-qrsel:"

    dedup = ModuleType("tg_bot.features.cloud115.dedup")
    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    copy_link = ModuleType("tg_bot.features.cloud115.copy_link")
    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")

    async def _dup_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def _offdir_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def _dir_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def _copy_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def _qr_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    async def _qrsel_impl(cb):  # type: ignore[no-untyped-def]
        calls.append(str(cb.get("data") or ""))

    dedup._process_115dup_callback_impl = _dup_impl
    offdir_picker._process_115offdir_callback_impl = _offdir_impl
    dir_browser._process_115dir_callback = _dir_impl
    copy_link._process_115copy_callback = _copy_impl
    qr_login._process_115qr_callback_impl = _qr_impl
    qr_login._process_115qrsel_callback_impl = _qrsel_impl

    callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")
    callback_flows.__file__ = str(CALLBACK_FLOWS_PATH)
    callback_flows.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.dedup": dedup,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.copy_link": copy_link,
        "tg_bot.features.cloud115.qr_login": qr_login,
        "tg_bot.features.cloud115.callback_flows": callback_flows,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(CALLBACK_FLOWS_PATH.read_text(encoding="utf-8"), str(CALLBACK_FLOWS_PATH), "exec"), callback_flows.__dict__)
    return callback_flows, calls


def test_cloud115_callback_flows_use_live_prefixes_module(monkeypatch) -> None:
    callback_flows, calls = _load_callback_flows_with_fake_modules(monkeypatch)

    asyncio.run(callback_flows._process_115dup_callback({"data": "live-dup:skip:1"}))
    asyncio.run(callback_flows._process_115offdir_callback({"data": "live-offdir:pick:2"}))
    asyncio.run(callback_flows._process_115dir_callback({"data": "live-dir:open:3"}))
    asyncio.run(callback_flows._process_115copy_callback({"data": "live-copy:key"}))
    asyncio.run(callback_flows._process_115qr_callback({"data": "live-qr:poll:4"}))
    asyncio.run(callback_flows._process_115qrsel_callback({"data": "live-qrsel:pick:5:web"}))

    assert calls == [
        "live-dup:skip:1",
        "live-offdir:pick:2",
        "live-dir:open:3",
        "live-copy:key",
        "live-qr:poll:4",
        "live-qrsel:pick:5:web",
    ]

    asyncio.run(callback_flows._process_115dir_callback({"data": "stale-dir:open:stale"}))
    asyncio.run(callback_flows._process_115copy_callback({"data": "stale-copy:key"}))

    assert calls == [
        "live-dup:skip:1",
        "live-offdir:pick:2",
        "live-dir:open:3",
        "live-copy:key",
        "live-qr:poll:4",
        "live-qrsel:pick:5:web",
    ]


def test_cloud115_callback_flows_source_uses_live_prefixes_module() -> None:
    source = CALLBACK_FLOWS_PATH.read_text(encoding="utf-8")

    assert "from . import service as core" not in source
    assert 'import_module("tg_bot.callbacks.prefixes")' in source
    assert "_prefix_attr" in source
