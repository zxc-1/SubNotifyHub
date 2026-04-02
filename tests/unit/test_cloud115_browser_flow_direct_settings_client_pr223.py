from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/cloud115/browser_flow.py"
DIR_BROWSER_PATH = ROOT / "tg_bot/features/cloud115/dir_browser.py"
OFFDIR_PICKER_PATH = ROOT / "tg_bot/features/cloud115/offdir_picker.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_browser_flow_with_live_settings_and_client(monkeypatch) -> tuple[ModuleType, list[tuple[str, object]]]:
    sys_modules = __import__("sys").modules
    events: list[tuple[str, object]] = []

    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    ports_pkg = _make_package("ports")
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn_once=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        ok=lambda *args, **kwargs: None,
    )

    settings_provider_module = ModuleType("ports.settings_provider")

    def _get_settings_v2():
        events.append(("get-settings", None))
        return SimpleNamespace(CLOUD115_API_TIMEOUT_SEC=12.5)

    settings_provider_module.get_settings = _get_settings_v2

    client_module = ModuleType("integrations.cloud115.client")

    class _LiveCloud115Client:
        def __init__(self, cookie: str, *, timeout: float):  # type: ignore[no-untyped-def]
            events.append(("client-init", {"cookie": cookie, "timeout": timeout}))

        async def list_child_folders(self, current_cid: int, *, offset: int, limit: int):  # type: ignore[no-untyped-def]
            events.append(
                (
                    "list-child-folders",
                    {
                        "current_cid": current_cid,
                        "offset": offset,
                        "limit": limit,
                    },
                )
            )
            return [SimpleNamespace(file_id=7, name="电影"), SimpleNamespace(file_id=8, name="剧集")], 23

        async def close(self):  # type: ignore[no-untyped-def]
            events.append(("client-close", None))
            return None

    client_module.Cloud115Client = _LiveCloud115Client

    browser_flow = ModuleType("tg_bot.features.cloud115.browser_flow")
    browser_flow.__file__ = str(MODULE_PATH)
    browser_flow.__package__ = "tg_bot.features.cloud115"

    for name, module in {
        "core": core_pkg,
        "core.logging": logging_module,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.client": client_module,
        "ports": ports_pkg,
        "ports.settings_provider": settings_provider_module,
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.browser_flow": browser_flow,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), browser_flow.__dict__)
    return browser_flow, events


def test_browser_flow_uses_direct_live_settings_and_client(monkeypatch) -> None:
    browser_flow, events = _load_browser_flow_with_live_settings_and_client(monkeypatch)

    folders, total = asyncio.run(browser_flow.fetch_child_folders(cookie="cookie-live", current_cid=9, offset=20, page=10))

    assert [getattr(folder, "file_id", 0) for folder in folders] == [7, 8]
    assert total == 23
    assert ("get-settings", None) in events
    assert ("client-init", {"cookie": "cookie-live", "timeout": 12.5}) in events
    assert ("list-child-folders", {"current_cid": 9, "offset": 20, "limit": 10}) in events
    assert ("client-close", None) in events


def test_browser_flow_and_dir_callers_sources_use_direct_settings_client_helpers() -> None:
    browser_flow_source = MODULE_PATH.read_text(encoding="utf-8")
    dir_browser_source = DIR_BROWSER_PATH.read_text(encoding="utf-8")
    offdir_picker_source = OFFDIR_PICKER_PATH.read_text(encoding="utf-8")

    assert "from ports.settings_provider import get_settings" in browser_flow_source
    assert "from integrations.cloud115.client import Cloud115Client" in browser_flow_source
    assert "core.get_settings()" not in browser_flow_source
    assert "core.Cloud115Client(" not in browser_flow_source
    assert "fetch_child_folders(core," not in dir_browser_source
    assert "fetch_child_folders(core," not in offdir_picker_source
    assert "fetch_child_folders(cookie=" in dir_browser_source
    assert "fetch_child_folders(cookie=" in offdir_picker_source
