from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
RESOLVE_PATH = ROOT / "tg_bot/features/share/resolve.py"
RESOLVE_NO_TMDB_PATH = ROOT / "tg_bot/features/share/resolve_no_tmdb.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _install_base_share_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", _make_package("tg_bot"))
    monkeypatch.setitem(sys_modules, "tg_bot.features", _make_package("tg_bot.features"))
    monkeypatch.setitem(sys_modules, "tg_bot.features.share", _make_package("tg_bot.features.share"))


def test_share_resolve_uses_direct_share_submodules(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_base_share_packages(monkeypatch)
    sys_modules = __import__("sys").modules
    share_pkg = sys_modules["tg_bot.features.share"]
    seen: list[str] = []

    stale_share_usecase = ModuleType("stale_share_usecase")
    stale_resolve_no_tmdb = ModuleType("stale_resolve_no_tmdb")
    stale_resolve_tmdb = ModuleType("stale_resolve_tmdb")

    async def _stale_handle_share_link(*_args, **_kwargs):
        seen.append("stale-share-usecase")
        return "stale"

    async def _stale_handle_share_without_tmdb(*_args, **_kwargs):
        seen.append("stale-resolve-no-tmdb")
        return "stale"

    async def _stale_resolve_tmdb_for_share(*_args, **_kwargs):
        seen.append("stale-resolve-tmdb")
        return {"source": "stale"}

    stale_share_usecase.handle_share_link = _stale_handle_share_link
    stale_resolve_no_tmdb.handle_share_without_tmdb = _stale_handle_share_without_tmdb
    stale_resolve_tmdb._resolve_tmdb_for_share = _stale_resolve_tmdb_for_share
    share_pkg.share_usecase = stale_share_usecase
    share_pkg.resolve_no_tmdb = stale_resolve_no_tmdb
    share_pkg.resolve_tmdb = stale_resolve_tmdb

    live_share_usecase = ModuleType("tg_bot.features.share.share_usecase")
    live_resolve_no_tmdb = ModuleType("tg_bot.features.share.resolve_no_tmdb")
    live_resolve_tmdb = ModuleType("tg_bot.features.share.resolve_tmdb")

    async def _live_handle_share_link(*args, **kwargs):
        seen.append("live-share-usecase")
        return {"args": args, "kwargs": kwargs}

    async def _live_handle_share_without_tmdb(*args, **kwargs):
        seen.append("live-resolve-no-tmdb")
        return {"args": args, "kwargs": kwargs}

    async def _live_resolve_tmdb_for_share(*args, **kwargs):
        seen.append("live-resolve-tmdb")
        return {"args": args, "kwargs": kwargs}

    live_share_usecase.handle_share_link = _live_handle_share_link
    live_resolve_no_tmdb.handle_share_without_tmdb = _live_handle_share_without_tmdb
    live_resolve_tmdb._resolve_tmdb_for_share = _live_resolve_tmdb_for_share

    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_usecase", live_share_usecase)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve_no_tmdb", live_resolve_no_tmdb)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve_tmdb", live_resolve_tmdb)

    resolve_module = ModuleType("tg_bot.features.share.resolve")
    resolve_module.__file__ = str(RESOLVE_PATH)
    resolve_module.__package__ = "tg_bot.features.share"
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve", resolve_module)

    exec(compile(RESOLVE_PATH.read_text(encoding="utf-8"), str(RESOLVE_PATH), "exec"), resolve_module.__dict__)

    handle_link_result = asyncio.run(resolve_module.handle_share_link(1, 2, "https://demo"))
    handle_no_tmdb_result = asyncio.run(resolve_module.handle_share_without_tmdb(3, 4, "https://demo"))
    resolve_tmdb_result = asyncio.run(
        resolve_module._resolve_tmdb_for_share(
            chat_id=5,
            user_id=6,
            share_url="https://demo",
        )
    )

    assert seen == [
        "live-share-usecase",
        "live-resolve-no-tmdb",
        "live-resolve-tmdb",
    ]
    assert handle_link_result["args"] == (1, 2, "https://demo")
    assert handle_no_tmdb_result["args"] == (3, 4, "https://demo")
    assert resolve_tmdb_result["kwargs"]["chat_id"] == 5


def test_share_resolve_no_tmdb_uses_direct_resolve_tmdb_submodule(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_base_share_packages(monkeypatch)
    sys_modules = __import__("sys").modules
    share_pkg = sys_modules["tg_bot.features.share"]
    seen: list[str] = []

    monkeypatch.setitem(sys_modules, "core", _make_package("core"))
    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda _name: ModuleType("biz")
    monkeypatch.setitem(sys_modules, "core.logging", core_logging)

    core_singleflight = ModuleType("core.singleflight")
    core_singleflight.SINGLEFLIGHT = object()
    monkeypatch.setitem(sys_modules, "core.singleflight", core_singleflight)

    core_suppress = ModuleType("core.suppress")
    core_suppress.safe_hash8 = lambda value: str(value)
    monkeypatch.setitem(sys_modules, "core.suppress", core_suppress)

    monkeypatch.setitem(sys_modules, "integrations", _make_package("integrations"))
    integrations_share115 = ModuleType("integrations.share115")
    integrations_share115.build_share_url = lambda *args, **kwargs: "https://live"
    integrations_share115.pick_share_host_from_url = lambda _url: "115.com"
    monkeypatch.setitem(sys_modules, "integrations.share115", integrations_share115)

    stale_resolve_tmdb = ModuleType("stale_resolve_tmdb")

    async def _stale_resolve_tmdb_for_share(*_args, **_kwargs):
        seen.append("stale")
        return {"source": "stale"}

    stale_resolve_tmdb._resolve_tmdb_for_share = _stale_resolve_tmdb_for_share
    share_pkg.resolve_tmdb = stale_resolve_tmdb

    live_resolve_tmdb = ModuleType("tg_bot.features.share.resolve_tmdb")

    async def _live_resolve_tmdb_for_share(*args, **kwargs):
        seen.append("live")
        return {"args": args, "kwargs": kwargs}

    live_resolve_tmdb._resolve_tmdb_for_share = _live_resolve_tmdb_for_share
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve_tmdb", live_resolve_tmdb)

    resolve_no_tmdb_module = ModuleType("tg_bot.features.share.resolve_no_tmdb")
    resolve_no_tmdb_module.__file__ = str(RESOLVE_NO_TMDB_PATH)
    resolve_no_tmdb_module.__package__ = "tg_bot.features.share"
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.resolve_no_tmdb", resolve_no_tmdb_module)

    exec(
        compile(RESOLVE_NO_TMDB_PATH.read_text(encoding="utf-8"), str(RESOLVE_NO_TMDB_PATH), "exec"),
        resolve_no_tmdb_module.__dict__,
    )

    result = asyncio.run(
        resolve_no_tmdb_module._run_share_resolution(
            chat_id=11,
            user_id=12,
            share_url="https://demo",
            hint_text="hint",
            hint_text_raw="hint raw",
            season_hint=2,
        )
    )

    assert seen == ["live"]
    assert result["kwargs"]["chat_id"] == 11
    assert result["kwargs"]["share_url"] == "https://demo"
