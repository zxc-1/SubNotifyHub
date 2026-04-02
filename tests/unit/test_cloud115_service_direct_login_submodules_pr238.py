from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _load_cloud115_service_with_stale_qrcode_funcs(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    core_pkg = _make_package("core")
    integrations_pkg = _make_package("integrations")
    integrations_cloud115_pkg = _make_package("integrations.cloud115")
    ports_pkg = _make_package("ports")
    settings_pkg = _make_package("settings")
    tg_bot_pkg = _make_package("tg_bot")
    tg_bot_common_pkg = _make_package("tg_bot.common")
    tg_bot_features_pkg = _make_package("tg_bot.features")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    tg_bot_storage_pkg = _make_package("tg_bot.storage")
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
    cloud115_qrcode.QR_SESSIONS = {"uid-live": {"ts": 123}}
    cloud115_qrcode.exchange_qrcode_for_cookie = "stale-exchange"
    cloud115_qrcode.poll_qrcode_status = "stale-poll"
    cloud115_qrcode.start_qrcode_login = "stale-start"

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
        C115_COPY="115copy:",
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

    live_login = ModuleType("tg_bot.features.cloud115.login")
    live_login.start_qrcode_login = "live-start"
    live_login.poll_qrcode_status = "live-poll"
    live_login.exchange_qrcode_for_cookie = "live-exchange"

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
        "tg_bot.storage": tg_bot_storage_pkg,
        "tg_bot.storage.schema": storage_schema,
        "tg_bot.storage.tables": tg_bot_storage_tables_pkg,
        "tg_bot.storage.tables.offline": storage_offline,
        "tg_bot.features": tg_bot_features_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.login": live_login,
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
    return service, {
        "qrcode_module": cloud115_qrcode,
        "login_module": live_login,
    }


def test_cloud115_service_uses_direct_live_login_submodule_exports(monkeypatch) -> None:
    service, deps = _load_cloud115_service_with_stale_qrcode_funcs(monkeypatch)

    assert service.poll_qrcode_status == deps["login_module"].poll_qrcode_status
    assert service.poll_qrcode_status != deps["qrcode_module"].poll_qrcode_status
    assert service.exchange_qrcode_for_cookie == deps["login_module"].exchange_qrcode_for_cookie
    assert service.exchange_qrcode_for_cookie != deps["qrcode_module"].exchange_qrcode_for_cookie
    assert service._start_qrcode_login == deps["login_module"].start_qrcode_login
    assert service._start_qrcode_login != deps["qrcode_module"].start_qrcode_login
    assert service.QR_SESSIONS == deps["qrcode_module"].QR_SESSIONS


def test_cloud115_service_source_uses_direct_login_submodule_truth_source() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert '"poll_qrcode_status": (".login", "poll_qrcode_status")' in source
    assert '"exchange_qrcode_for_cookie": (".login", "exchange_qrcode_for_cookie")' in source
    assert '"_start_qrcode_login": (".login", "start_qrcode_login")' in source
    assert '"poll_qrcode_status": ("integrations.cloud115.qrcode", "poll_qrcode_status")' not in source
    assert '"exchange_qrcode_for_cookie": ("integrations.cloud115.qrcode", "exchange_qrcode_for_cookie")' not in source
    assert '"_start_qrcode_login": ("integrations.cloud115.qrcode", "start_qrcode_login")' not in source
