from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


TG_BOT_API_EXPORTS = [
    "tg_answer_callback",
    "tg_clear_keyboard",
    "tg_edit_message",
    "tg_edit_message_caption_clear_kb",
    "tg_edit_message_caption_kb",
    "tg_edit_message_clear_kb",
    "tg_edit_message_kb",
    "tg_send_message",
    "tg_send_message_ret",
    "tg_send_photo_ret",
]
STORAGE_EXPORTS = [
    "cleanup_pending_offline_dup",
    "create_pending_offline_dup",
    "delete_pending_offline_dup",
    "get_pending_offline_dup",
    "init_db",
    "offline_dedup_filter_new",
    "offline_dedup_purge",
    "offline_seen_bump",
]
EXTRACT_EXPORTS = [
    "_extract_task_hint_from_resp",
    "_magnet_min_url",
    "_offline_key",
    "_offline_title_and_brief",
]
PERSISTENCE_EXPORTS = [
    "_cloud115_resolve_wp_path_id",
    "_current_dir_label",
    "_persist_cloud115_cookie",
    "_persist_cloud115_dir",
    "_persist_env_local",
    "_pick_dir_wp_path_id",
    "persist_cloud115_cookie_async",
    "persist_cloud115_dir_async",
]


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _assign_object_exports(module: ModuleType, names: list[str]) -> ModuleType:
    for export_name in names:
        setattr(module, export_name, object())
    return module


def _make_service_module() -> ModuleType:
    service = ModuleType("tg_bot.features.cloud115.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.cloud115"
    return service


def _make_runtime_config_module() -> ModuleType:
    runtime_config = ModuleType("integrations.cloud115.runtime_config")
    runtime_config.calls: list[dict[str, object]] = []

    def _configure_cloud115_runtime(**kwargs):
        runtime_config.calls.append(kwargs)

    runtime_config.configure_cloud115_runtime = _configure_cloud115_runtime
    return runtime_config


def _build_package_modules(service: ModuleType) -> dict[str, ModuleType]:
    return {
        "core": _make_package("core"),
        "integrations": _make_package("integrations"),
        "integrations.cloud115": _make_package("integrations.cloud115"),
        "ports": _make_package("ports"),
        "settings": _make_package("settings"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.storage.tables": _make_package("tg_bot.storage.tables"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
        "tg_bot.features.cloud115.service": service,
    }


def _build_core_and_integration_modules() -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda name: {"logger": name},
            log_ok=object(),
            log_run=object(),
        ),
        "integrations.cloud115.client": _make_module(
            "integrations.cloud115.client",
            Cloud115Client=object(),
        ),
        "integrations.cloud115.qrcode": _make_module(
            "integrations.cloud115.qrcode",
            QR_SESSIONS=object(),
            exchange_qrcode_for_cookie=object(),
            poll_qrcode_status=object(),
            start_qrcode_login=object(),
        ),
        "integrations.cloud115.runtime_config": _make_runtime_config_module(),
    }


def _build_ports_and_settings_modules() -> dict[str, ModuleType]:
    tg_bot_api = _assign_object_exports(
        ModuleType("ports.tg_bot_api"),
        TG_BOT_API_EXPORTS,
    )
    return {
        "ports.settings_provider": _make_module(
            "ports.settings_provider",
            get_settings=object(),
        ),
        "ports.tg_bot_api": tg_bot_api,
        "settings.retries": _make_module(
            "settings.retries",
            RetryCategory=SimpleNamespace(EXTERNAL_SERVICE="external"),
            get_retry_config=lambda category: SimpleNamespace(max_retries=3, backoff=0.5),
        ),
        "settings.runtime": _make_module(
            "settings.runtime",
            reload_settings=object(),
        ),
        "settings.timeouts": _make_module(
            "settings.timeouts",
            TimeoutCategory=SimpleNamespace(CLOUD115_API="cloud115", HTTP_DEFAULT="http_default"),
            get_timeout=lambda category: 12.0,
        ),
        "settings.urls": _make_module(
            "settings.urls",
            URLCategory=SimpleNamespace(
                CLOUD115_QRCODE="cloud115_qrcode",
                CLOUD115_PASSPORT="cloud115_passport",
                CLOUD115_REFERER="cloud115_referer",
            ),
            get_url=lambda category: f"https://example.invalid/{category}",
        ),
    }


