from __future__ import annotations

import asyncio
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
VIEWS_PATH = ROOT / "tg_bot/features/mediahelp/views.py"
HANDLERS_PATH = ROOT / "tg_bot/features/mediahelp/handlers.py"
SERVICE_PATH = ROOT / "tg_bot/features/mediahelp/service.py"
PACKAGE_PATH = ROOT / "tg_bot/features/mediahelp/__init__.py"


def _make_package(name: str) -> ModuleType:
    module = ModuleType(name)
    module.__path__ = []  # type: ignore[attr-defined]
    return module


def test_mediahelp_views_and_service_use_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    mediahelp_pkg = _make_package("tg_bot.features.mediahelp")

    stale_ui = ModuleType("stale_mediahelp_ui")
    stale_ui.kb_back_to_link = object()

    stale_handlers = ModuleType("stale_mediahelp_handlers")
    stale_handlers.handle_cmd_sub = object()
    stale_handlers.__all__ = ["handle_cmd_sub"]

    live_ui = ModuleType("tg_bot.features.mediahelp.ui")
    live_kb = object()
    live_ui.kb_back_to_link = live_kb

    live_handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    live_handle_cmd_sub = object()
    live_handlers.handle_cmd_sub = live_handle_cmd_sub
    live_handlers.__all__ = ["handle_cmd_sub"]

    views = ModuleType("tg_bot.features.mediahelp.views")
    views.__file__ = str(VIEWS_PATH)
    views.__package__ = "tg_bot.features.mediahelp"

    service = ModuleType("tg_bot.features.mediahelp.service")
    service.__file__ = str(SERVICE_PATH)
    service.__package__ = "tg_bot.features.mediahelp"

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp", mediahelp_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.ui", live_ui)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.views", views)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.service", service)
    mediahelp_pkg.ui = stale_ui
    mediahelp_pkg.handlers = stale_handlers

    exec(compile(VIEWS_PATH.read_text(encoding="utf-8"), str(VIEWS_PATH), "exec"), views.__dict__)
    exec(compile(SERVICE_PATH.read_text(encoding="utf-8"), str(SERVICE_PATH), "exec"), service.__dict__)

    assert views.kb_back_to_link is live_kb
    assert service.kb_back_to_link is live_kb
    assert service.handle_cmd_sub is live_handle_cmd_sub


def test_mediahelp_handlers_use_direct_ui_submodule(monkeypatch) -> None:
    sys_modules = __import__("sys").modules

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")
    mediahelp_pkg = _make_package("tg_bot.features.mediahelp")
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

    account_module = ModuleType("tg_bot.features.account")
    account_module.send_account_panel = _noop_async
    account_module.mediahelp_need_config_or_relogin_msg = lambda: "need-login"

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

    stale_ui = ModuleType("stale_mediahelp_ui")
    stale_ui._fmt_season_brief = lambda *_args, **_kwargs: "旧季信息"

    live_ui = ModuleType("tg_bot.features.mediahelp.ui")
    live_ui._fmt_season_brief = lambda *_args, **_kwargs: "新季信息"

    handlers = ModuleType("tg_bot.features.mediahelp.handlers")
    handlers.__file__ = str(HANDLERS_PATH)
    handlers.__package__ = "tg_bot.features.mediahelp"

    for name, value in {
        "tg_bot": tg_bot_pkg,
        "tg_bot.features": features_pkg,
        "tg_bot.features.mediahelp": mediahelp_pkg,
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
        "tg_bot.features.account": account_module,
        "tg_bot.features.cloud115.commands": cloud115_commands,
        "tg_bot.features.cloud115.dir_browser": cloud115_dir_browser,
        "tg_bot.features.cloud115.qr_login": cloud115_qr_login,
        "tg_bot.features.cloud115.persistence": cloud115_persistence,
        "tg_bot.features.share.views": share_views,
        "tg_bot.features.mediahelp.ui": live_ui,
        "tg_bot.features.mediahelp.handlers": handlers,
    }.items():
        monkeypatch.setitem(sys_modules, name, value)

    mediahelp_pkg.ui = stale_ui

    exec(compile(HANDLERS_PATH.read_text(encoding="utf-8"), str(HANDLERS_PATH), "exec"), handlers.__dict__)

    assert handlers._sub_meta({"name": "剧 A", "media_type": "tv", "year": 2024}) == "2024 · 剧 · 新季信息"


