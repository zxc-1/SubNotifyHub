from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/hdhive/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_hdhive_package_with_stale_aliases(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(HDHIVE="hdhive:")

    stale_callbacks = ModuleType("stale_callbacks")

    async def _stale_process(_cb):  # type: ignore[no-untyped-def]
        seen.append("stale-callback")
        return "stale-callback"

    stale_callbacks.process_hdhive_callback = _stale_process

    stale_handlers = ModuleType("stale_handlers")

    async def _stale_handle(**_kwargs):  # type: ignore[no-untyped-def]
        seen.append("stale-handler")
        return "stale-handler"

    stale_handlers.handle_hdhive_link = _stale_handle
    stale_handlers.is_hdhive_url = lambda _url: (_ for _ in ()).throw(AssertionError("不应命中 stale handlers"))

    live_callbacks = ModuleType("tg_bot.features.hdhive.callbacks")

    async def _live_process(cb):  # type: ignore[no-untyped-def]
        seen.append(f"callback:{cb['data']}")
        return ("live-callback", cb)

    live_callbacks.process_hdhive_callback = _live_process

    live_handlers = ModuleType("tg_bot.features.hdhive.handlers")

    async def _live_handle(**kwargs):  # type: ignore[no-untyped-def]
        seen.append(f"handler:{kwargs['url']}:{kwargs['chat_type']}")
        return "live-handler"

    def _live_match(url):  # type: ignore[no-untyped-def]
        seen.append(f"match:{url}")
        return url.startswith("https://hdhive")

    live_handlers.handle_hdhive_link = _live_handle
    live_handlers.is_hdhive_url = _live_match

    package_module = ModuleType("tg_bot.features.hdhive")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.hdhive"
    package_module.__path__ = []  # type: ignore[attr-defined]

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.hdhive": package_module,
        "tg_bot.features.hdhive.callbacks": live_callbacks,
        "tg_bot.features.hdhive.handlers": live_handlers,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package_module.callbacks = stale_callbacks
    package_module.handlers = stale_handlers

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)
    return package_module, seen


def test_hdhive_package_wrappers_use_direct_live_submodules(monkeypatch) -> None:
    package_module, seen = _load_hdhive_package_with_stale_aliases(monkeypatch)

    assert asyncio.run(package_module.process_hdhive_callback({"data": "hdhive:pan:1"})) == (
        "live-callback",
        {"data": "hdhive:pan:1"},
    )
    assert (
        asyncio.run(
            package_module.handle_hdhive_link(
                chat_id=1,
                user_id=2,
                chat_type="private",
                url="https://hdhive.example/item/1",
                edit_message_id=3,
            )
        )
        == "live-handler"
    )
    assert package_module.is_hdhive_url("https://hdhive.example/item/2") is True
    assert seen == [
        "callback:hdhive:pan:1",
        "handler:https://hdhive.example/item/1:private",
        "match:https://hdhive.example/item/2",
    ]


def test_hdhive_package_source_uses_direct_submodule_helpers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from . import callbacks" not in source
    assert "from . import handlers" not in source
    assert 'import_module("tg_bot.features.hdhive.callbacks")' in source
    assert 'import_module("tg_bot.features.hdhive.handlers")' in source
    assert "return await _callbacks_module().process_hdhive_callback(cb)" in source
    assert "return await _handlers_module().handle_hdhive_link(" in source
    assert "return _handlers_module().is_hdhive_url(url)" in source