def _build_tg_bot_modules() -> dict[str, ModuleType]:
    storage = _assign_object_exports(_make_package("tg_bot.storage"), STORAGE_EXPORTS)
    storage_offline = _assign_object_exports(
        ModuleType("tg_bot.storage.tables.offline"),
        STORAGE_EXPORTS[:-1],
    )
    storage_offline.offline_seen_bump = object()
    extract = _assign_object_exports(
        ModuleType("tg_bot.features.cloud115.extract"),
        EXTRACT_EXPORTS,
    )
    persistence = _assign_object_exports(
        ModuleType("tg_bot.features.cloud115.persistence"),
        PERSISTENCE_EXPORTS,
    )
    return {
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(
                C115_QR="115qr:",
                C115_QRSEL="115qrsel:",
                C115_DIR="115dir:",
                C115_OFFDIR="115offdir:",
                C115_DUP="115dup:",
                C115_FILE="115file:",
            ),
        ),
        "tg_bot.common.menu": _make_module(
            "tg_bot.common.menu",
            _send_lixian_menu=object(),
        ),
        "tg_bot.common.outmsg": _make_module(
            "tg_bot.common.outmsg",
            TgOutMessage=type("FakeTgOutMessage", (), {}),
        ),
        "tg_bot.common.patterns": _make_module(
            "tg_bot.common.patterns",
            ED2K_RE=object(),
            MAGNET_RE=object(),
            SHARE_RE=object(),
            URL_RE=object(),
        ),
        "tg_bot.common.session_manager": _make_module(
            "tg_bot.common.session_manager",
            SESSION_MANAGER=object(),
        ),
        "tg_bot.storage": storage,
        "tg_bot.storage.schema": _make_module(
            "tg_bot.storage.schema",
            init_db=object(),
        ),
        "tg_bot.storage.tables.offline": storage_offline,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.login": _make_module(
            "tg_bot.features.cloud115.login",
            start_qrcode_login=object(),
            poll_qrcode_status=object(),
            exchange_qrcode_for_cookie=object(),
        ),
        "tg_bot.features.cloud115.offline_submit": _make_module(
            "tg_bot.features.cloud115.offline_submit",
            _extract_title_from_resp=object(),
            handle_cloud115_offline=object(),
        ),
        "tg_bot.features.cloud115.offline_submit_resp": _make_module(
            "tg_bot.features.cloud115.offline_submit_resp",
            extract_title_from_resp=object(),
        ),
        "tg_bot.features.cloud115.offline_submit_usecase": _make_module(
            "tg_bot.features.cloud115.offline_submit_usecase",
            handle_cloud115_offline=object(),
        ),
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.templates": _make_module(
            "tg_bot.features.cloud115.templates",
            _COPY_CB_PREFIX=object(),
            _copy_link_kb=object(),
            _render_magnet_receipt_card=object(),
        ),
    }


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_cloud115_service_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    service = _make_service_module()
    modules: dict[str, ModuleType] = {}
    modules.update(_build_package_modules(service))
    modules.update(_build_core_and_integration_modules())
    modules.update(_build_ports_and_settings_modules())
    modules.update(_build_tg_bot_modules())
    _install_modules(monkeypatch, modules)
    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    return service, modules


