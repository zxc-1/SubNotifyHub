from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_cloud115_service_with_live_storage_submodules(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    ports_pkg = _make_package("ports")
    settings_pkg = _make_package("settings")
    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    stale_storage = _make_package("tg_bot.storage")
    tg_bot_storage_tables_pkg = _make_package("tg_bot.storage.tables")

    service = ModuleType("tg_bot.features.cloud115.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.cloud115"

    core_logging = ModuleType("core.logging")
    core_logging.get_biz_logger = lambda name: {"logger": name}
    core_logging.log_ok = object()
    core_logging.log_run = object()

    cloud115_client = ModuleType("integrations.cloud115.client")
    cloud115_client.Cloud115Client = object()

    cloud115_qrcode = ModuleType("integrations.cloud115.qrcode")
    cloud115_qrcode.QR_SESSIONS = object()
    cloud115_qrcode.exchange_qrcode_for_cookie = object()
    cloud115_qrcode.poll_qrcode_status = object()
    cloud115_qrcode.start_qrcode_login = object()

    runtime_config = ModuleType("integrations.cloud115.runtime_config")
    runtime_config.configure_cloud115_runtime = lambda **_kwargs: None

    settings_provider = ModuleType("ports.settings_provider")
    settings_provider.get_settings = object()

    tg_bot_api = ModuleType("ports.tg_bot_api")
    for name in [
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
    ]:
        setattr(tg_bot_api, name, object())

    retries = ModuleType("settings.retries")
    retries.RetryCategory = SimpleNamespace(EXTERNAL_SERVICE="external")
    retries.get_retry_config = lambda _category: SimpleNamespace(max_retries=3, backoff=0.5)

    runtime = ModuleType("settings.runtime")
    runtime.reload_settings = object()

    timeouts = ModuleType("settings.timeouts")
    timeouts.TimeoutCategory = SimpleNamespace(CLOUD115_API="cloud115", HTTP_DEFAULT="http_default")
    timeouts.get_timeout = lambda _category: 12.0

    urls = ModuleType("settings.urls")
    urls.URLCategory = SimpleNamespace(
        CLOUD115_QRCODE="cloud115_qrcode",
        CLOUD115_PASSPORT="cloud115_passport",
        CLOUD115_REFERER="cloud115_referer",
    )
    urls.get_url = lambda category: f"https://example.invalid/{category}"

    callbacks_prefixes = ModuleType("tg_bot.callbacks.prefixes")
    callbacks_prefixes.CBPrefix = SimpleNamespace(
        C115_QR="115qr:",
        C115_QRSEL="115qrsel:",
        C115_DIR="115dir:",
        C115_OFFDIR="115offdir:",
        C115_DUP="115dup:",
        C115_FILE="115file:",
    )

    menu = ModuleType("tg_bot.common.menu")
    menu._send_lixian_menu = object()

    outmsg = ModuleType("tg_bot.common.outmsg")
    outmsg.TgOutMessage = type("FakeTgOutMessage", (), {})

    patterns = ModuleType("tg_bot.common.patterns")
    patterns.ED2K_RE = object()
    patterns.MAGNET_RE = object()
    patterns.SHARE_RE = object()
    patterns.URL_RE = object()

    session_manager = ModuleType("tg_bot.common.session_manager")
    session_manager.SESSION_MANAGER = object()

    stale_storage.init_db = object()
    stale_storage.offline_dedup_filter_new = object()
    stale_storage.offline_dedup_purge = object()
    stale_storage.offline_seen_bump = object()
    stale_storage.cleanup_pending_offline_dup = object()
    stale_storage.create_pending_offline_dup = object()
    stale_storage.get_pending_offline_dup = object()
    stale_storage.delete_pending_offline_dup = object()

    storage_schema = ModuleType("tg_bot.storage.schema")
    storage_schema.init_db = object()

    storage_offline = ModuleType("tg_bot.storage.tables.offline")
    storage_offline.offline_dedup_filter_new = object()
    storage_offline.offline_dedup_purge = object()
    storage_offline.offline_seen_bump = object()
    storage_offline.cleanup_pending_offline_dup = object()
    storage_offline.create_pending_offline_dup = object()
    storage_offline.get_pending_offline_dup = object()
    storage_offline.delete_pending_offline_dup = object()

    extract = ModuleType("tg_bot.features.cloud115.extract")
    for name in [
        "_extract_task_hint_from_resp",
        "_magnet_min_url",
        "_offline_key",
        "_offline_title_and_brief",
    ]:
        setattr(extract, name, object())

    login = ModuleType("tg_bot.features.cloud115.login")
    login.start_qrcode_login = object()

    offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    offline_submit._extract_title_from_resp = object()
    offline_submit.handle_cloud115_offline = object()

    persistence = ModuleType("tg_bot.features.cloud115.persistence")
    for name in [
        "_cloud115_resolve_wp_path_id",
        "_current_dir_label",
        "_persist_cloud115_cookie",
        "_persist_cloud115_dir",
        "_persist_env_local",
        "_pick_dir_wp_path_id",
        "persist_cloud115_cookie_async",
        "persist_cloud115_dir_async",
    ]:
        setattr(persistence, name, object())

    templates = ModuleType("tg_bot.features.cloud115.templates")
    templates._COPY_CB_PREFIX = object()
    templates._copy_link_kb = object()
    templates._render_magnet_receipt_card = object()

    modules = {
        "core": core_pkg,
        "core.logging": core_logging,
        "integrations": integrations_pkg,
        "integrations.cloud115": integrations_cloud115_pkg,
        "integrations.cloud115.client": cloud115_client,
        "integrations.cloud115.qrcode": cloud115_qrcode,
        "integrations.cloud115.runtime_config": runtime_config,
        "ports": ports_pkg,
        "ports.settings_provider": settings_provider,
        "ports.tg_bot_api": tg_bot_api,
        "settings": settings_pkg,
        "settings.retries": retries,
        "settings.runtime": runtime,
        "settings.timeouts": timeouts,
        "settings.urls": urls,
        "tg_bot": tg_bot_pkg,
        "tg_bot.callbacks.prefixes": callbacks_prefixes,
        "tg_bot.common": tg_bot_common_pkg,
        "tg_bot.common.menu": menu,
        "tg_bot.common.outmsg": outmsg,
        "tg_bot.common.patterns": patterns,
        "tg_bot.common.session_manager": session_manager,
        "tg_bot.storage": stale_storage,
        "tg_bot.storage.schema": storage_schema,
        "tg_bot.storage.tables": tg_bot_storage_tables_pkg,
        "tg_bot.storage.tables.offline": storage_offline,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.login": login,
        "tg_bot.features.cloud115.offline_submit": offline_submit,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.templates": templates,
        "tg_bot.features.cloud115.service": service,
    }

    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    return service, {
        "stale_storage": stale_storage,
        "storage_schema": storage_schema,
        "storage_offline": storage_offline,
    }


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
