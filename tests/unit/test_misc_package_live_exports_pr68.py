from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
HDHIVE_INIT = ROOT / "services/hdhive/__init__.py"
TG_SERVICES_INIT = ROOT / "tg_bot/services/__init__.py"
MEDIAHELP_INIT = ROOT / "notifier/mediahelp/__init__.py"
HOTLIST_INIT = ROOT / "douban_hotlist/__init__.py"
CLOUD115_INIT = ROOT / "integrations/cloud115/__init__.py"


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


def test_misc_packages_follow_live_exports(monkeypatch) -> None:
    services_pkg = ModuleType("services")
    services_pkg.__path__ = []  # type: ignore[attr-defined]
    hdhive_pkg = ModuleType("services.hdhive")
    hdhive_pkg.__path__ = []  # type: ignore[attr-defined]
    checkin_runner = ModuleType("services.hdhive.checkin_runner")
    checkin_runner.checkin_all_accounts = object()

    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_services_pkg = ModuleType("tg_bot.services")
    tg_services_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_polling_service = ModuleType("tg_bot.services.tg_polling_service")
    tg_polling_service.TgPollingService = object()

    notifier_pkg = ModuleType("notifier")
    notifier_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("notifier.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_format = ModuleType("notifier.mediahelp.format")
    mediahelp_format.build_mediahelp_notification = object()
    mediahelp_models = ModuleType("notifier.mediahelp.models")
    mediahelp_models.MediaHelpNotifyPayload = object()

    hotlist_pkg = ModuleType("douban_hotlist")
    hotlist_pkg.__path__ = []  # type: ignore[attr-defined]
    hotlist_runtime = ModuleType("douban_hotlist.runtime")
    hotlist_runtime.run_hotlist_daemon = object()

    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("integrations.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_client = ModuleType("integrations.cloud115.client")
    cloud115_client.Cloud115Client = object()
    cloud115_client.Cloud115Item = object()

    extra = {
        "services": services_pkg,
        "services.hdhive": hdhive_pkg,
        "services.hdhive.checkin_runner": checkin_runner,
        "tg_bot": tg_bot_pkg,
        "tg_bot.services": tg_services_pkg,
        "tg_bot.services.tg_polling_service": tg_polling_service,
        "notifier": notifier_pkg,
        "notifier.mediahelp": mediahelp_pkg,
        "notifier.mediahelp.format": mediahelp_format,
        "notifier.mediahelp.models": mediahelp_models,
        "douban_hotlist": hotlist_pkg,
        "douban_hotlist.runtime": hotlist_runtime,
        "integrations": integrations_pkg,
        "integrations.cloud115": cloud115_pkg,
        "integrations.cloud115.client": cloud115_client,
    }

    hdhive_init = _load_module("services.hdhive", HDHIVE_INIT, "services.hdhive", monkeypatch, extra)
    tg_services_init = _load_module("tg_bot.services", TG_SERVICES_INIT, "tg_bot.services", monkeypatch, extra)
    mediahelp_init = _load_module("notifier.mediahelp", MEDIAHELP_INIT, "notifier.mediahelp", monkeypatch, extra)
    hotlist_init = _load_module("douban_hotlist", HOTLIST_INIT, "douban_hotlist", monkeypatch, extra)
    cloud115_init = _load_module("integrations.cloud115", CLOUD115_INIT, "integrations.cloud115", monkeypatch, extra)

    new_checkin = object()
    new_tg_service = object()
    new_mediahelp_builder = object()
    new_mediahelp_payload = object()
    new_hotlist_daemon = object()
    new_cloud115_client = object()
    new_cloud115_item = object()

    checkin_runner.checkin_all_accounts = new_checkin
    tg_polling_service.TgPollingService = new_tg_service
    mediahelp_format.build_mediahelp_notification = new_mediahelp_builder
    mediahelp_models.MediaHelpNotifyPayload = new_mediahelp_payload
    hotlist_runtime.run_hotlist_daemon = new_hotlist_daemon
    cloud115_client.Cloud115Client = new_cloud115_client
    cloud115_client.Cloud115Item = new_cloud115_item

    assert hdhive_init.checkin_all_accounts is new_checkin
    assert tg_services_init.TgPollingService is new_tg_service
    assert mediahelp_init.build_mediahelp_notification is new_mediahelp_builder
    assert mediahelp_init.MediaHelpNotifyPayload is new_mediahelp_payload
    assert hotlist_init.run_hotlist_daemon is new_hotlist_daemon
    assert cloud115_init.Cloud115Client is new_cloud115_client
    assert cloud115_init.Cloud115Item is new_cloud115_item


def test_misc_package_sources_do_not_keep_static_re_exports() -> None:
    assert "from .checkin_runner import checkin_all_accounts" not in HDHIVE_INIT.read_text(encoding="utf-8")
    assert "from .tg_polling_service import TgPollingService" not in TG_SERVICES_INIT.read_text(encoding="utf-8")
    assert "from .format import build_mediahelp_notification" not in MEDIAHELP_INIT.read_text(encoding="utf-8")
    assert "from .models import MediaHelpNotifyPayload" not in MEDIAHELP_INIT.read_text(encoding="utf-8")
    assert "from .runtime import run_hotlist_daemon" not in HOTLIST_INIT.read_text(encoding="utf-8")
    assert "from .client import Cloud115Client, Cloud115Item" not in CLOUD115_INIT.read_text(encoding="utf-8")
