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


def test_cloud115_package_callback_wrappers_use_direct_live_callback_flows_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks", _make_package("tg_bot.callbacks"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    prefixes = ModuleType("tg_bot.callbacks.prefixes")
    prefixes.CBPrefix = type(
        "_CBPrefix",
        (),
        {
            "C115_QR": "115qr:",
            "C115_QRSEL": "115qrs:",
            "C115_DIR": "115dir:",
            "C115_OFFDIR": "115offdir:",
            "C115_DUP": "115dup:",
            "C115_COPY": "115copy:",
        },
    )

    stale_callbacks = ModuleType("tg_bot.features.cloud115.callbacks")

    async def _stale_callback(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.callbacks facade")

    stale_callbacks._process_115qr_callback = _stale_callback
    stale_callbacks._process_115qrsel_callback = _stale_callback
    stale_callbacks._process_115dir_callback = _stale_callback
    stale_callbacks._process_115offdir_callback = _stale_callback
    stale_callbacks._process_115dup_callback = _stale_callback
    stale_callbacks._process_115copy_callback = _stale_callback

    live_callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")

    async def _live_qr(cb):
        return ("live-qr-callback-flow", cb)

    async def _live_copy(cb):
        return ("live-copy-callback-flow", cb)

    live_callback_flows._process_115qr_callback = _live_qr
    live_callback_flows._process_115qrsel_callback = _live_qr
    live_callback_flows._process_115dir_callback = _live_qr
    live_callback_flows._process_115offdir_callback = _live_qr
    live_callback_flows._process_115dup_callback = _live_qr
    live_callback_flows._process_115copy_callback = _live_copy

    package_module = ModuleType("tg_bot.features.cloud115")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.cloud115"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.callbacks = stale_callbacks
    package_module.callback_flows = ModuleType("stale_callback_flows_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes)
    for module_name in [
        "extract",
        "offline_file_confirm",
        "persistence",
    ]:
        module = ModuleType(f"tg_bot.features.cloud115.{module_name}")
        if module_name == "extract":
            module._decode_wrapped_link = object()
            module._extract_cloud115_offline_urls = object()
            module.extract_cloud115_offline_urls = object()
        if module_name == "offline_file_confirm":
            module._process_115file_callback = object()
        if module_name == "persistence":
            module._persist_cloud115_cookie = object()
            module._persist_cloud115_dir = object()
        monkeypatch.setitem(sys_modules, f"tg_bot.features.cloud115.{module_name}", module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.callbacks", stale_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.callback_flows", live_callback_flows)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module._process_115qr_callback({"data": "qr"})) == (
        "live-qr-callback-flow",
        {"data": "qr"},
    )
    assert asyncio.run(package_module.process_115copy_callback({"data": "copy"})) == (
        "live-copy-callback-flow",
        {"data": "copy"},
    )


def test_cloud115_package_source_does_not_keep_callbacks_helper_for_callback_wrappers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.callbacks")' not in source
    assert "from tg_bot.features.cloud115.callback_flows import _process_115qr_callback as _handler" in source
