from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
COMMAND_PATH = ROOT / "tg_bot/app/command_router.py"
ROUTES_PATH = ROOT / "tg_bot/app/dispatcher_cb_routes.py"


class _FakeCommandRegistry:
    def __init__(self) -> None:
        self.routes: dict[str, object] = {}

    def add(self, names, fn) -> None:
        for name in names:
            self.routes[str(name)] = fn


def _load_command_router_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(fail=lambda *args, **kwargs: None)

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(ADMIN_USERNAME="admin", APP_VERSION="v-test")

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_send_message = _noop_async

    feature_registry_module = ModuleType("tg_bot.app.feature_registry")
    feature_registry_module.CommandRegistry = _FakeCommandRegistry
    feature_registry_module.build_command_routes = lambda **kwargs: {}

    menu_module = ModuleType("tg_bot.common.menu")
    menu_module._send_help_view = _noop_async
    menu_module._send_link_menu = _noop_async
    menu_module._send_lixian_menu = _noop_async
    menu_module._send_main_menu = _noop_async

    storage_module = ModuleType("tg_bot.storage")
    storage_module.set_lixian_dir_pick_mode = lambda *_args, **_kwargs: None

    command_module = ModuleType("tg_bot.app.command_router")
    command_module.__file__ = str(COMMAND_PATH)
    command_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.app.feature_registry": feature_registry_module,
        "tg_bot.common.menu": menu_module,
        "tg_bot.storage": storage_module,
        "tg_bot.app.command_router": command_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(COMMAND_PATH.read_text(encoding="utf-8"), str(COMMAND_PATH), "exec"), command_module.__dict__)
    return command_module, modules


def _load_dispatcher_cb_routes_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]

    feature_registry_module = ModuleType("tg_bot.app.feature_registry")
    feature_registry_module.build_callback_routes = lambda *, builtin_routes: list(builtin_routes)

    callback_router_module = ModuleType("tg_bot.common.callback_router")
    callback_router_module.prefix_route = lambda prefix, handler, *, name: {"prefix": prefix, "handler": handler, "name": name}

    job_callbacks_module = ModuleType("tg_bot.common.job_callbacks")
    job_callbacks_module.on_job_callback = object()

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(JOB="job:")

    routes_module = ModuleType("tg_bot.app.dispatcher_cb_routes")
    routes_module.__file__ = str(ROUTES_PATH)
    routes_module.__package__ = "tg_bot.app"

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.app.feature_registry": feature_registry_module,
        "tg_bot.common.callback_router": callback_router_module,
        "tg_bot.common.job_callbacks": job_callbacks_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.app.dispatcher_cb_routes": routes_module,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(ROUTES_PATH.read_text(encoding="utf-8"), str(ROUTES_PATH), "exec"), routes_module.__dict__)
    return routes_module, modules


def test_command_router_uses_live_registry_menu_and_storage_modules(monkeypatch) -> None:
    command_module, modules = _load_command_router_with_fake_modules(monkeypatch)
    seen: list[tuple[str, object, object]] = []
    sent: list[tuple[int, str]] = []

    async def _send_main_menu_v2(chat_id: int, user_id: int) -> None:
        seen.append(("menu", chat_id, user_id))

    def _set_dir_pick_mode_v2(user_id: int, mode: str) -> None:
        seen.append(("dir", user_id, mode))

    def _build_command_routes_v2(*, chat_id: int, user_id: int, builtin_register, **kwargs):
        seen.append(("routes", chat_id, user_id))
        registry = modules["tg_bot.app.feature_registry"].CommandRegistry()
        builtin_register(registry)
        return registry.routes

    async def _fake_send_message(chat_id: int, text: str) -> None:
        sent.append((chat_id, text))

    modules["tg_bot.common.menu"]._send_main_menu = _send_main_menu_v2
    modules["tg_bot.storage"].set_lixian_dir_pick_mode = _set_dir_pick_mode_v2
    modules["tg_bot.app.feature_registry"].build_command_routes = _build_command_routes_v2
    command_module.tg_send_message = _fake_send_message

    handled = asyncio.run(
        command_module.handle_command(
            chat_id=11,
            user_id=22,
            chat_type="private",
            cmd="start",
        )
    )

    assert handled is True
    assert seen == [("routes", 11, 22), ("menu", 11, 22)]

    seen.clear()
    sent.clear()

    handled = asyncio.run(
        command_module.handle_command(
            chat_id=11,
            user_id=22,
            chat_type="private",
            cmd="dirset",
        )
    )

    assert handled is True
    assert seen == [("routes", 11, 22), ("dir", 22, "ask")]
    assert sent == [(11, "🧭 已开启：提交前弹出目录选择")]


def test_dispatcher_cb_routes_uses_live_feature_registry_module(monkeypatch) -> None:
    routes_module, modules = _load_dispatcher_cb_routes_with_fake_modules(monkeypatch)

    modules["tg_bot.app.feature_registry"].build_callback_routes = lambda *, builtin_routes: list(builtin_routes) + ["feature-v2"]

    routes = routes_module.build_callback_routes()

    assert routes[-1] == "feature-v2"
    assert routes[0]["name"] == "job"


def test_route_builder_sources_do_not_keep_static_registry_menu_or_storage_imports() -> None:
    command_source = COMMAND_PATH.read_text(encoding="utf-8")
    routes_source = ROUTES_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.app.feature_registry import CommandRegistry, build_command_routes" not in command_source
    assert "from tg_bot.common.menu import _send_help_view, _send_link_menu, _send_lixian_menu, _send_main_menu" not in command_source
    assert "from tg_bot.storage import set_lixian_dir_pick_mode" not in command_source
    assert "from tg_bot.app.feature_registry import build_callback_routes as _build_feature_routes" not in routes_source
