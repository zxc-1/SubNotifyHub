from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/type_hub/callbacks.py"
PACKAGE_PATH = ROOT / "tg_bot/features/type_hub/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_type_hub_callbacks_with_stale_package_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    type_hub_pkg = _make_package("tg_bot.features.type_hub")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
    )

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _answer_callback(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_api_module.tg_answer_callback = _answer_callback

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub:")

    stale_usecase = ModuleType("stale_usecase")

    async def _stale_process(_cb):  # type: ignore[no-untyped-def]
        seen.append("stale")
        return "stale"

    stale_usecase.process_type_hub_callback = _stale_process

    live_usecase = ModuleType("tg_bot.features.type_hub.type_hub_usecase")

    async def _live_process(cb):  # type: ignore[no-untyped-def]
        seen.append(str(cb.get("data") or ""))
        return ("live-callbacks", cb)

    live_usecase.process_type_hub_callback = _live_process

    callbacks_module = ModuleType("tg_bot.features.type_hub.callbacks")
    callbacks_module.__file__ = str(CALLBACKS_PATH)
    callbacks_module.__package__ = "tg_bot.features.type_hub"

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.type_hub": type_hub_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
        "ports": ports_pkg,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.features.type_hub.type_hub_usecase": live_usecase,
        "tg_bot.features.type_hub.callbacks": callbacks_module,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    type_hub_pkg.type_hub_usecase = stale_usecase

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks_module.__dict__)
    return callbacks_module, seen


def _load_type_hub_package_with_stale_callbacks_alias(monkeypatch) -> tuple[ModuleType, list[str]]:
    sys_modules = __import__("sys").modules
    seen: list[str] = []

    tg_bot_pkg = _make_package("tg_bot")
    app_pkg = _make_package("tg_bot.app")
    features_pkg = _make_package("tg_bot.features")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    core_pkg = _make_package("core")

    feature_registry = ModuleType("tg_bot.app.feature_registry")
    feature_registry.CallbackRegistry = object
    feature_registry.CommandRegistry = object

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(TYPE_HUB="type_hub:")

    stale_callbacks = ModuleType("stale_callbacks")

    async def _stale_process(_cb):  # type: ignore[no-untyped-def]
        seen.append("stale")
        return "stale"

    stale_callbacks.process_type_hub_callback = _stale_process

    live_callbacks = ModuleType("tg_bot.features.type_hub.callbacks")

    async def _live_process(cb):  # type: ignore[no-untyped-def]
        seen.append(str(cb.get("data") or ""))
        return ("live-package", cb)

    live_callbacks.process_type_hub_callback = _live_process

    package_module = ModuleType("tg_bot.features.type_hub")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.type_hub"
    package_module.__path__ = []  # type: ignore[attr-defined]

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.app.feature_registry": feature_registry,
        "tg_bot.features": features_pkg,
        "tg_bot.features.type_hub": package_module,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "core": core_pkg,
        "core.logging": logging_module,
        "tg_bot.features.type_hub.callbacks": live_callbacks,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    package_module.callbacks = stale_callbacks

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)
    return package_module, seen


def test_type_hub_callbacks_use_direct_live_usecase_submodule(monkeypatch) -> None:
    callbacks_module, seen = _load_type_hub_callbacks_with_stale_package_alias(monkeypatch)

    result = asyncio.run(callbacks_module.process_type_hub_callback({"data": "type_hub:pick:1"}))

    assert result is None
    assert seen == ["type_hub:pick:1"]


def test_type_hub_package_process_callback_uses_direct_live_callbacks_submodule(monkeypatch) -> None:
    package_module, seen = _load_type_hub_package_with_stale_callbacks_alias(monkeypatch)

    result = asyncio.run(package_module.process_type_hub_callback({"data": "type_hub:close:2"}))

    assert result == ("live-package", {"data": "type_hub:close:2"})
    assert seen == ["type_hub:close:2"]
