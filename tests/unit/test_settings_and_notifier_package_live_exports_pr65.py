from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_INIT = ROOT / "settings/__init__.py"
SETTINGS_ALL = ROOT / "settings/all.py"
SETTINGS_BASE = ROOT / "settings/base.py"
SETTINGS_CORE = ROOT / "settings/core.py"
SETTINGS_ADMIN = ROOT / "settings/admin.py"
SETTINGS_WEBHOOK = ROOT / "settings/webhook.py"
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


def test_settings_domain_mixins_own_admin_and_webhook_fields() -> None:
    all_source = SETTINGS_ALL.read_text(encoding="utf-8")
    base_source = SETTINGS_BASE.read_text(encoding="utf-8")
    core_source = SETTINGS_CORE.read_text(encoding="utf-8")
    admin_source = SETTINGS_ADMIN.read_text(encoding="utf-8")
    webhook_source = SETTINGS_WEBHOOK.read_text(encoding="utf-8")

    assert "from .core import BaseSettingsCore" in SETTINGS_BASE.read_text(encoding="utf-8")
    assert "AdminSettings" in all_source
    assert "WebhookSettings" in all_source
    assert "class BaseSettingsCore(" in core_source
    assert "class AdminSettings" in admin_source
    assert "class WebhookSettings" in webhook_source

    assert "ADMIN_USERNAME:" in admin_source
    assert "ADMIN_PBKDF2_ITERATIONS" in admin_source
    assert "@field_validator(\"ADMIN_SESSION_SAMESITE\")" in admin_source
    assert "WEBHOOK_ALLOWED_IPS" in webhook_source
    assert "ADULT_FORCE_LIBRARIES" in webhook_source
    assert "_parse_webhook_list_str_fields" in webhook_source

    assert "ADMIN_USERNAME:" not in base_source
    assert "WEBHOOK_ALLOWED_IPS" not in base_source
