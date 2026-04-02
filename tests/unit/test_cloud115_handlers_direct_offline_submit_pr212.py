from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/cloud115/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_cloud115_handlers_use_direct_live_offline_submit_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    common_pkg = _make_package("tg_bot.common")

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = object

    stale_service = ModuleType("stale_service")

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service facade")

    stale_service.handle_cloud115_offline = _stale_service_call

    live_offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")

    async def _offline_v2(*args, **kwargs):
        return [("offline-v2", args, kwargs)]

    live_offline_submit.handle_cloud115_offline = _offline_v2

    handlers = ModuleType("tg_bot.features.cloud115.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.cloud115"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common.outmsg", outmsg_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.service", stale_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.offline_submit", live_offline_submit)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.handlers", handlers)
    cloud115_pkg.service = ModuleType("stale_service_alias")
    cloud115_pkg.offline_submit = ModuleType("stale_offline_submit_alias")

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert asyncio.run(handlers.handle_cloud115_offline(4, ["u1"], wp_path_id_override=5, user_id=6)) == [
        ("offline-v2", (4, ["u1"]), {"wp_path_id_override": 5, "user_id": 6})
    ]


def test_cloud115_handlers_source_does_not_keep_service_helper_for_offline_submit() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.offline_submit")' in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
    assert "return await _offline_submit_module().handle_cloud115_offline(" in source
