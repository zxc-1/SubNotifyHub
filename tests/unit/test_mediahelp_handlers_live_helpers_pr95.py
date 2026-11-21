from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/mediahelp/handlers.py"


def _load_mediahelp_handlers_with_fake_live_helper_modules(monkeypatch):
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    mediahelp_pkg = ModuleType("tg_bot.features.mediahelp")
    mediahelp_pkg.__path__ = []  # type: ignore[attr-defined]
    account_pkg = ModuleType("tg_bot.features.account")
    account_pkg.__path__ = []  # type: ignore[attr-defined]
    cloud115_pkg = ModuleType("tg_bot.features.cloud115")
    cloud115_pkg.__path__ = []  # type: ignore[attr-defined]
    share_pkg = ModuleType("tg_bot.features.share")
    share_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    storage_pkg = ModuleType("tg_bot.storage")
    storage_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    forward_bridge_pkg = ModuleType("forward_bridge")
    forward_bridge_pkg.__path__ = []  # type: ignore[attr-defined]
    integrations_pkg = ModuleType("integrations")
    integrations_pkg.__path__ = []  # type: ignore[attr-defined]
    settings_pkg = ModuleType("settings")
    settings_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: SimpleNamespace(
        warn=lambda *args, **kwargs: None,
        detail=lambda *args, **kwargs: None,
        fail=lambda *args, **kwargs: None,
        warn_once=lambda *args, **kwargs: None,
    )

    async def _noop_async(*args, **kwargs):
        return None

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

    cloud115_persistence = ModuleType("tg_bot.features.cloud115.persistence")
    cloud115_persistence.persist_cloud115_dir_async = _noop_async

    share_views = ModuleType("tg_bot.features.share.views")
    share_views.render_link_help_view = _noop_async

    ui_module = ModuleType("tg_bot.features.mediahelp.ui")
    ui_module._fmt_season_brief = lambda *_args, **_kwargs: ""

    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.mediahelp"

    sys_modules = __import__("sys").modules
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
        "tg_bot.features.cloud115.persistence": cloud115_persistence,
        "tg_bot.features.share.views": share_views,
        "tg_bot.features.mediahelp.ui": ui_module,
        "tg_bot.features.mediahelp.handlers": handlers,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    return handlers, menu_module, ui_module, subscriptions_module


def test_mediahelp_handlers_process_menu_callback_uses_live_menu_module(monkeypatch) -> None:
    handlers, menu_module, _ui_module, _subscriptions_module = _load_mediahelp_handlers_with_fake_live_helper_modules(monkeypatch)

    calls: list[tuple[int, int, int | None]] = []

    async def _send_link_menu_v2(chat_id: int, user_id: int, edit_message_id=None):
        calls.append((chat_id, user_id, edit_message_id))

    menu_module._MENU_CB_PREFIX = "menu_new:"
    menu_module._send_link_menu = _send_link_menu_v2

    asyncio.run(
        handlers.process_menu_callback(
            {
                "id": "cb-1",
                "data": "menu_new:go:link",
                "message": {"message_id": 11, "chat": {"id": 42, "type": "private"}},
                "from": {"id": 7},
            }
        )
    )

    assert calls == [(42, 7, 11)]


def test_mediahelp_handlers_subscription_keyboards_use_live_menu_prefix(monkeypatch) -> None:
    handlers, menu_module, _ui_module, subscriptions_module = _load_mediahelp_handlers_with_fake_live_helper_modules(monkeypatch)

    sent: list[tuple[int, str, object]] = []

    async def _fake_send(chat_id: int, text: str, reply_markup=None):
        sent.append((chat_id, text, reply_markup))

    handlers.tg_send_message = _fake_send

    menu_module._MENU_CB_PREFIX = "menu_new:"
    subscriptions_module.SUB_CACHE.clear()
    subscriptions_module.SUB_CACHE[101] = {"name": "剧 A", "media_type": "tv", "year": 2024, "tmdb_id": 101}

    asyncio.run(handlers.send_sub_menu(42, 7, page=1, edit_message_id=None))

    keyboard = sent[0][2]["inline_keyboard"]
    assert keyboard[0][0]["callback_data"] == "menu_new:sub:t101:1"
    assert keyboard[-1][0]["callback_data"] == "menu_new:go:link"


def test_mediahelp_handlers_sub_meta_uses_live_ui_helper(monkeypatch) -> None:
    handlers, _menu_module, ui_module, _subscriptions_module = _load_mediahelp_handlers_with_fake_live_helper_modules(monkeypatch)

    ui_module._fmt_season_brief = lambda _ent: "（S02）"

    meta = handlers._sub_meta({"name": "剧 A", "media_type": "tv", "year": 2024})

    assert meta == "2024 · 剧 · S02"


def test_mediahelp_handlers_source_does_not_freeze_menu_or_ui_helpers() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from ...common.menu import _MENU_CB_PREFIX, _send_help_view, _send_link_menu, _send_lixian_menu, _send_main_menu" not in source
    assert "from ...common import menu" not in source
    assert "from .ui import _fmt_season_brief" not in source
