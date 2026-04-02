from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
PACKAGE_PATH = ROOT / "tg_bot/features/cloud115/__init__.py"


def _load_cloud115_package_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__file__ = str(PACKAGE_PATH)
    cloud115_pkg.__package__ = "tg_bot.features.cloud115"
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")

    class _FakeCBPrefix:
        C115_QR = object()
        C115_QRSEL = object()
        C115_DIR = object()
        C115_OFFDIR = object()
        C115_DUP = object()
        C115_COPY = object()
        C115_FILE = "115file:"

    callbacks_prefixes.CBPrefix = _FakeCBPrefix

    extract = ModuleType("tg_bot.features.cloud115.extract")
    extract._decode_wrapped_link = object()
    extract._extract_cloud115_offline_urls = object()
    extract.extract_cloud115_offline_urls = object()

    offline_file_confirm = ModuleType("tg_bot.features.cloud115.offline_file_confirm")
    offline_file_confirm._process_115file_callback = object()

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    persistence._persist_cloud115_cookie = object()
    persistence._persist_cloud115_dir = object()

    callbacks = ModuleType("tg_bot.features.cloud115.callbacks")
    callbacks._process_115qr_callback = object()
    callbacks._process_115qrsel_callback = object()
    callbacks._process_115dir_callback = object()
    callbacks._process_115offdir_callback = object()
    callbacks._process_115dup_callback = object()
    callbacks._process_115copy_callback = object()

    handlers = ModuleType("tg_bot.features.cloud115.handlers")
    handlers.handle_cloud115_offline = object()
    handlers.handle_cmd_dir = object()
    handlers.handle_cmd_queue = object()

    views = ModuleType("tg_bot.features.cloud115.views")
    views.start_offdir_picker = object()
    views._start_dir_browser = object()

    qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    qr_login.handle_cloud115_qrcode_login = object()

    commands = ModuleType("tg_bot.features.cloud115.commands")
    commands._handle_cmd_dir = object()
    commands._handle_cmd_queue = object()

    modules = {
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.offline_file_confirm": offline_file_confirm,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.callbacks": callbacks,
        "tg_bot.features.cloud115.handlers": handlers,
        "tg_bot.features.cloud115.views": views,
        "tg_bot.features.cloud115.qr_login": qr_login,
        "tg_bot.features.cloud115.commands": commands,
    }

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), cloud115_pkg.__dict__)
    return cloud115_pkg, modules


def test_cloud115_package_live_exports_follow_canonical_modules(monkeypatch) -> None:
    package, modules = _load_cloud115_package_with_fake_modules(monkeypatch)

    source = PACKAGE_PATH.read_text(encoding="utf-8")
    assert "from .extract import (" not in source
    assert "from .offline_file_confirm import (" not in source
    assert "from .service import (" not in source

    extract = modules["tg_bot.features.cloud115.extract"]
    offline_file_confirm = modules["tg_bot.features.cloud115.offline_file_confirm"]
    prefixes = modules["tg_bot.callbacks.prefixes"]
    persistence = modules["tg_bot.features.cloud115.persistence"]

    new_decode = object()
    new_private_extract = object()
    new_public_extract = object()
    new_file_callback = object()
    new_qr = object()
    new_qrsel = object()
    new_dir = object()
    new_offdir = object()
    new_dup = object()
    new_copy = object()
    new_cookie = object()
    new_dir_persist = object()

    extract._decode_wrapped_link = new_decode
    extract._extract_cloud115_offline_urls = new_private_extract
    extract.extract_cloud115_offline_urls = new_public_extract
    offline_file_confirm._process_115file_callback = new_file_callback
    prefixes.CBPrefix.C115_QR = new_qr
    prefixes.CBPrefix.C115_QRSEL = new_qrsel
    prefixes.CBPrefix.C115_DIR = new_dir
    prefixes.CBPrefix.C115_OFFDIR = new_offdir
    prefixes.CBPrefix.C115_DUP = new_dup
    prefixes.CBPrefix.C115_COPY = new_copy
    persistence._persist_cloud115_cookie = new_cookie
    persistence._persist_cloud115_dir = new_dir_persist

    assert package._decode_wrapped_link is new_decode
    assert package._extract_cloud115_offline_urls is new_private_extract
    assert package.extract_cloud115_offline_urls is new_public_extract
    assert package._process_115file_callback is new_file_callback
    assert package._QR_CB_PREFIX is new_qr
    assert package._QRSEL_CB_PREFIX is new_qrsel
    assert package._DIR_CB_PREFIX is new_dir
    assert package._OFFDIR_CB_PREFIX is new_offdir
    assert package._DUP_CB_PREFIX is new_dup
    assert package._COPY_CB_PREFIX is new_copy
    assert package.QR_CB_PREFIX is new_qr
    assert package.QRSEL_CB_PREFIX is new_qrsel
    assert package.DIR_CB_PREFIX is new_dir
    assert package.OFFDIR_CB_PREFIX is new_offdir
    assert package.DUP_CB_PREFIX is new_dup
    assert package.COPY_CB_PREFIX is new_copy
    assert package._persist_cloud115_cookie is new_cookie
    assert package._persist_cloud115_dir is new_dir_persist
