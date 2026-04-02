from __future__ import annotations

from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SERVICE_PATH = ROOT / "tg_bot/features/share/service.py"


def _load_share_service_with_fake_signature_module(monkeypatch) -> tuple[ModuleType, ModuleType]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    share_pkg = ModuleType("tg_bot.features.share")
    share_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    tables_pkg = ModuleType("tg_bot.storage.tables")
    tables_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    domain_pkg = ModuleType("domain")
    domain_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: object()

    share_url_module = ModuleType("domain.share115.url")
    share_url_module.parse_share_url = object()

    fingerprint_module = ModuleType("domain.tmdb_match.fingerprint")
    fingerprint_module.make_series_fingerprints = object()
    fingerprint_module.make_title_fingerprint = object()

    auth_module = ModuleType("forward_bridge.auth")
    auth_module.have_token = object()

    subscriptions_module = ModuleType("forward_bridge.subscriptions")
    subscriptions_module.build_subscribe_payload = object()

    subscriptions_tasks_module = ModuleType("forward_bridge.subscriptions_tasks")
    subscriptions_tasks_module.create_mediahelp_sub_task = object()

    share115_client_module = ModuleType("integrations.share115.share115_client")
    share115_client_module.Share115Client = object()

    share115_resolve_module = ModuleType("integrations.share115.share115_resolve")
    share115_resolve_module.resolve_best_video_for_share = object()

    tmdb_client_module = ModuleType("integrations.tmdb_match.client")
    tmdb_client_module.fetch_tmdb_detail = object()

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = object()

    tg_bot_api_module = ModuleType("ports.tg_bot_api")
    tg_bot_api_module.tg_answer_callback = object()
    tg_bot_api_module.tg_clear_keyboard = object()
    tg_bot_api_module.tg_edit_message_kb = object()
    tg_bot_api_module.tg_send_message = object()
    tg_bot_api_module.tg_send_message_ret = object()

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = object()

    pick_ui_module = ModuleType("tg_bot.common.pick_ui")
    pick_ui_module.CB_PREFIX = "sharepick:"
    pick_ui_module.build_pick_keyboard = object()
    pick_ui_module.format_candidate_line = object()

    schema_module = ModuleType("tg_bot.storage.schema")
    schema_module.init_db = object()

    pending_choice_module = ModuleType("tg_bot.storage.tables.pending_choice")
    pending_choice_module.delete_pending_choice = object()
    pending_choice_module.get_pending_choice = object()

    share_map_module = ModuleType("tg_bot.storage.tables.share_map")
    share_map_module.delete_mapping = object()
    share_map_module.get_mapping = object()
    share_map_module.upsert_mapping = object()

    title_series_module = ModuleType("tg_bot.storage.tables.title_series")
    title_series_module.upsert_series_mapping = object()
    title_series_module.upsert_title_mapping = object()

    share_format_module = ModuleType("tg_bot.features.share.share_format")
    share_format_module._to_int = object()

    share_signatures_module = ModuleType("tg_bot.features.share.share_signatures")
    share_signatures_module.compute_share_file_sig_v2 = lambda *args, **kwargs: ("sig-v1", args, kwargs)

    service = ModuleType("tg_bot.features.share.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.share"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share", share_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.storage", storage_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables", tables_pkg)
    monkeypatch.setitem(sys_modules, "core", core_pkg)
    monkeypatch.setitem(sys_modules, "domain", domain_pkg)
    monkeypatch.setitem(sys_modules, "forward_bridge", forward_bridge_pkg)
    monkeypatch.setitem(sys_modules, "integrations", integrations_pkg)
    monkeypatch.setitem(sys_modules, "ports", ports_pkg)
    monkeypatch.setitem(sys_modules, "core.logging", logging_module)
    monkeypatch.setitem(sys_modules, "domain.share115.url", share_url_module)
    monkeypatch.setitem(sys_modules, "domain.tmdb_match.fingerprint", fingerprint_module)
    monkeypatch.setitem(sys_modules, "forward_bridge.auth", auth_module)
    monkeypatch.setitem(sys_modules, "forward_bridge.subscriptions", subscriptions_module)
    monkeypatch.setitem(sys_modules, "forward_bridge.subscriptions_tasks", subscriptions_tasks_module)
    monkeypatch.setitem(sys_modules, "integrations.share115.share115_client", share115_client_module)
    monkeypatch.setitem(sys_modules, "integrations.share115.share115_resolve", share115_resolve_module)
    monkeypatch.setitem(sys_modules, "integrations.tmdb_match.client", tmdb_client_module)
    monkeypatch.setitem(sys_modules, "ports.settings_provider", settings_provider_module)
    monkeypatch.setitem(sys_modules, "ports.tg_bot_api", tg_bot_api_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.outmsg", outmsg_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.pick_ui", pick_ui_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.schema", schema_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables.pending_choice", pending_choice_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables.share_map", share_map_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage.tables.title_series", title_series_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_format", share_format_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.share_signatures", share_signatures_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.share.service", service)

    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)
    return service, share_signatures_module


def test_share_service_compute_share_file_sig_uses_live_signature_module(monkeypatch) -> None:
    service, share_signatures = _load_share_service_with_fake_signature_module(monkeypatch)

    share_signatures.compute_share_file_sig_v2 = lambda *args, **kwargs: ("sig-v2", args, kwargs)

    assert service.compute_share_file_sig("a", season=1) == (
        "sig-v2",
        ("a",),
        {"season": 1},
    )


def test_share_service_source_does_not_keep_static_signature_alias() -> None:
    source = SERVICE_PATH.read_text(encoding="utf-8")

    assert "from .share_signatures import compute_share_file_sig_v2 as compute_share_file_sig" not in source
    assert "from . import share_signatures" not in source
    assert "_share_signatures_module()" in source
