from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_INIT = ROOT / "settings/__init__.py"
EMBY_INIT = ROOT / "integrations/emby/__init__.py"
TELEGRAM_INIT = ROOT / "notifier/telegram/__init__.py"


def _load_module(module_name: str, file_path: Path, package_name: str, monkeypatch, extra_modules: dict[str, ModuleType]) -> ModuleType:
    module = ModuleType(module_name)
    module.__file__ = str(file_path)
    module.__package__ = package_name

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, module_name, module)
    for name, value in extra_modules.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(file_path.read_text(encoding="utf-8"), str(file_path), "exec"), module.__dict__)
    return module


def test_settings_emby_and_telegram_packages_follow_live_exports(monkeypatch) -> None:
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_all = ModuleType("settings.all")
    settings_all.Settings = object()
    settings_runtime = ModuleType("settings.runtime")
    settings_runtime.bind_settings = object()
    settings_runtime.get_settings = object()
    settings_runtime.get_settings_optional = object()
    settings_runtime.reload_settings = object()
    settings_runtime.reset_settings = object()
    settings_runtime.set_settings = object()

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    emby_pkg = ModuleType("integrations.emby")
    emby_pkg.__path__ = []  # type: ignore[attr-defined]
    emby_client = ModuleType("integrations.emby.client")
    emby_client.EmbyClient = object()

    notifier_pkg = ModuleType("notifier")
    notifier_pkg.__path__ = []  # type: ignore[attr-defined]
    telegram_pkg = ModuleType("notifier.telegram")
    telegram_pkg.__path__ = []  # type: ignore[attr-defined]
    telegram_notifier = ModuleType("notifier.telegram.telegram_notifier")
    telegram_notifier.TelegramNotifier = object()

    extra = {
        "settings": settings_pkg,
        "settings.all": settings_all,
        "settings.runtime": settings_runtime,
        "integrations": integrations_pkg,
        "integrations.emby": emby_pkg,
        "integrations.emby.client": emby_client,
        "notifier": notifier_pkg,
        "notifier.telegram": telegram_pkg,
        "notifier.telegram.telegram_notifier": telegram_notifier,
    }

    settings_init = _load_module("settings", SETTINGS_INIT, "settings", monkeypatch, extra)
    emby_init = _load_module("integrations.emby", EMBY_INIT, "integrations.emby", monkeypatch, extra)
    telegram_init = _load_module("notifier.telegram", TELEGRAM_INIT, "notifier.telegram", monkeypatch, extra)

    new_settings_cls = object()
    new_bind = object()
    new_get = object()
    settings_all.Settings = new_settings_cls
    settings_runtime.bind_settings = new_bind
    settings_runtime.get_settings = new_get

    new_emby_client = object()
    emby_client.EmbyClient = new_emby_client

    new_telegram_notifier = object()
    telegram_notifier.TelegramNotifier = new_telegram_notifier

    assert settings_init.Settings is new_settings_cls
    assert settings_init.bind_settings is new_bind
    assert settings_init.get_settings is new_get
    assert emby_init.EmbyClient is new_emby_client
    assert telegram_init.TelegramNotifier is new_telegram_notifier


def test_settings_emby_and_telegram_sources_do_not_keep_static_re_exports() -> None:
    assert "from .all import Settings as Settings" not in SETTINGS_INIT.read_text(encoding="utf-8")
    assert "from .runtime import bind_settings as bind_settings" not in SETTINGS_INIT.read_text(encoding="utf-8")
    assert "from .client import EmbyClient as EmbyClient" not in EMBY_INIT.read_text(encoding="utf-8")
    assert "from .telegram_notifier import TelegramNotifier as TelegramNotifier" not in TELEGRAM_INIT.read_text(encoding="utf-8")
