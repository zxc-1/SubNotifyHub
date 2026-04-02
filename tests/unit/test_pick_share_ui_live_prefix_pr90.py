from __future__ import annotations

from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
PICK_UI_PATH = ROOT / "tg_bot/common/pick_ui.py"
SHARE_UI_PATH = ROOT / "tg_bot/features/share/share_ui.py"
SHARE_SERVICE_PATH = ROOT / "tg_bot/features/share/service.py"


def _load_pick_ui_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(detail=lambda *args, **kwargs: None)

    urls_module = ModuleType("settings.urls")
    urls_module.get_tmdb_detail_url = lambda media_type, tmdb_id: f"https://tmdb.local/{media_type}/{tmdb_id}"

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(PICK="pick:")

    module = ModuleType("tg_bot.common.pick_ui")
    module.__file__ = str(PICK_UI_PATH)
    module.__package__ = "tg_bot.common"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "settings": settings_pkg,
        "core": core_pkg,
        "core.logging": logging_module,
        "settings.urls": urls_module,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.common.pick_ui": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(PICK_UI_PATH.read_text(encoding="utf-8"), str(PICK_UI_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def _load_share_ui_with_fake_prefix_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    share_pkg = ModuleType("tg_bot.features.share")
    share_pkg.__path__ = []  # type: ignore[attr-defined]
    callbacks_pkg = ModuleType("tg_bot.callbacks")
    callbacks_pkg.__path__ = []  # type: ignore[attr-defined]

    prefixes_module = ModuleType("tg_bot.callbacks.prefixes")
    prefixes_module.CBPrefix = SimpleNamespace(PICK="pick:")

    module = ModuleType("tg_bot.features.share.share_ui")
    module.__file__ = str(SHARE_UI_PATH)
    module.__package__ = "tg_bot.features.share"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.callbacks": callbacks_pkg,
        "tg_bot.callbacks.prefixes": prefixes_module,
        "tg_bot.features.share.share_ui": module,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(SHARE_UI_PATH.read_text(encoding="utf-8"), str(SHARE_UI_PATH), "exec"), module.__dict__)
    return module, prefixes_module


def _load_share_service_with_fake_pick_ui_module(monkeypatch):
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
    pick_ui_module.CB_PREFIX = "pick:"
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

    service = ModuleType("tg_bot.features.share.service")
    service.__file__ = str(SHARE_SERVICE_PATH)
    service.__package__ = "tg_bot.features.share"

    sys_modules = __import__("sys").modules
    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": tables_pkg,
        "core": core_pkg,
        "domain": domain_pkg,
        "forward_bridge": forward_bridge_pkg,
        "integrations": integrations_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "domain.share115.url": share_url_module,
        "domain.tmdb_match.fingerprint": fingerprint_module,
        "forward_bridge.auth": auth_module,
        "forward_bridge.subscriptions": subscriptions_module,
        "forward_bridge.subscriptions_tasks": subscriptions_tasks_module,
        "integrations.share115.share115_client": share115_client_module,
        "integrations.share115.share115_resolve": share115_resolve_module,
        "integrations.tmdb_match.client": tmdb_client_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.common.pick_ui": pick_ui_module,
        "tg_bot.storage.schema": schema_module,
        "tg_bot.storage.tables.pending_choice": pending_choice_module,
        "tg_bot.storage.tables.share_map": share_map_module,
        "tg_bot.storage.tables.title_series": title_series_module,
        "tg_bot.features.share.share_format": share_format_module,
        "tg_bot.features.share.service": service,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(SHARE_SERVICE_PATH.read_text(encoding="utf-8"), str(SHARE_SERVICE_PATH), "exec"), service.__dict__)
    return service, pick_ui_module


def test_pick_ui_prefix_export_and_keyboard_follow_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module = _load_pick_ui_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(PICK="pick_new:")

    keyboard = module.build_pick_keyboard(
        "tok-1",
        [{"title": "测试电影", "year": 2024, "media_type": "movie", "tmdb_id": 7}],
    )

    assert module.CB_PREFIX == "pick_new:"
    assert keyboard["inline_keyboard"][0][0]["callback_data"].startswith("pick_new:")
    assert keyboard["inline_keyboard"][-1][0]["callback_data"] == "pick_new:tok-1:x"


def test_share_ui_prefix_export_and_keyboard_follow_live_prefix_module(monkeypatch) -> None:
    module, prefixes_module = _load_share_ui_with_fake_prefix_modules(monkeypatch)

    prefixes_module.CBPrefix = SimpleNamespace(PICK="pick_new:")

    keyboard = module._build_pick_keyboard(
        "tok-2",
        [{"title": "测试剧集", "year": 2025, "media_type": "tv"}],
    )

    assert module.CB_PREFIX == "pick_new:"
    assert keyboard["inline_keyboard"][0][0]["callback_data"] == "pick_new:tok-2:0"
    assert keyboard["inline_keyboard"][-1][0]["callback_data"] == "pick_new:tok-2:x"


def test_share_service_cb_prefix_follows_live_pick_ui_module(monkeypatch) -> None:
    service, pick_ui_module = _load_share_service_with_fake_pick_ui_module(monkeypatch)

    pick_ui_module.CB_PREFIX = "pick_new:"

    assert service.CB_PREFIX == "pick_new:"


def test_pick_and_share_ui_source_do_not_freeze_prefix() -> None:
    pick_source = PICK_UI_PATH.read_text(encoding="utf-8")
    share_ui_source = SHARE_UI_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in pick_source
    assert "CB_PREFIX = CBPrefix.PICK" not in pick_source
    assert "from tg_bot.callbacks.prefixes import CBPrefix" not in share_ui_source
    assert "CB_PREFIX = CBPrefix.PICK" not in share_ui_source


def test_share_service_source_does_not_keep_static_pick_prefix_alias() -> None:
    source = SHARE_SERVICE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.common.pick_ui import CB_PREFIX" not in source
