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
    storage_module.get_lixian_dir_pick_mode = lambda _user_id: "ask"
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


def test_dispatcher_reuses_live_session_manager_picker(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    calls: list[dict] = []

    async def _handler_v2(**kwargs):
        calls.append(kwargs)
        return {"job_id": "", "error_code": None, "messages": [], "processing_message_id": 99, "terminal": False}

    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _handler_v2

    asyncio.run(
        dispatcher._run_cloud115_offline_submit(
            chat_id=30,
            user_id=40,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=99,
        )
    )

    assert calls == [
        {
            "chat_id": 30,
            "user_id": 40,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "wp_path_id_override": None,
            "edit_message_id": 99,
            "job_id": None,
        }
    ]


def test_dispatcher_source_does_not_keep_static_session_manager_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..common.session_manager import SESSION_MANAGER" not in source
