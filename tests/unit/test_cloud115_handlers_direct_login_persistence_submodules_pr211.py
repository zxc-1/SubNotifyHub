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


def test_cloud115_handlers_use_direct_live_login_and_persistence_submodules(monkeypatch) -> None:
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

    stale_service.start_qrcode_login = _stale_service_call
    stale_service.persist_cloud115_cookie_async = _stale_service_call
    stale_service.persist_cloud115_dir_async = _stale_service_call

    live_service = ModuleType("tg_bot.features.cloud115.service")

    async def _offline_v2(*args, **kwargs):
        return [("offline-v2", args, kwargs)]

    live_service.handle_cloud115_offline = _offline_v2

    live_login = ModuleType("tg_bot.features.cloud115.login")
    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    async def _login_v2(*args, **kwargs):
        return ("login-v2", args, kwargs)

    async def _cookie_v2(*args, **kwargs):
        return ("cookie-v2", args, kwargs)

    async def _dir_v2(*args, **kwargs):
        return ("persist-dir-v2", args, kwargs)

    live_login.start_qrcode_login = _login_v2
    live_persistence.persist_cloud115_cookie_async = _cookie_v2
    live_persistence.persist_cloud115_dir_async = _dir_v2

    handlers = ModuleType("tg_bot.features.cloud115.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.cloud115"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common.outmsg", outmsg_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.service", live_service)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.login", live_login)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.persistence", live_persistence)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.handlers", handlers)
    cloud115_pkg.service = stale_service
    cloud115_pkg.login = ModuleType("stale_login_alias")
    cloud115_pkg.persistence = ModuleType("stale_persistence_alias")

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert asyncio.run(handlers.start_qrcode_login()) == ("login-v2", (), {})
    assert asyncio.run(handlers.persist_cloud115_cookie_async("cookie")) == ("cookie-v2", ("cookie",), {})
    assert asyncio.run(handlers.persist_cloud115_dir_async("cid", "目录")) == (
        "persist-dir-v2",
        ("cid", "目录"),
        {},
    )


def test_cloud115_handlers_source_does_not_keep_service_helper_for_login_and_persistence() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.login")' in source
    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert "return await _login_module().start_qrcode_login()" in source
    assert "return await _persistence_module().persist_cloud115_cookie_async(cookie)" in source
    assert "return await _persistence_module().persist_cloud115_dir_async(dir_cid, dir_name)" in source
