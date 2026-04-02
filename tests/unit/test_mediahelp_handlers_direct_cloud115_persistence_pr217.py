from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/mediahelp/handlers.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_mediahelp_handlers_persist_dir_uses_live_cloud115_persistence(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    async def _noop_async(*args, **kwargs):  # type: ignore[no-untyped-def]
        return None

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    mediahelp_pkg = _make_package("tg_bot.features.mediahelp")
    account_pkg = _make_package("tg_bot.features.account")
    cloud115_pkg = _make_package("tg_bot.features.cloud115")
    share_pkg = _make_package("tg_bot.features.share")
    common_pkg = _make_package("tg_bot.common")
    core_pkg = _make_package("core")
    forward_bridge_pkg = _make_package("forward_bridge")
    integrations_pkg = _make_package("integrations")
    settings_pkg = _make_package("settings")
    ports_pkg = _make_package("ports")

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )

    http_client_module = ModuleType("forward_bridge.http_client")
    http_client_module.have_token = lambda: True
    http_client_module.mh_execute_subscription = _noop_async
    http_client_module.mh_request_text = _noop_async

    subscriptions_module = ModuleType("forward_bridge.subscriptions")
    subscriptions_module.SUB_CACHE = {}
    subscriptions_module.build_subscribe_payload = lambda **kwargs: SimpleNamespace(**kwargs)
    subscriptions_module.create_mediahelp_sub_task = _noop_async
    subscriptions_module.refresh_sub_cache = _noop_async

    tmdb_match_module = ModuleType("integrations.tmdb_match")
    tmdb_match_module.fetch_tmdb_detail = _noop_async
    tmdb_match_module.search_candidates_via_tmdb = _noop_async

    tg_bot_api_module = ModuleType("ports.tg_bot_api")
    tg_bot_api_module.tg_answer_callback = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message = _noop_async

    timeouts_module = ModuleType("settings.timeouts")
    timeouts_module.TimeoutCategory = SimpleNamespace(MH_API="mh_api")
    timeouts_module.get_timeout = lambda _category: 5

    menu_module = ModuleType("tg_bot.common.menu")
    menu_module._MENU_CB_PREFIX = "tgm:"
    menu_module._send_help_view = _noop_async
    menu_module._send_link_menu = _noop_async
    menu_module._send_lixian_menu = _noop_async
    menu_module._send_main_menu = _noop_async

    pick_ui_module = ModuleType("tg_bot.common.pick_ui")
    pick_ui_module.build_pick_keyboard = lambda *args, **kwargs: {"inline_keyboard": []}
    pick_ui_module.format_candidate_line = lambda *args, **kwargs: "candidate"

    storage_module = ModuleType("tg_bot.storage")
    storage_module.create_pending_choice = lambda *args, **kwargs: "token"
    storage_module.init_db = lambda *args, **kwargs: None
    storage_module.toggle_lixian_dir_pick_mode = lambda *args, **kwargs: "ask"

    account_handlers = ModuleType("tg_bot.features.account.handlers")
    account_handlers.send_account_panel = _noop_async

    account_views = ModuleType("tg_bot.features.account.views")
    account_views.mediahelp_need_config_or_relogin_msg = lambda: "need-login"

    cloud115_commands = ModuleType("tg_bot.features.cloud115.commands")
    cloud115_commands._handle_cmd_queue = _noop_async

    cloud115_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    cloud115_dir_browser._start_dir_browser = _noop_async

    cloud115_qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    cloud115_qr_login.handle_cloud115_qrcode_login = _noop_async

    stale_cloud115_service = ModuleType("stale_cloud115_service")

    async def _stale_service_call(*_args, **_kwargs):
        raise AssertionError("不应命中 stale cloud115.service.persist_cloud115_dir_async")

    stale_cloud115_service.persist_cloud115_dir_async = _stale_service_call

    live_cloud115_service = ModuleType("tg_bot.features.cloud115.service")
    live_cloud115_service.persist_cloud115_dir_async = _stale_service_call

    live_cloud115_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    async def _persist_v2(*args, **kwargs):  # type: ignore[no-untyped-def]
        return ("persist-v2", args, kwargs)

    live_cloud115_persistence.persist_cloud115_dir_async = _persist_v2

    share_views = ModuleType("tg_bot.features.share.views")
    share_views.render_link_help_view = _noop_async

    ui_module = ModuleType("tg_bot.features.mediahelp.ui")
    ui_module._fmt_season_brief = lambda *_args, **_kwargs: ""

    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.mediahelp"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.mediahelp": mediahelp_pkg,
        "tg_bot.features.account": account_pkg,
        "tg_bot.features.cloud115": cloud115_pkg,
        "tg_bot.features.share": share_pkg,
        "tg_bot.common": common_pkg,
        "core": core_pkg,
        "forward_bridge": forward_bridge_pkg,
        "integrations": integrations_pkg,
        "settings": settings_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "forward_bridge.http_client": http_client_module,
        "forward_bridge.subscriptions": subscriptions_module,
        "integrations.tmdb_match": tmdb_match_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "settings.timeouts": timeouts_module,
        "tg_bot.common.menu": menu_module,
        "tg_bot.common.pick_ui": pick_ui_module,
        "tg_bot.storage": storage_module,
        "tg_bot.features.account.handlers": account_handlers,
        "tg_bot.features.account.views": account_views,
        "tg_bot.features.cloud115.commands": cloud115_commands,
        "tg_bot.features.cloud115.dir_browser": cloud115_dir_browser,
        "tg_bot.features.cloud115.qr_login": cloud115_qr_login,
        "tg_bot.features.cloud115.service": live_cloud115_service,
        "tg_bot.features.cloud115.persistence": live_cloud115_persistence,
        "tg_bot.features.share.views": share_views,
        "tg_bot.features.mediahelp.ui": ui_module,
        "tg_bot.features.mediahelp.handlers": handlers,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    cloud115_pkg.service = stale_cloud115_service
    cloud115_pkg.persistence = ModuleType("stale_cloud115_persistence_alias")

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert asyncio.run(handlers.persist_cloud115_dir_async("0", "默认目录")) == ("persist-v2", ("0", "默认目录"), {})


def test_mediahelp_handlers_source_uses_cloud115_persistence_helper() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert 'import_module("tg_bot.features.cloud115.persistence")' in source
    assert "return await _cloud115_persistence_module().persist_cloud115_dir_async(*args, **kwargs)" in source
    assert 'import_module("tg_bot.features.cloud115.service")' not in source