def test_cloud115_service_compat_facade_follows_live_exports(monkeypatch) -> None:
    service, modules = _load_cloud115_service_with_fake_modules(monkeypatch)

    new_cb_prefix = SimpleNamespace(
        C115_QR=object(),
        C115_QRSEL=object(),
        C115_DIR=object(),
        C115_OFFDIR=object(),
        C115_DUP=object(),
        C115_COPY=object(),
        C115_FILE=object(),
    )
    stale_copy = object()
    new_client = object()
    new_get_settings = object()
    new_tg_send_message = object()
    new_session_manager = object()
    new_init_db = object()
    new_get_pending_offline_dup = object()
    new_start_qrcode_login = object()
    new_poll_qrcode_status = object()
    new_exchange_qrcode_for_cookie = object()
    new_qr_sessions = {"uid-live": {"ts": 123}}
    new_offline_key = object()
    new_extract_title = object()
    new_offline_handler = object()

    modules["tg_bot.callbacks.prefixes"].CBPrefix = new_cb_prefix
    modules["tg_bot.features.cloud115.templates"]._COPY_CB_PREFIX = stale_copy
    modules["integrations.cloud115.client"].Cloud115Client = new_client
    modules["ports.settings_provider"].get_settings = new_get_settings
    modules["ports.tg_bot_api"].tg_send_message = new_tg_send_message
    modules["tg_bot.common.session_manager"].SESSION_MANAGER = new_session_manager
    modules["tg_bot.storage.schema"].init_db = new_init_db
    modules["tg_bot.storage.tables.offline"].get_pending_offline_dup = new_get_pending_offline_dup
    modules["integrations.cloud115.qrcode"].QR_SESSIONS = new_qr_sessions
    modules["integrations.cloud115.qrcode"].start_qrcode_login = object()
    modules["integrations.cloud115.qrcode"].poll_qrcode_status = object()
    modules["integrations.cloud115.qrcode"].exchange_qrcode_for_cookie = object()
    modules["tg_bot.features.cloud115.login"].start_qrcode_login = new_start_qrcode_login
    modules["tg_bot.features.cloud115.login"].poll_qrcode_status = new_poll_qrcode_status
    modules["tg_bot.features.cloud115.login"].exchange_qrcode_for_cookie = new_exchange_qrcode_for_cookie
    modules["tg_bot.features.cloud115.extract"]._offline_key = new_offline_key
    modules["tg_bot.features.cloud115.offline_submit_resp"].extract_title_from_resp = new_extract_title
    modules["tg_bot.features.cloud115.offline_submit_usecase"].handle_cloud115_offline = new_offline_handler

    assert service.CBPrefix is new_cb_prefix
    assert service._QR_CB_PREFIX is new_cb_prefix.C115_QR
    assert service.QR_CB_PREFIX is new_cb_prefix.C115_QR
    assert service._QRSEL_CB_PREFIX is new_cb_prefix.C115_QRSEL
    assert service.QRSEL_CB_PREFIX is new_cb_prefix.C115_QRSEL
    assert service._DIR_CB_PREFIX is new_cb_prefix.C115_DIR
    assert service.DIR_CB_PREFIX is new_cb_prefix.C115_DIR
    assert service._OFFDIR_CB_PREFIX is new_cb_prefix.C115_OFFDIR
    assert service.OFFDIR_CB_PREFIX is new_cb_prefix.C115_OFFDIR
    assert service._DUP_CB_PREFIX is new_cb_prefix.C115_DUP
    assert service.DUP_CB_PREFIX is new_cb_prefix.C115_DUP
    assert service._COPY_CB_PREFIX is new_cb_prefix.C115_COPY
    assert service.COPY_CB_PREFIX is new_cb_prefix.C115_COPY
    assert service._COPY_CB_PREFIX is not stale_copy
    assert service.COPY_CB_PREFIX is not stale_copy
    assert service.Cloud115Client is new_client
    assert service.get_settings is new_get_settings
    assert service.tg_send_message is new_tg_send_message
    assert service.SESSION_MANAGER is new_session_manager
    assert service.init_db is new_init_db
    assert service.get_pending_offline_dup is new_get_pending_offline_dup
    assert service.QR_SESSIONS is new_qr_sessions
    assert service.poll_qrcode_status is new_poll_qrcode_status
    assert service.exchange_qrcode_for_cookie is new_exchange_qrcode_for_cookie
    assert service._start_qrcode_login is new_start_qrcode_login
    assert service._offline_key is new_offline_key
    assert service._extract_title_from_resp is new_extract_title
    assert service.handle_cloud115_offline is new_offline_handler


def test_cloud115_service_source_does_not_keep_static_compat_re_exports() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in source
    assert "from tg_bot.storage import (" not in source
    assert "from ports.tg_bot_api import (" not in source
    assert "from integrations.cloud115.client import Cloud115Client" not in source
    assert "from integrations.cloud115.qrcode import (" not in source
    assert "from tg_bot.common.patterns import ED2K_RE, MAGNET_RE, SHARE_RE, URL_RE" not in source
    assert "QR_CB_PREFIX = _QR_CB_PREFIX" not in source
    assert "COPY_CB_PREFIX = _COPY_CB_PREFIX" not in source
    assert '"COPY_CB_PREFIX": (".templates", "_COPY_CB_PREFIX")' not in source
    assert '"_COPY_CB_PREFIX": (".templates", "_COPY_CB_PREFIX")' not in source
    assert '"handle_cloud115_offline": (".offline_submit", "handle_cloud115_offline")' not in source
    assert '"_extract_title_from_resp": (".offline_submit", "_extract_title_from_resp")' not in source
    assert '"poll_qrcode_status": (".login", "poll_qrcode_status")' in source
    assert '"exchange_qrcode_for_cookie": (".login", "exchange_qrcode_for_cookie")' in source
    assert '"_start_qrcode_login": (".login", "start_qrcode_login")' in source
    assert '"poll_qrcode_status": ("integrations.cloud115.qrcode", "poll_qrcode_status")' not in source
    assert '"exchange_qrcode_for_cookie": ("integrations.cloud115.qrcode", "exchange_qrcode_for_cookie")' not in source
    assert '"_start_qrcode_login": ("integrations.cloud115.qrcode", "start_qrcode_login")' not in source