def test_mediahelp_package_uses_direct_submodules(monkeypatch) -> None:
    sys_modules = __import__("sys").modules
    tg_bot_pkg = _make_package("tg_bot")
    features_pkg = _make_package("tg_bot.features")

    stale_callbacks = ModuleType("stale_mediahelp_callbacks")
    stale_handlers = ModuleType("stale_mediahelp_handlers")
    stale_service = ModuleType("stale_mediahelp_service")

    async def _stale_process_menu_callback(*_args, **_kwargs):
        return "stale-callback"

    async def _stale_handle_cmd_sub(*_args, **_kwargs):
        return "stale-sub"

    async def _stale_handle_cmd_run(*_args, **_kwargs):
        return "stale-run"

    async def _stale_handle_cmd_search(*_args, **_kwargs):
        return "stale-search"

    stale_callbacks.process_menu_callback = _stale_process_menu_callback
    stale_handlers.handle_cmd_sub = _stale_handle_cmd_sub
    stale_handlers.handle_cmd_run = _stale_handle_cmd_run
    stale_handlers.handle_cmd_search = _stale_handle_cmd_search
    stale_service.process_menu_callback = _stale_process_menu_callback

    live_callbacks = ModuleType("tg_bot.features.mediahelp.callbacks")
    live_handlers = ModuleType("tg_bot.features.mediahelp.handlers")

    async def _live_process_menu_callback(*args, **kwargs):
        return {"source": "live-callback", "args": args, "kwargs": kwargs}

    async def _live_handle_cmd_sub(*args, **kwargs):
        return {"source": "live-sub", "args": args, "kwargs": kwargs}

    async def _live_handle_cmd_run(*args, **kwargs):
        return {"source": "live-run", "args": args, "kwargs": kwargs}

    async def _live_handle_cmd_search(*args, **kwargs):
        return {"source": "live-search", "args": args, "kwargs": kwargs}

    async def _unexpected_live_process_menu_callback(*_args, **_kwargs):
        raise AssertionError("不应命中 live mediahelp.service facade")

    live_callbacks.process_menu_callback = _live_process_menu_callback
    live_handlers.handle_cmd_sub = _live_handle_cmd_sub
    live_handlers.handle_cmd_run = _live_handle_cmd_run
    live_handlers.handle_cmd_search = _live_handle_cmd_search
    live_service = ModuleType("tg_bot.features.mediahelp.service")
    live_service.process_menu_callback = _unexpected_live_process_menu_callback

    package_module = ModuleType("tg_bot.features.mediahelp")
    package_module.__file__ = str(PACKAGE_PATH)
    package_module.__package__ = "tg_bot.features.mediahelp"
    package_module.__path__ = []  # type: ignore[attr-defined]
    package_module.callbacks = stale_callbacks
    package_module.handlers = stale_handlers
    package_module.service = stale_service

    monkeypatch.setitem(sys_modules, "tg_bot", tg_bot_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features", features_pkg)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp", package_module)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.callbacks", live_callbacks)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.handlers", live_handlers)
    monkeypatch.setitem(sys_modules, "tg_bot.features.mediahelp.service", live_service)

    exec(compile(PACKAGE_PATH.read_text(encoding="utf-8"), str(PACKAGE_PATH), "exec"), package_module.__dict__)

    callback_result = asyncio.run(package_module.process_menu_callback({"id": 1}))
    sub_result = asyncio.run(package_module.handle_cmd_sub(7))
    run_result = asyncio.run(package_module.handle_cmd_run(9, ["demo"]))
    search_result = asyncio.run(package_module.handle_cmd_search(11, 13, "keyword", do_subscribe=False))

    assert callback_result == {"source": "live-callback", "args": ({"id": 1},), "kwargs": {}}
    assert sub_result == {"source": "live-sub", "args": (7,), "kwargs": {}}
    assert run_result == {"source": "live-run", "args": (9, ["demo"]), "kwargs": {}}
    assert search_result == {
        "source": "live-search",
        "args": (11, 13, "keyword"),
        "kwargs": {"do_subscribe": False},
    }


def test_mediahelp_source_uses_direct_submodule_helpers() -> None:
    views_source = VIEWS_PATH.read_text(encoding="utf-8")
    handlers_source = HANDLERS_PATH.read_text(encoding="utf-8")
    service_source = SERVICE_PATH.read_text(encoding="utf-8")
    package_source = PACKAGE_PATH.read_text(encoding="utf-8")

    assert "from . import ui" not in views_source
    assert "from . import ui" not in handlers_source
    assert "from . import handlers" not in service_source
    assert "from . import ui" not in service_source
    assert "from . import callbacks" not in package_source
    assert "from . import handlers" not in package_source

    assert 'import_module("tg_bot.features.mediahelp.ui")' in views_source
    assert 'import_module("tg_bot.features.mediahelp.ui")' in handlers_source
    assert 'import_module("tg_bot.features.mediahelp.handlers")' in service_source
    assert 'import_module("tg_bot.features.mediahelp.ui")' in service_source
    assert 'import_module("tg_bot.features.mediahelp.callbacks")' in package_source
    assert 'import_module("tg_bot.features.mediahelp.service")' not in package_source
    assert 'import_module("tg_bot.features.mediahelp.handlers")' in package_source
