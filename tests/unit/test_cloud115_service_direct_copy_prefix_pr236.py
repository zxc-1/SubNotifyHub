from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/cloud115/service.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def _make_module(name: str, **attrs: object) -> ModuleType:
    module = ModuleType(name)
    for attr_name, attr_value in attrs.items():
        setattr(module, attr_name, attr_value)
    return module


def _assign_object_attrs(module: ModuleType, *names: str) -> ModuleType:
    for name in names:
        setattr(module, name, object())
    return module


def _build_package_modules() -> dict[str, ModuleType]:
    package_names = (
        "core",
        "integrations",
        "integrations.cloud115",
        "ports",
        "settings",
        "tg_bot",
        "tg_bot.common",
        "tg_bot.features",
        "tg_bot.features.cloud115",
        "tg_bot.storage",
        "tg_bot.storage.tables",
    )
    return {name: _make_package(name) for name in package_names}


def _build_service_module() -> ModuleType:
    service = ModuleType("tg_bot.features.cloud115.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.cloud115"
    return service


def _build_core_modules() -> dict[str, ModuleType]:
    return {
        "core.logging": _make_module(
            "core.logging",
            get_biz_logger=lambda name: {"logger": name},
            log_ok=object(),
            log_run=object(),
        )
    }


def _build_integration_modules() -> dict[str, ModuleType]:
    return {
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
    tg_bot_api = _assign_object_attrs(
        _make_module("ports.tg_bot_api"),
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


def _build_common_modules() -> dict[str, ModuleType]:
    return {
        "tg_bot.callbacks.prefixes": _make_module(
            "tg_bot.callbacks.prefixes",
            CBPrefix=SimpleNamespace(
                C115_QR="115qr:",
                C115_QRSEL="115qrsel:",
                C115_DIR="115dir:",
                C115_OFFDIR="115offdir:",
                C115_DUP="115dup:",
                C115_COPY="live-copy:",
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
    }


def _build_storage_modules() -> dict[str, ModuleType]:
    storage_offline = _assign_object_attrs(
        _make_module("tg_bot.storage.tables.offline"),
        "cleanup_pending_offline_dup",
        "create_pending_offline_dup",
        "delete_pending_offline_dup",
        "get_pending_offline_dup",
        "offline_dedup_filter_new",
        "offline_dedup_purge",
        "offline_seen_bump",
    )
    return {
        "tg_bot.storage.schema": _make_module(
            "tg_bot.storage.schema",
            init_db=object(),
        ),
        "tg_bot.storage.tables.offline": storage_offline,
    }


def _build_cloud115_feature_modules() -> dict[str, ModuleType]:
    extract = _assign_object_attrs(
        _make_module("tg_bot.features.cloud115.extract"),
        "_extract_task_hint_from_resp",
        "_magnet_min_url",
        "_offline_key",
        "_offline_title_and_brief",
    )
    persistence = _assign_object_attrs(
        _make_module("tg_bot.features.cloud115.persistence"),
        "_cloud115_resolve_wp_path_id",
        "_current_dir_label",
        "_persist_cloud115_cookie",
        "_persist_cloud115_dir",
        "_persist_env_local",
        "_pick_dir_wp_path_id",
        "persist_cloud115_cookie_async",
        "persist_cloud115_dir_async",
    )
    return {
        "tg_bot.features.cloud115.extract": extract,
        "tg_bot.features.cloud115.login": _make_module(
            "tg_bot.features.cloud115.login",
            exchange_qrcode_for_cookie=object(),
            poll_qrcode_status=object(),
            start_qrcode_login=object(),
        ),
        "tg_bot.features.cloud115.offline_submit": _make_module(
            "tg_bot.features.cloud115.offline_submit",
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
            _COPY_CB_PREFIX="stale-copy:",
            _copy_link_kb=object(),
            _render_magnet_receipt_card=object(),
        ),
    }


def _register_modules(monkeypatch, modules: dict[str, ModuleType]) -> None:
    sys_modules = __import__("sys").modules
    for name, module in modules.items():
        monkeypatch.setitem(sys_modules, name, module)


def _load_cloud115_service_with_live_copy_prefix(monkeypatch) -> tuple[ModuleType, dict[str, object]]:
    service = _build_service_module()
    modules = _build_package_modules()
    modules.update(_build_core_modules())
    modules.update(_build_integration_modules())
    modules.update(_build_ports_and_settings_modules())
    modules.update(_build_common_modules())
    modules.update(_build_storage_modules())
    modules.update(_build_cloud115_feature_modules())
    modules["tg_bot.features.cloud115.service"] = service

    _register_modules(monkeypatch, modules)
    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    return service, {
        "prefixes_module": modules["tg_bot.callbacks.prefixes"],
        "templates_module": modules["tg_bot.features.cloud115.templates"],
    }


def test_cloud115_service_uses_direct_live_copy_prefix(monkeypatch) -> None:
    service, deps = _load_cloud115_service_with_live_copy_prefix(monkeypatch)
    prefixes_module = deps["prefixes_module"]
    templates_module = deps["templates_module"]

    prefixes_module.CBPrefix = SimpleNamespace(
        C115_QR="115qr-new:",
        C115_QRSEL="115qrsel-new:",
        C115_DIR="115dir-new:",
        C115_OFFDIR="115offdir-new:",
        C115_DUP="115dup-new:",
        C115_COPY="live-copy-new:",
    )
    templates_module._COPY_CB_PREFIX = "stale-copy-new:"

    assert service._COPY_CB_PREFIX == "live-copy-new:"
    assert service.COPY_CB_PREFIX == "live-copy-new:"
    assert service._COPY_CB_PREFIX != templates_module._COPY_CB_PREFIX
    assert service.COPY_CB_PREFIX != templates_module._COPY_CB_PREFIX


def test_cloud115_service_source_uses_direct_copy_prefix_truth_source() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert '"COPY_CB_PREFIX": (".templates", "_COPY_CB_PREFIX")' not in source
    assert '"_COPY_CB_PREFIX": (".templates", "_COPY_CB_PREFIX")' not in source
