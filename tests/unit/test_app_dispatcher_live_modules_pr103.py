from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "tg_bot/app/dispatcher.py"


class _FakeUpdateContext:
    def __init__(self, **kwargs) -> None:
        for key, value in kwargs.items():
            setattr(self, key, value)


class _FakeLogger:
    def entry(self, **kwargs):
        return nullcontext()

    def warn(self, *args, **kwargs) -> None:
        return None

    def warn_once(self, *args, **kwargs) -> None:
        return None

    def detail(self, *args, **kwargs) -> None:
        return None

    def ok(self, *args, **kwargs) -> None:
        return None

    def fail(self, *args, **kwargs) -> None:
        return None


def _load_dispatcher_with_fake_modules(monkeypatch) -> tuple[ModuleType, dict[str, ModuleType]]:
    tg_bot_pkg = ModuleType("tg_bot")
    tg_bot_pkg.__path__ = []  # type: ignore[attr-defined]
    app_pkg = ModuleType("tg_bot.app")
    app_pkg.__path__ = []  # type: ignore[attr-defined]
    common_pkg = ModuleType("tg_bot.common")
    common_pkg.__path__ = []  # type: ignore[attr-defined]
    features_pkg = ModuleType("tg_bot.features")
    features_pkg.__path__ = []  # type: ignore[attr-defined]
    core_pkg = ModuleType("core")
    core_pkg.__path__ = []  # type: ignore[attr-defined]
    ports_pkg = ModuleType("ports")
    ports_pkg.__path__ = []  # type: ignore[attr-defined]

    dispatcher = ModuleType("tg_bot.app.dispatcher")
    dispatcher.__file__ = str(MODULE_PATH)
    dispatcher.__package__ = "tg_bot.app"

    logging_module = ModuleType("core.logging")
    logging_module.get_biz_logger = lambda _name: _FakeLogger()
    logging_module.set_kind = lambda *_args, **_kwargs: nullcontext()
    logging_module.set_trace_id = lambda *_args, **_kwargs: nullcontext()

    metrics_module = ModuleType("core.metrics")
    metrics_module.metrics = SimpleNamespace(inc=lambda *args, **kwargs: None)

    settings_provider_module = ModuleType("ports.settings_provider")
    settings_provider_module.get_settings = lambda: SimpleNamespace(CLOUD115_OFFLINE_FLOW_TIMEOUT=30.0)

    tg_bot_api_module = ModuleType("ports.tg_bot_api")

    async def _noop_async(*args, **kwargs):
        return None

    tg_bot_api_module.tg_call_json = _noop_async
    tg_bot_api_module.tg_edit_message = _noop_async
    tg_bot_api_module.tg_edit_message_kb = _noop_async
    tg_bot_api_module.tg_send_message_ret = _noop_async

    context_module = ModuleType("tg_bot.common.context")
    context_module.UpdateContext = _FakeUpdateContext

    log_ctx_module = ModuleType("tg_bot.common.log_ctx")
    log_ctx_module.build_log_prefix = lambda **kwargs: ""

    outmsg_module = ModuleType("tg_bot.common.outmsg")
    outmsg_module.TgOutMessage = type(
        "FakeOutMessage",
        (),
        {"plain": staticmethod(lambda text: SimpleNamespace(text=text, reply_markup=None))},
    )

    session_manager_module = ModuleType("tg_bot.common.session_manager")
    session_manager_module.SESSION_MANAGER = SimpleNamespace(find_active_by_owner=lambda *args, **kwargs: None)

    share_module = ModuleType("tg_bot.features.share")
    share_module.handle_share_link = _noop_async
    share_module.handle_share_without_tmdb = _noop_async

    cloud115_module = ModuleType("tg_bot.features.cloud115")
    cloud115_module.handle_cloud115_offline = _noop_async
    cloud115_module.start_offdir_picker = _noop_async

    handlers_cloud115_module = ModuleType("tg_bot.app.handlers_cloud115")
    handlers_cloud115_module.run_cloud115_offline_submit = _noop_async

    storage_module = ModuleType("tg_bot.storage")
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "direct"
    storage_module.init_db = lambda: None

    dispatch_callback_module = ModuleType("tg_bot.app.dispatch_callback")
    dispatch_callback_module.process_callback_update = _noop_async

    dispatch_message_module = ModuleType("tg_bot.app.dispatch_message")
    dispatch_message_module.process_message_update = _noop_async

    dispatch_text_enrichment_module = ModuleType("tg_bot.app.dispatch_text_enrichment")
    dispatch_text_enrichment_module.extract_inline_keyboard_urls = lambda _msg: []

    dispatcher_cb_routes_module = ModuleType("tg_bot.app.dispatcher_cb_routes")
    dispatcher_cb_routes_module.build_callback_routes = lambda: ["route-v1"]

    modules = {
        "tg_bot": tg_bot_pkg,
        "tg_bot.app": app_pkg,
        "tg_bot.common": common_pkg,
        "tg_bot.features": features_pkg,
        "core": core_pkg,
        "ports": ports_pkg,
        "core.logging": logging_module,
        "core.metrics": metrics_module,
        "ports.settings_provider": settings_provider_module,
        "ports.tg_bot_api": tg_bot_api_module,
        "tg_bot.common.context": context_module,
        "tg_bot.common.log_ctx": log_ctx_module,
        "tg_bot.common.outmsg": outmsg_module,
        "tg_bot.common.session_manager": session_manager_module,
        "tg_bot.features.share": share_module,
        "tg_bot.features.cloud115": cloud115_module,
        "tg_bot.app.handlers_cloud115": handlers_cloud115_module,
        "tg_bot.storage": storage_module,
        "tg_bot.app.dispatch_callback": dispatch_callback_module,
        "tg_bot.app.dispatch_message": dispatch_message_module,
        "tg_bot.app.dispatch_text_enrichment": dispatch_text_enrichment_module,
        "tg_bot.app.dispatcher_cb_routes": dispatcher_cb_routes_module,
        "tg_bot.app.dispatcher": dispatcher,
    }

    for name, module in modules.items():
        monkeypatch.setitem(__import__("sys").modules, name, module)

    exec(compile(MODULE_PATH.read_text(encoding="utf-8"), str(MODULE_PATH), "exec"), dispatcher.__dict__)
    return dispatcher, modules


