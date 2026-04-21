from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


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
STALE_STORAGE_EXPORTS = [
    "init_db",
    "offline_dedup_filter_new",
    "offline_dedup_purge",
    "offline_seen_bump",
    "cleanup_pending_offline_dup",
    "create_pending_offline_dup",
    "get_pending_offline_dup",
    "delete_pending_offline_dup",
]
STORAGE_OFFLINE_EXPORTS = STALE_STORAGE_EXPORTS[1:]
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


def _build_package_modules(service: ModuleType) -> dict[str, ModuleType]:
    return {
        "core": _make_package("core"),
        "integrations": _make_package("integrations"),
        "integrations.cloud115": _make_package("integrations.cloud115"),
        "ports": _make_package("ports"),
        "settings": _make_package("settings"),
        "tg_bot": _make_package("tg_bot"),
        "tg_bot.common": _make_package("tg_bot.common"),
        "tg_bot.features": _make_package("tg_bot.features"),
        "tg_bot.features.cloud115": _make_package("tg_bot.features.cloud115"),
        "tg_bot.storage.tables": _make_package("tg_bot.storage.tables"),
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
        "integrations.cloud115.runtime_config": _make_module(
            "integrations.cloud115.runtime_config",
            configure_cloud115_runtime=lambda **_kwargs: None,
        ),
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
            get_retry_config=lambda _category: SimpleNamespace(max_retries=3, backoff=0.5),
        ),
        "settings.runtime": _make_module(
            "settings.runtime",
            reload_settings=object(),
        ),
        "settings.timeouts": _make_module(
            "settings.timeouts",
            TimeoutCategory=SimpleNamespace(CLOUD115_API="cloud115", HTTP_DEFAULT="http_default"),
            get_timeout=lambda _category: 12.0,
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


def _build_tg_bot_modules() -> tuple[dict[str, ModuleType], dict[str, ModuleType]]:
    stale_storage = _assign_object_exports(_make_package("tg_bot.storage"), STALE_STORAGE_EXPORTS)
    storage_schema = _make_module("tg_bot.storage.schema", init_db=object())
    storage_offline = _assign_object_exports(
        ModuleType("tg_bot.storage.tables.offline"),
        STORAGE_OFFLINE_EXPORTS,
    )
    extract = _assign_object_exports(
        ModuleType("tg_bot.features.cloud115.extract"),
        EXTRACT_EXPORTS,
    )
    persistence = _assign_object_exports(
        ModuleType("tg_bot.features.cloud115.persistence"),
        PERSISTENCE_EXPORTS,
    )
    modules = {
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
        "tg_bot.storage": stale_storage,
        "tg_bot.storage.schema": storage_schema,
        "tg_bot.storage.tables.offline": storage_offline,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.login": _make_module(
            "tg_bot.features.cloud115.login",
            start_qrcode_login=object(),
        ),
        "tg_bot.features.cloud115.offline_submit": _make_module(
            "tg_bot.features.cloud115.offline_submit",
            _extract_title_from_resp=object(),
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
    deps = {
        "stale_storage": stale_storage,
        "storage_schema": storage_schema,
        "storage_offline": storage_offline,
    }
    return modules, deps


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_cloud115_service_with_live_storage_submodules(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    service = _make_service_module()
    modules: dict[str, ModuleType] = {}
    modules.update(_build_package_modules(service))
    modules.update(_build_core_and_integration_modules())
    modules.update(_build_ports_and_settings_modules())
    tg_bot_modules, deps = _build_tg_bot_modules()
    modules.update(tg_bot_modules)
    _install_modules(monkeypatch, modules)
    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    return service, deps


def test_cloud115_service_uses_direct_live_storage_submodules(monkeypatch) -> None:
    service, deps = _load_cloud115_service_with_live_storage_submodules(monkeypatch)
    stale_storage = deps["stale_storage"]
    storage_schema = deps["storage_schema"]
    storage_offline = deps["storage_offline"]

    assert service.init_db is storage_schema.init_db
    assert service.init_db is not stale_storage.init_db
    assert service.offline_dedup_filter_new is storage_offline.offline_dedup_filter_new
    assert service.offline_dedup_filter_new is not stale_storage.offline_dedup_filter_new
    assert service.offline_dedup_purge is storage_offline.offline_dedup_purge
    assert service.offline_dedup_purge is not stale_storage.offline_dedup_purge
    assert service.offline_seen_bump is storage_offline.offline_seen_bump
    assert service.offline_seen_bump is not stale_storage.offline_seen_bump
    assert service.cleanup_pending_offline_dup is storage_offline.cleanup_pending_offline_dup
    assert service.cleanup_pending_offline_dup is not stale_storage.cleanup_pending_offline_dup
    assert service.create_pending_offline_dup is storage_offline.create_pending_offline_dup
    assert service.create_pending_offline_dup is not stale_storage.create_pending_offline_dup
    assert service.get_pending_offline_dup is storage_offline.get_pending_offline_dup
    assert service.get_pending_offline_dup is not stale_storage.get_pending_offline_dup
    assert service.delete_pending_offline_dup is storage_offline.delete_pending_offline_dup
    assert service.delete_pending_offline_dup is not stale_storage.delete_pending_offline_dup


def test_cloud115_service_source_uses_direct_storage_submodules() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert '"init_db": ("tg_bot.storage.schema", "init_db")' in source
    assert '"offline_dedup_filter_new": ("tg_bot.storage.tables.offline", "offline_dedup_filter_new")' in source
    assert '"offline_dedup_purge": ("tg_bot.storage.tables.offline", "offline_dedup_purge")' in source
    assert '"offline_seen_bump": ("tg_bot.storage.tables.offline", "offline_seen_bump")' in source
    assert '"cleanup_pending_offline_dup": ("tg_bot.storage.tables.offline", "cleanup_pending_offline_dup")' in source
    assert '"create_pending_offline_dup": ("tg_bot.storage.tables.offline", "create_pending_offline_dup")' in source
    assert '"get_pending_offline_dup": ("tg_bot.storage.tables.offline", "get_pending_offline_dup")' in source
    assert '"delete_pending_offline_dup": ("tg_bot.storage.tables.offline", "delete_pending_offline_dup")' in source
    assert '"init_db": ("tg_bot.storage", "init_db")' not in source
    assert '"offline_dedup_filter_new": ("tg_bot.storage", "offline_dedup_filter_new")' not in source
