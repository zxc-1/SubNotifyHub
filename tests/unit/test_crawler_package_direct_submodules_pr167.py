from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/crawler/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_crawler_package_with_stale_handlers_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    app_pkg = _make_package("tg_bot.app")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")

    feature_registry = ModuleType("tg_bot.app.feature_registry")
    feature_registry.CallbackRegistry = object
    feature_registry.CommandRegistry = object

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(CRAWLER="crawler:")

    stale_handlers = ModuleType("stale_handlers")

    async def _stale_cdeliver(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-cdeliver")
        return "stale-cdeliver"

    async def _stale_crawler(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-crawler")
        return "stale-crawler"

    async def _stale_crun(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-crun")
        return "stale-crun"

    async def _stale_csearch(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-csearch")
        return "stale-csearch"

    async def _stale_callback(*_args):  # type: ignore[no-untyped-def]
        seen.append("stale-callback")
        return "stale-callback"

    stale_handlers.handle_cmd_cdeliver = _stale_cdeliver
    stale_handlers.handle_cmd_crawler = _stale_crawler
    stale_handlers.handle_cmd_crun = _stale_crun
    stale_handlers.handle_cmd_csearch = _stale_csearch
    stale_handlers.process_crawler_callback = _stale_callback

    live_handlers = ModuleType("tg_bot.features.crawler.handlers")

    async def _live_cdeliver(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        seen.append(f"cdeliver:{chat_id}:{user_id}:{chat_type}:{text}")
        return "live-cdeliver"

    async def _live_crawler(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        seen.append(f"crawler:{chat_id}:{user_id}:{chat_type}:{text}")
        return "live-crawler"

    async def _live_crun(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        seen.append(f"crun:{chat_id}:{user_id}:{chat_type}:{text}")
        return "live-crun"

    async def _live_csearch(chat_id, user_id, chat_type, text):  # type: ignore[no-untyped-def]
        seen.append(f"csearch:{chat_id}:{user_id}:{chat_type}:{text}")
        return "live-csearch"

    async def _live_callback(cb):  # type: ignore[no-untyped-def]
        seen.append(f"callback:{cb['data']}")
        return ("live-callback", cb)

    live_handlers.handle_cmd_cdeliver = _live_cdeliver
    live_handlers.handle_cmd_crawler = _live_crawler
    live_handlers.handle_cmd_crun = _live_crun
    live_handlers.handle_cmd_csearch = _live_csearch
    live_handlers.process_crawler_callback = _live_callback

    package_module = ModuleType("tg_bot.features.crawler")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.crawler"
    package_module.__path__ = []  # type: ignore[attr-defined]

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.app.feature_registry": feature_registry,
        "tg_bot.features": features_pkg,
        "tg_bot.features.crawler": package_module,
        "tg_bot.features.crawler.handlers": live_handlers,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package_module.handlers = stale_handlers

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)
    return package_module, seen


def test_crawler_package_command_and_callback_wrappers_use_direct_live_handlers_submodule(monkeypatch) -> None:
    package_module, seen = _load_crawler_package_with_stale_handlers_alias(monkeypatch)

    assert asyncio.run(package_module.handle_cmd_cdeliver(1, 2, "private", "a")) == "live-cdeliver"
    assert asyncio.run(package_module.handle_cmd_crawler(3, 4, "group", "b")) == "live-crawler"
    assert asyncio.run(package_module.handle_cmd_crun(5, 6, "supergroup", "c")) == "live-crun"
    assert asyncio.run(package_module.handle_cmd_csearch(7, 8, "channel", "d")) == "live-csearch"
    assert asyncio.run(package_module.process_crawler_callback({"data": "crawler:detail:9"})) == (
        "live-callback",
        {"data": "crawler:detail:9"},
    )
    assert seen == [
        "cdeliver:1:2:private:a",
        "crawler:3:4:group:b",
        "crun:5:6:supergroup:c",
        "csearch:7:8:channel:d",
        "callback:crawler:detail:9",
    ]


def test_crawler_package_source_uses_direct_handlers_submodule_helper() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from . import handlers" not in source
    assert 'import_module("tg_bot.features.crawler.handlers")' in source
    assert "return await _handlers_module().handle_cmd_cdeliver(chat_id, user_id, chat_type, text)" in source
    assert "return await _handlers_module().handle_cmd_crawler(chat_id, user_id, chat_type, text)" in source
    assert "return await _handlers_module().handle_cmd_crun(chat_id, user_id, chat_type, text)" in source
    assert "return await _handlers_module().handle_cmd_csearch(chat_id, user_id, chat_type, text)" in source
    assert "return await _handlers_module().process_crawler_callback(cb)" in source