def test_dispatcher_routes_and_update_entrypoints_follow_live_modules(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    seen: list[tuple[str, tuple, dict]] = []

    async def _callback_v2(*args, **kwargs):
        seen.append(("callback", args, kwargs))

    async def _message_v2(*args, **kwargs):
        seen.append(("message", args, kwargs))

    modules["tg_bot.app.dispatch_callback"].process_callback_update = _callback_v2
    modules["tg_bot.app.dispatch_message"].process_message_update = _message_v2
    modules["tg_bot.app.dispatcher_cb_routes"].build_callback_routes = lambda: ["route-v2"]
    modules["tg_bot.app.dispatch_text_enrichment"].extract_inline_keyboard_urls = lambda _msg: ["https://new.example"]

    dispatcher._CB_ROUTES = None
    assert dispatcher._get_cb_routes() == ["route-v2"]
    assert dispatcher._extract_inline_keyboard_urls({"message_id": 1}) == ["https://new.example"]

    callback_update = {"update_id": 1, "callback_query": {"id": "cb-1", "message": {"chat": {"id": 1, "type": "private"}}}}
    asyncio.run(dispatcher._process_update_inner(update=callback_update, _log_pfx="", update_id="1", trace_id="trace"))

    message_update = {"update_id": 2, "message": {"message_id": 2, "chat": {"id": 2, "type": "private"}, "from": {"id": 3}}}
    asyncio.run(dispatcher._process_update_inner(update=message_update, _log_pfx="", update_id="2", trace_id="trace"))

    assert seen[0][0] == "callback"
    assert seen[0][2]["update"] == callback_update
    assert seen[1][0] == "message"
    assert seen[1][2]["update"] == message_update


def test_dispatcher_feature_and_storage_helpers_follow_live_modules(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    seen: list[tuple[str, tuple, dict]] = []
    init_calls: list[str] = []

    async def _share_v2(*args, **kwargs):
        seen.append(("share", args, kwargs))

    async def _cloud115_v2(*args, **kwargs):
        seen.append(("cloud115", args, kwargs))
        return {"job_id": "", "error_code": None, "messages": [], "processing_message_id": 55, "terminal": True}

    modules["tg_bot.features.share"].handle_share_without_tmdb = _share_v2
    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _cloud115_v2
    modules["tg_bot.storage"].init_db = lambda: init_calls.append("init")

    async def _fake_send_message_ret(chat_id: int, text: str):
        return 55

    dispatcher.tg_send_message_ret = _fake_send_message_ret
    dispatcher._process_update_inner = lambda **kwargs: _share_v2(**kwargs)  # type: ignore[assignment]

    asyncio.run(
        dispatcher._run_share_urls(
            chat_id=10,
            user_id=20,
            share_urls=["https://115.com/s/abc?password=def"],
            tmdb_id=None,
            season=None,
            hint_text="hint",
        )
    )
    asyncio.run(
        dispatcher._run_cloud115_offline_submit(
            chat_id=30,
            user_id=40,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=None,
        )
    )
    asyncio.run(dispatcher.process_update({}))

    assert seen[0] == (
        "share",
        (),
        {
            "chat_id": 10,
            "user_id": 20,
            "share_url": "https://115.com/s/abc?password=def",
            "hint_text": "hint",
            "season_hint": None,
        },
    )
    assert seen[1] == (
        "cloud115",
        (),
        {
            "chat_id": 30,
            "user_id": 40,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "wp_path_id_override": None,
            "edit_message_id": None,
            "job_id": None,
        },
    )
    assert init_calls == ["init"]


def test_dispatcher_source_does_not_keep_static_feature_or_route_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..features import cloud115 as c115" not in source
    assert "from ..features import share as sh" not in source
    assert "from ..storage import get_lixian_dir_pick_mode, init_db" not in source
    assert "from .dispatch_callback import process_callback_update" not in source
    assert "from .dispatch_message import process_message_update" not in source
    assert "from .dispatch_text_enrichment import extract_inline_keyboard_urls" not in source
    assert "from .dispatcher_cb_routes import build_callback_routes" not in source
