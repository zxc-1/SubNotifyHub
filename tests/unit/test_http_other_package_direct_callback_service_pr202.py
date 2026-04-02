from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/http_other/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_http_other_package_callback_uses_direct_live_callbacks_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    live_callbacks = ModuleType("tg_bot.features.http_other.callbacks")

    async def _live_process_http_other_callback(*args, **kwargs):
        return ("live-callback", args, kwargs)

    live_callbacks.process_http_other_callback = _live_process_http_other_callback

    live_service = ModuleType("tg_bot.features.http_other.service")

    async def _unexpected_live_process_http_other_callback(*_args, **_kwargs):
        raise AssertionError("不应命中 live http_other.service")

    live_service.process_http_other_callback = _unexpected_live_process_http_other_callback

    package_module = ModuleType("tg_bot.features.http_other")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.http_other"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.callbacks = ModuleType("stale_callbacks_alias")
    package_module.service = ModuleType("stale_service_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.callbacks", live_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.http_other.service", live_service)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module.process_http_other_callback({"id": 1})) == (
        "live-callback",
        ({"id": 1},),
        {},
    )


def test_http_other_package_source_does_not_keep_callbacks_helper_for_callback() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.http_other.callbacks")' in source
    assert 'import_module("tg_bot.features.http_other.service")' not in source
    assert "return await _callbacks_module().process_http_other_callback(cb)" in source
