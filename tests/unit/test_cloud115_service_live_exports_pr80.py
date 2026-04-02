from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


def _load_cloud115_service_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_cloud115_pkg = ModuleType("integrations.cloud115")
    integrations_cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_common_pkg = ModuleType("tg_bot.common")
    tg_bot_common_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_pkg = ModuleType("tg_bot.storage")
    tg_bot_storage_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    tg_bot_storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    tg_bot_features_pkg = ModuleType("tg_bot.features")
    tg_bot_features_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]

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
    runtime_config.calls: list[dict[str, object]] = []

    def _configure_cloud115_runtime(**kwargs):
        runtime_config.calls.append(kwargs)

    runtime_config.configure_cloud115_runtime = _configure_cloud115_runtime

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
    retries.get_retry_config = lambda category: SimpleNamespace(max_retries=3, backoff=0.5)

    runtime = ModuleType("settings.runtime")
    runtime.reload_settings = object()

    timeouts = ModuleType("settings.timeouts")
    timeouts.TimeoutCategory = SimpleNamespace(CLOUD115_API="cloud115", HTTP_DEFAULT="http_default")
    timeouts.get_timeout = lambda category: 12.0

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

    storage = ModuleType("tg_bot.storage")
    storage.__path__ = []  # type: ignore[attr-defined]
    for name in [
        "cleanup_pending_offline_dup",
        "create_pending_offline_dup",
        "delete_pending_offline_dup",
        "get_pending_offline_dup",
        "init_db",
        "offline_dedup_filter_new",
        "offline_dedup_purge",
        "offline_seen_bump",
    ]:
        setattr(storage, name, object())

    storage_schema = ModuleType("tg_bot.storage.schema")
    storage_schema.init_db = object()

    storage_offline = ModuleType("tg_bot.storage.tables.offline")
    for name in [
        "cleanup_pending_offline_dup",
        "create_pending_offline_dup",
        "delete_pending_offline_dup",
        "get_pending_offline_dup",
        "offline_dedup_filter_new",
        "offline_dedup_purge",
        "offline_seen_bump",
    ]:
        setattr(storage_offline, name, object())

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
    login.poll_qrcode_status = object()
    login.exchange_qrcode_for_cookie = object()

    offline_submit = ModuleType("tg_bot.features.cloud115.offline_submit")
    offline_submit._extract_title_from_resp = object()
    offline_submit.handle_cloud115_offline = object()

    offline_submit_resp = ModuleType("tg_bot.features.cloud115.offline_submit_resp")
    offline_submit_resp.extract_title_from_resp = object()

    offline_submit_usecase = ModuleType("tg_bot.features.cloud115.offline_submit_usecase")
    offline_submit_usecase.handle_cloud115_offline = object()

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
        "tg_bot.storage": storage,
        "tg_bot.storage.schema": storage_schema,
        "tg_bot.storage.tables": tg_bot_storage_tables_pkg,
        "tg_bot.storage.tables.offline": storage_offline,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.login": login,
        "tg_bot.features.cloud115.offline_submit": offline_submit,
        "tg_bot.features.cloud115.offline_submit_resp": offline_submit_resp,
        "tg_bot.features.cloud115.offline_submit_usecase": offline_submit_usecase,
        "tg_bot.features.cloud115.persistence": persistence,
        "tg_bot.features.cloud115.templates": templates,
        "tg_bot.features.cloud115.service": service,
    }

    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)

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
