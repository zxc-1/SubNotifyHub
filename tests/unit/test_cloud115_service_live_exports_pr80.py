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
                C115_COPY="115copy:",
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


def test_cloud115_service_compat_facade_uses_explicit_canonical_exports(monkeypatch) -> None:
    service, modules = _load_cloud115_service_with_fake_modules(monkeypatch)

    assert service.CBPrefix is modules["tg_bot.callbacks.prefixes"].CBPrefix
    assert service._QR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR
    assert service.QR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QR
    assert service._QRSEL_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QRSEL
    assert service.QRSEL_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_QRSEL
    assert service._DIR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_DIR
    assert service.DIR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_DIR
    assert service._OFFDIR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_OFFDIR
    assert service.OFFDIR_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_OFFDIR
    assert service._DUP_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_DUP
    assert service.DUP_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_DUP
    assert service._COPY_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_COPY
    assert service.COPY_CB_PREFIX == modules["tg_bot.callbacks.prefixes"].CBPrefix.C115_COPY
    assert service.Cloud115Client is modules["integrations.cloud115.client"].Cloud115Client
    assert service.get_settings is modules["ports.settings_provider"].get_settings
    assert service.tg_send_message is modules["ports.tg_bot_api"].tg_send_message
    assert service.SESSION_MANAGER is modules["tg_bot.common.session_manager"].SESSION_MANAGER
    assert service.init_db is modules["tg_bot.storage.schema"].init_db
    assert service.get_pending_offline_dup is modules["tg_bot.storage.tables.offline"].get_pending_offline_dup
    assert service.QR_SESSIONS is modules["integrations.cloud115.qrcode"].QR_SESSIONS
    assert service.poll_qrcode_status is modules["tg_bot.features.cloud115.login"].poll_qrcode_status
    assert service.exchange_qrcode_for_cookie is modules["tg_bot.features.cloud115.login"].exchange_qrcode_for_cookie
    assert service._start_qrcode_login is modules["tg_bot.features.cloud115.login"].start_qrcode_login
    assert service._offline_key is modules["tg_bot.features.cloud115.extract"]._offline_key
    assert service._extract_title_from_resp is modules["tg_bot.features.cloud115.offline_submit_resp"].extract_title_from_resp
    assert service.handle_cloud115_offline is modules["tg_bot.features.cloud115.offline_submit_usecase"].handle_cloud115_offline


def test_cloud115_service_source_does_not_keep_static_compat_re_exports() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import (" not in source
    assert '"COPY_CB_PREFIX": (".templates", "_COPY_CB_PREFIX")' not in source
    assert '"_COPY_CB_PREFIX": (".templates", "_COPY_CB_PREFIX")' not in source
    assert '"handle_cloud115_offline": (".offline_submit", "handle_cloud115_offline")' not in source
    assert '"_extract_title_from_resp": (".offline_submit", "_extract_title_from_resp")' not in source
    assert "from tg_bot.features.cloud115.login import (" in source
    assert '"poll_qrcode_status": ("integrations.cloud115.qrcode", "poll_qrcode_status")' not in source
    assert '"exchange_qrcode_for_cookie": ("integrations.cloud115.qrcode", "exchange_qrcode_for_cookie")' not in source
    assert '"_start_qrcode_login": ("integrations.cloud115.qrcode", "start_qrcode_login")' not in source
