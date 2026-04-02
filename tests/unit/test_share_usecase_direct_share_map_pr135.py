from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/features/share/share_usecase.py"


def _load_share_usecase_with_fake_share_map_modules(monkeypatch) -> ModuleType:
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
    storage_tables_pkg = ModuleType("tg_bot.storage.tables")
    storage_tables_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: ModuleType("logger")

    http_client_module = ModuleType("forward_bridge.http_client")
    http_client_module.have_token = lambda: False

    subscriptions_module = ModuleType("forward_bridge.subscriptions")
    subscriptions_module.SUB_CACHE = {}
    subscriptions_module.build_subscribe_payload = lambda *args, **kwargs: None
    subscriptions_module.create_mediahelp_sub_task = lambda *args, **kwargs: None
    subscriptions_module.refresh_sub_cache = lambda *args, **kwargs: None

    share115_module = ModuleType("integrations.share115")
    share115_module.Share115Client = object
    share115_module.resolve_best_video_for_share = lambda *args, **kwargs: {}

    tmdb_match_module = ModuleType("integrations.tmdb_match")
    tmdb_match_module.fetch_tmdb_detail = lambda *args, **kwargs: {}

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: ModuleType("settings")

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = object

    share_format_module = ModuleType("tg_bot.features.share.share_format")
    share_format_module._extract_share_fragment_hint = lambda share_url: ""
    share_format_module._render_share_receipt = lambda **kwargs: "receipt"

    share_mh_module = ModuleType("tg_bot.features.share.share_mh")
    share_mh_module._mh_update_subscription_and_add_link = lambda *args, **kwargs: None

    share_parse_module = ModuleType("tg_bot.features.share.share_parse")
    share_parse_module.canonicalize_share_link = lambda share_url: share_url
    share_parse_module.parse_share_link = lambda share_url: {}

    share_map_module = ModuleType("tg_bot.storage.tables.share_map")
    share_map_module.upsert_mapping = lambda **kwargs: None

    usecase_module = ModuleType("tg_bot.features.share.share_usecase")
    usecase_module.__file__ = str(MODULE_PATH)
    usecase_module.__package__ = "tg_bot.features.share"

    storage_pkg.upsert_mapping = lambda **kwargs: None

    for name, module in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.storage": storage_pkg,
        "tg_bot.storage.tables": storage_tables_pkg,
        "core": core_pkg,
        "forward_bridge": forward_bridge_pkg,
        "integrations": integrations_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "forward_bridge.http_client": http_client_module,
        "forward_bridge.subscriptions": subscriptions_module,
        "integrations.share115": share115_module,
        "integrations.tmdb_match": tmdb_match_module,
        "ports.settings_provider": settings_provider_module,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.features.share.share_format": share_format_module,
        "tg_bot.features.share.share_mh": share_mh_module,
        "tg_bot.features.share.share_parse": share_parse_module,
        "tg_bot.storage.tables.share_map": share_map_module,
        "tg_bot.features.share.share_usecase": usecase_module,
    }.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), usecase_module.__dict__)
    return usecase_module


def test_share_usecase_persist_mapping_uses_direct_share_map_submodule(monkeypatch) -> None:
    usecase_module = _load_share_usecase_with_fake_share_map_modules(monkeypatch)
    seen: list[str] = []
    sys_modules = __import__("sys").modules

    def _stale_upsert_mapping(**kwargs):
        seen.append("stale-upsert")

    def _live_upsert_mapping(**kwargs):
        seen.append("live-upsert")

    sys_modules["tg_bot.storage"].upsert_mapping = _stale_upsert_mapping
    sys_modules["tg_bot.storage.tables.share_map"].upsert_mapping = _live_upsert_mapping

    asyncio.run(
        usecase_module._persist_share_mapping_safe(
            share_code="share-code",
            receive_code="recv-code",
            tmdb_id=123,
            media_type="movie",
            title="Demo",
            year=2024,
            season=1,
            file_sig="sig-v1",
        )
    )

    assert seen == ["live-upsert"]


def test_share_usecase_source_does_not_keep_storage_package_root_upsert_mapping_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from tg_bot.storage import upsert_mapping" not in source
