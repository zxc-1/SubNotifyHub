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
OFFLINE_STORAGE_EXPORTS = [
    "cleanup_pending_offline_dup",
    "create_pending_offline_dup",
    "delete_pending_offline_dup",
    "get_pending_offline_dup",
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
        "tg_bot.storage": _make_package("tg_bot.storage"),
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
            QR_SESSIONS={"uid-live": {"ts": 123}},
            exchange_qrcode_for_cookie="stale-exchange",
            poll_qrcode_status="stale-poll",
            start_qrcode_login="stale-start",
        ),
        "integrations.cloud115.runtime_config": _make_module(
            "integrations.cloud115.runtime_config",
            configure_cloud115_runtime=lambda **_kwargs: None,
        ),
    }


def _build_ports_and_settings_modules() -> dict[str, ModuleType]:
    return {
        "ports.settings_provider": _make_module(
            "ports.settings_provider",
            get_settings=object(),
        ),
        "ports.tg_bot_api": _assign_object_exports(
            ModuleType("ports.tg_bot_api"),
            TG_BOT_API_EXPORTS,
        ),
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


def _build_tg_bot_modules() -> dict[str, ModuleType]:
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
        "tg_bot.storage.schema": _make_module(
            "tg_bot.storage.schema",
            init_db=object(),
        ),
        "tg_bot.storage.tables.offline": _assign_object_exports(
            ModuleType("tg_bot.storage.tables.offline"),
            OFFLINE_STORAGE_EXPORTS,
        ),
        "tg_bot.features.cloud115.extract": _assign_object_exports(
            ModuleType("tg_bot.features.cloud115.extract"),
            EXTRACT_EXPORTS,
        ),
        "tg_bot.features.cloud115.login": _make_module(
            "tg_bot.features.cloud115.login",
            start_qrcode_login="live-start",
            poll_qrcode_status="live-poll",
            exchange_qrcode_for_cookie="live-exchange",
        ),
        "tg_bot.features.cloud115.offline_submit_resp": _make_module(
            "tg_bot.features.cloud115.offline_submit_resp",
            extract_title_from_resp=object(),
        ),
        "tg_bot.features.cloud115.offline_submit_usecase": _make_module(
            "tg_bot.features.cloud115.offline_submit_usecase",
            handle_cloud115_offline=object(),
        ),
        "tg_bot.features.cloud115.persistence": _assign_object_exports(
            ModuleType("tg_bot.features.cloud115.persistence"),
            PERSISTENCE_EXPORTS,
        ),
        "tg_bot.features.cloud115.templates": _make_module(
            "tg_bot.features.cloud115.templates",
            _copy_link_kb=object(),
            _render_magnet_receipt_card=object(),
        ),
    }


def _install_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_cloud115_service_with_stale_qrcode_funcs(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    service = _make_service_module()
    modules: dict[str, ModuleType] = {}
    modules.update(_build_package_modules(service))
    modules.update(_build_core_and_integration_modules())
    modules.update(_build_ports_and_settings_modules())
    modules.update(_build_tg_bot_modules())
    _install_modules(monkeypatch, modules)

    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    return service, {
        "qrcode_module": modules["integrations.cloud115.qrcode"],
        "login_module": modules["tg_bot.features.cloud115.login"],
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
