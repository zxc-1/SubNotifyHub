from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
HANDLERS_PATH = ROOT / "tg_bot/features/mediahelp/handlers.py"


def _load_mediahelp_handlers_with_fake_cross_feature_modules(
    monkeypatch,
) -> tuple[ModuleType, ModuleType, ModuleType, ModuleType, ModuleType, ModuleType]:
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

    http_client_module = ModuleType("forward_bridge.http_client")

    async def _noop_async(*args, **kwargs):
        return None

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
    account_views = ModuleType("tg_bot.features.account.views")
    cloud115_commands = ModuleType("tg_bot.features.cloud115.commands")
    cloud115_dir_browser = ModuleType("tg_bot.features.cloud115.dir_browser")
    cloud115_qr_login = ModuleType("tg_bot.features.cloud115.qr_login")
    cloud115_persistence = ModuleType("tg_bot.features.cloud115.persistence")

    async def _account_panel_v1(*args, **kwargs):
        return ("account-panel-v1", args, kwargs)

    def _account_msg_v1(*args, **kwargs):
        return ("account-msg-v1", args, kwargs)

    async def _queue_v1(*args, **kwargs):
        return ("queue-v1", args, kwargs)

    async def _dir_v1(*args, **kwargs):
        return ("dir-v1", args, kwargs)

    async def _qr_v1(*args, **kwargs):
        return ("qr-v1", args, kwargs)

    async def _persist_v1(*args, **kwargs):
        return ("persist-v1", args, kwargs)

    account_handlers.send_account_panel = _account_panel_v1
    account_views.mediahelp_need_config_or_relogin_msg = _account_msg_v1
    cloud115_commands._handle_cmd_queue = _queue_v1
    cloud115_dir_browser._start_dir_browser = _dir_v1
    cloud115_qr_login.handle_cloud115_qrcode_login = _qr_v1
    cloud115_persistence.persist_cloud115_dir_async = _persist_v1

    ui_module = ModuleType("tg_bot.features.mediahelp.ui")
    ui_module._fmt_season_brief = lambda *_args, **_kwargs: ""

    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.mediahelp"

    sys_modules = __import__("sys").modules
    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account", account_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115", cloud115_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.common", common_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.storage", storage_pkg)
    monkeypatch.setitem(sys_modules, "core", core_pkg)
    monkeypatch.setitem(sys_modules, "forward_bridge", forward_bridge_pkg)
    monkeypatch.setitem(sys_modules, "integrations", integrations_pkg)
    monkeypatch.setitem(sys_modules, "settings", settings_pkg)
    monkeypatch.setitem(sys_modules, "ports", ports_pkg)
    monkeypatch.setitem(sys_modules, "core.logging", logging_module)
    monkeypatch.setitem(sys_modules, "forward_bridge.http_client", http_client_module)
    monkeypatch.setitem(sys_modules, "forward_bridge.subscriptions", subscriptions_module)
    monkeypatch.setitem(sys_modules, "integrations.tmdb_match", tmdb_match_module)
    monkeypatch.setitem(sys_modules, "ports.tg_bot_api", tg_bot_api_module)
    monkeypatch.setitem(sys_modules, "settings.timeouts", timeouts_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.menu", menu_module)
    monkeypatch.setitem(sys_modules, "tg_bot.common.pick_ui", pick_ui_module)
    monkeypatch.setitem(sys_modules, "tg_bot.storage", storage_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.handlers", account_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.account.views", account_views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.commands", cloud115_commands)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.dir_browser", cloud115_dir_browser)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.qr_login", cloud115_qr_login)
    monkeypatch.setitem(sys_modules, "tg_bot.features.cloud115.persistence", cloud115_persistence)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.ui", ui_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.handlers", handlers)

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)
    return handlers, account_handlers, account_views, cloud115_commands, cloud115_dir_browser, cloud115_qr_login, cloud115_persistence


def test_mediahelp_handlers_cross_feature_helpers_follow_live_modules(monkeypatch) -> None:
    handlers, account_handlers, account_views, cloud115_commands, cloud115_dir_browser, cloud115_qr_login, cloud115_persistence = (
        _load_mediahelp_handlers_with_fake_cross_feature_modules(monkeypatch)
    )

    async def _account_panel_v2(*args, **kwargs):
        return ("account-panel-v2", args, kwargs)

    def _account_msg_v2(*args, **kwargs):
        return ("account-msg-v2", args, kwargs)

    async def _queue_v2(*args, **kwargs):
        return ("queue-v2", args, kwargs)

    async def _dir_v2(*args, **kwargs):
        return ("dir-v2", args, kwargs)

    async def _qr_v2(*args, **kwargs):
        return ("qr-v2", args, kwargs)

    async def _persist_v2(*args, **kwargs):
        return ("persist-v2", args, kwargs)

    account_handlers.send_account_panel = _account_panel_v2
    account_views.mediahelp_need_config_or_relogin_msg = _account_msg_v2
    cloud115_commands._handle_cmd_queue = _queue_v2
    cloud115_dir_browser._start_dir_browser = _dir_v2
    cloud115_qr_login.handle_cloud115_qrcode_login = _qr_v2
    cloud115_persistence.persist_cloud115_dir_async = _persist_v2

    assert asyncio.run(handlers.send_account_panel(chat_id=1)) == (
        "account-panel-v2",
        (),
        {"chat_id": 1},
    )
    assert handlers.mediahelp_need_config_or_relogin_msg() == (
        "account-msg-v2",
        (),
        {},
    )
    assert asyncio.run(handlers._handle_cmd_queue(chat_id=2)) == (
        "queue-v2",
        (),
        {"chat_id": 2},
    )
    assert asyncio.run(handlers._start_dir_browser(chat_id=3, user_id=4)) == (
        "dir-v2",
        (),
        {"chat_id": 3, "user_id": 4},
    )
    assert asyncio.run(handlers.handle_cloud115_qrcode_login(chat_id=5, user_id=6)) == (
        "qr-v2",
        (),
        {"chat_id": 5, "user_id": 6},
    )
    assert asyncio.run(handlers.persist_cloud115_dir_async("0", "默认目录")) == (
        "persist-v2",
        ("0", "默认目录"),
        {},
    )


def test_mediahelp_handlers_source_does_not_keep_cross_feature_static_imports() -> None:
    source = HANDLERS_PATH.read_text(encoding="utf-8")

    assert "from ..account import mediahelp_need_config_or_relogin_msg, send_account_panel" not in source
    assert "from ..cloud115.commands import _handle_cmd_queue" not in source
    assert "from ..cloud115.dir_browser import _start_dir_browser" not in source
    assert "from ..cloud115.qr_login import handle_cloud115_qrcode_login" not in source
    assert "from ..cloud115.service import persist_cloud115_dir_async" not in source
    assert "from .. import account" not in source
