from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_cloud115_package_with_live_persistence(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    cloud115_pkg.__file__ = str(PACKAGE_PATH)
    cloud115_pkg.__package__ = "tg_bot.features.cloud115"

    prefixes = ModuleType("tg_bot.callbacks.prefixes")
    prefixes.CBPrefix = SimpleNamespace(
        C115_QR="live-qr:",
        C115_QRSEL="live-qrsel:",
        C115_DIR="live-dir:",
        C115_OFFDIR="live-offdir:",
        C115_DUP="live-dup:",
        C115_COPY="live-copy:",
        C115_FILE="115file:",
    )

    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._decode_wrapped_link = object()
    extract._extract_cloud115_offline_urls = object()
    extract.extract_cloud115_offline_urls = object()
    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm._process_115file_callback = object()

    stale_service = ModuleType("stale_service")
    stale_service._persist_cloud115_cookie = "stale-cookie"
    stale_service._persist_cloud115_dir = "stale-dir"
    stale_service._QR_CB_PREFIX = "live-qr:"
    stale_service._QRSEL_CB_PREFIX = "live-qrsel:"
    stale_service._DIR_CB_PREFIX = "live-dir:"
    stale_service._OFFDIR_CB_PREFIX = "live-offdir:"
    stale_service._DUP_CB_PREFIX = "live-dup:"
    stale_service._COPY_CB_PREFIX = "live-copy:"

    live_service = ModuleType("tg_bot.features.cloud115.service")
    live_service._QR_CB_PREFIX = "live-qr:"
    live_service._QRSEL_CB_PREFIX = "live-qrsel:"
    live_service._DIR_CB_PREFIX = "live-dir:"
    live_service._OFFDIR_CB_PREFIX = "live-offdir:"
    live_service._DUP_CB_PREFIX = "live-dup:"
    live_service._COPY_CB_PREFIX = "live-copy:"

    stale_persistence = ModuleType("stale_persistence_alias")
    stale_persistence._persist_cloud115_cookie = "stale-cookie"
    stale_persistence._persist_cloud115_dir = "stale-dir"

    live_persistence = ModuleType("tg_bot.features.cloud115.persistence")
    live_persistence._persist_cloud115_cookie = "live-cookie"
    live_persistence._persist_cloud115_dir = "live-dir"

    callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")
    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    queue = ModuleType("tg_bot.features.cloud115.queue")

    cloud115_pkg.persistence = stale_persistence

    package_modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.callbacks.prefixes": prefixes,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
        "tg_bot.features.cloud115.service": live_service,
        "tg_bot.features.cloud115.persistence": live_persistence,
        "tg_bot.features.cloud115.callback_flows": callback_flows,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "tg_bot.features.cloud115.offline_submit": offline_submit,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.qr_login": qr_login,
        "tg_bot.features.cloud115.queue": queue,
    }

    for name, module in package_modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), cloud115_pkg.__dict__)
    return cloud115_pkg


def test_cloud115_package_persistence_exports_use_direct_live_persistence(monkeypatch) -> None:
    package = _load_cloud115_package_with_live_persistence(monkeypatch)

    assert package._persist_cloud115_cookie == "live-cookie"
    assert package._persist_cloud115_dir == "live-dir"


def test_cloud115_package_source_uses_direct_persistence_module_for_persist_helpers() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.features.cloud115.persistence import _persist_cloud115_cookie, _persist_cloud115_dir" in source
