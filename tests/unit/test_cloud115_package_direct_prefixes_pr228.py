from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_cloud115_package_with_live_prefixes(monkeypatch) -> ModuleType:
    sys_modules = __import__("sys").modules

    tg_bot_pkg = _make_package("tg_bot")
    callbacks_pkg = _make_package("tg_bot.callbacks")
    features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    cloud115_pkg.__file__ = str(PACKAGE_PATH)
    cloud115_pkg.__package__ = "tg_bot.features.cloud115"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(
        C115_QR="live-qr:",
        C115_QRSEL="live-qrsel:",
        C115_DIR="live-dir:",
        C115_OFFDIR="live-offdir:",
        C115_DUP="live-dup:",
        C115_COPY="live-copy:",
        C115_FILE="live-file:",
    )

    stale_service = ModuleType("stale_service")
    stale_service._QR_CB_PREFIX = "stale-qr:"
    stale_service._QRSEL_CB_PREFIX = "stale-qrsel:"
    stale_service._DIR_CB_PREFIX = "stale-dir:"
    stale_service._OFFDIR_CB_PREFIX = "stale-offdir:"
    stale_service._DUP_CB_PREFIX = "stale-dup:"
    stale_service._COPY_CB_PREFIX = "stale-copy:"

    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._decode_wrapped_link = object()
    extract._extract_cloud115_offline_urls = object()
    extract.extract_cloud115_offline_urls = object()
    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm._process_115file_callback = object()
    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._persist_cloud115_cookie = object()
    persistence._persist_cloud115_dir = object()
    callback_flows = ModuleType("tg_bot.features.cloud115.callback_flows")
    offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    offdir_picker = ModuleType("tg_bot.features.cloud115.offdir_picker")
    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    queue = ModuleType("tg_bot.features.cloud115.queue")

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features": features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.callback_flows": callback_flows,
        "tg_bot.features.cloud115.offline_submit": offline_submit,
        "tg_bot.features.cloud115.dir_browser": dir_browser,
        "tg_bot.features.cloud115.offdir_picker": offdir_picker,
        "tg_bot.features.cloud115.qr_login": qr_login,
        "tg_bot.features.cloud115.queue": queue,
    }.items():
        monkeypatch.setitem(sys_modules, name, module)

    cloud115_pkg.service = stale_service

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), cloud115_pkg.__dict__)
    return cloud115_pkg


def test_cloud115_package_prefix_exports_use_direct_live_prefixes(monkeypatch) -> None:
    package = _load_cloud115_package_with_live_prefixes(monkeypatch)

    assert package._QR_CB_PREFIX == "live-qr:"
    assert package._QRSEL_CB_PREFIX == "live-qrsel:"
    assert package._DIR_CB_PREFIX == "live-dir:"
    assert package._OFFDIR_CB_PREFIX == "live-offdir:"
    assert package._DUP_CB_PREFIX == "live-dup:"
    assert package._COPY_CB_PREFIX == "live-copy:"
    assert package.QR_CB_PREFIX == "live-qr:"
    assert package.QRSEL_CB_PREFIX == "live-qrsel:"
    assert package.DIR_CB_PREFIX == "live-dir:"
    assert package.OFFDIR_CB_PREFIX == "live-offdir:"
    assert package.DUP_CB_PREFIX == "live-dup:"
    assert package.COPY_CB_PREFIX == "live-copy:"


def test_cloud115_package_source_uses_direct_prefixes_module_for_prefix_exports() -> None:
    source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix as _CBPrefix" in source
    assert "class _LiveCBPrefix" in source
    assert "def _raw(self) -> object:" in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
