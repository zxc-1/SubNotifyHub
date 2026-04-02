from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
CALLBACKS_PATH = ROOT / "tg_bot/features/account/callbacks.py"
HANDLERS_PATH = ROOT / "tg_bot/features/account/handlers.py"
VIEWS_PATH = ROOT / "tg_bot/features/account/views.py"


def _load_account_shims_with_fake_service(monkeypatch) -> tuple[ModuleType, ModuleType, ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    account_pkg = ModuleType("tg_bot.features.account")
    account_pkg.__path__ = []  # type: ignore[attr-defined]

    service = ModuleType("tg_bot.features.account.service")
    service.ACC_CB_PREFIX = object()
    service.process_account_callback = object()
    service.send_account_panel = object()
    service.send_mediahelp_detail = object()
    service.send_cloud115_detail = object()
    service.mediahelp_need_config_or_relogin_msg = object()

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = lambda: SimpleNamespace(MEDIAHELP_TOKEN="")
    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc-v1:", MENU="menu-v1:")

    callbacks = ModuleType("tg_bot.features.account.callbacks")
    callbacks.__file__ = str(CALLBACKS_PATH)
    callbacks.__package__ = "tg_bot.features.account"

    handlers = ModuleType("tg_bot.features.account.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.account"

    views = ModuleType("tg_bot.features.account.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.account"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account", account_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.service", service)
    monkeypatch.setitem(sys_modules, "ports.settings_provider", settings_provider)
    monkeypatch.setitem(sys_modules, "tg_bot.callbacks.prefixes", prefixes_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.callbacks", callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.handlers", handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.views", views)

    exec(compile(CALLBACKS_PATH.read_text(encoding="utf-8"), str(CALLBACKS_PATH), "exec"), callbacks.__dict__)
    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)
    return callbacks, handlers, views, service


def test_account_shims_follow_live_service_exports(monkeypatch) -> None:
    callbacks, handlers, views, service = _load_account_shims_with_fake_service(monkeypatch)

    new_callback = object()
    new_panel = object()
    new_mediahelp = object()
    new_cloud115 = object()
    prefixes_module = __import__("sys").modules["tg_bot.callbacks.prefixes"]
    prefixes_module.CBPrefix = SimpleNamespace(ACC="acc-v2:", MENU="menu-v2:")
    service.process_account_callback = new_callback
    service.send_account_panel = new_panel
    service.send_mediahelp_detail = new_mediahelp
    service.send_cloud115_detail = new_cloud115

    callbacks_source = CALLBACKS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")
    views_source = VIEWS_PATH.read_text(encoding="utf-8")

    assert "from .service import ACC_CB_PREFIX, process_account_callback" not in callbacks_source
    assert "from .service import send_account_panel" not in handlers_source
    assert "from .service import mediahelp_need_config_or_relogin_msg" not in views_source
    assert "from . import service" not in callbacks_source
    assert "from . import service" not in handlers_source
    assert "from . import service" not in views_source
    assert 'import_module("tg_bot.features.account.service")' not in callbacks_source
    assert 'import_module("tg_bot.features.account.handlers")' in callbacks_source
    assert 'import_module("tg_bot.callbacks.prefixes")' in callbacks_source
    assert 'import_module("tg_bot.features.account.service")' not in handlers_source
    assert "async def send_account_panel" in handlers_source
    assert "async def send_mediahelp_detail" in handlers_source
    assert "async def send_cloud115_detail" in handlers_source
    assert "async def process_account_callback" in callbacks_source
    assert 'import_module("tg_bot.features.account.service")' not in views_source
    assert 'import_module("ports.settings_provider")' in views_source

    assert callbacks.ACC_CB_PREFIX == "acc-v2:"
    assert callbacks.process_account_callback is not new_callback
    assert callable(callbacks.process_account_callback)
    assert handlers.send_account_panel is not new_panel
    assert callable(handlers.send_account_panel)
    assert handlers.send_mediahelp_detail is not new_mediahelp
    assert callable(handlers.send_mediahelp_detail)
    assert handlers.send_cloud115_detail is not new_cloud115
    assert callable(handlers.send_cloud115_detail)
    assert views.mediahelp_need_config_or_relogin_msg() == "❌ 未配置 MediaHelp TOKEN（从未登录/未写入），请先在 UI 里登录"

    __import__("sys").modules["ports.settings_provider"].get_settings = lambda: SimpleNamespace(MEDIAHELP_TOKEN="token")

    assert views.mediahelp_need_config_or_relogin_msg() == "⚠️ MediaHelp token 可能已过期/需重登（将尝试 401 自动重登，失败请在 UI 里重新登录）"
