from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

from tests.unit.cloud115_package_stub_support import install_cloud115_eager_sibling_fakes

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_package_uses_direct_live_offline_submit_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))

    stale_handlers = ModuleType("tg_bot.features.cloud115.handlers")

    async def _stale_handler(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.handlers facade")

    stale_handlers.handle_cloud115_offline = _stale_handler

    stale_service = ModuleType("tg_bot.features.cloud115.service")

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service facade")

    stale_service.handle_cloud115_offline = _stale_service_call

    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")

    async def _live_handle_cloud115_offline(*args, **kwargs):
        return ("live-offline", args, kwargs)

    live_offline_submit.handle_cloud115_offline = _live_handle_cloud115_offline

    package_module = ModuleType("tg_bot.features.cloud115")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.cloud115"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.handlers = stale_handlers
    package_module.service = ModuleType("stale_service_alias")
    package_module.offline_submit = ModuleType("stale_offline_submit_alias")

    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.handlers", stale_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.service", stale_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", live_offline_submit)

    install_cloud115_eager_sibling_fakes(monkeypatch)
    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    assert asyncio.run(package_module.handle_cloud115_offline(1, ["u1"], wp_path_id_override=2, user_id=3)) == (
        "live-offline",
        (1, ["u1"]),
        {"wp_path_id_override": 2, "user_id": 3},
    )


def test_cloud115_package_offline_source_uses_direct_offline_submit_helper() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.features.cloud115.offline_submit import handle_cloud115_offline as _handle_cloud115_offline" in source
    assert "return await _handle_cloud115_offline(" in source
