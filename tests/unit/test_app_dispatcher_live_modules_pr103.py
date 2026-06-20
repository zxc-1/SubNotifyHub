from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import tg_bot.app.dispatcher as dispatcher_module

MODULE_PATH = Path(dispatcher_module.__file__)


def _load_dispatcher_with_fake_modules(monkeypatch):
    async def _noop_async(*args, **kwargs):
        return None

    modules = {
        "tg_bot.storage": SimpleNamespace(init_db=lambda: None),
        "tg_bot.app.dispatch_callback": SimpleNamespace(process_callback_update=_noop_async),
        "tg_bot.app.dispatch_message": SimpleNamespace(process_message_update=_noop_async),
        "tg_bot.app.dispatch_text_enrichment": SimpleNamespace(extract_inline_keyboard_urls=lambda _msg: []),
        "tg_bot.app.dispatcher_cb_routes": SimpleNamespace(build_callback_routes=lambda: ["route-v1"]),
    }

    def _init_db():
        return modules["tg_bot.storage"].init_db()

    async def _process_callback_update(*args, **kwargs):
        return await modules["tg_bot.app.dispatch_callback"].process_callback_update(*args, **kwargs)

    async def _process_message_update(*args, **kwargs):
        return await modules["tg_bot.app.dispatch_message"].process_message_update(*args, **kwargs)

    def _extract_inline_keyboard_urls(msg):
        return modules["tg_bot.app.dispatch_text_enrichment"].extract_inline_keyboard_urls(msg)

    def _build_callback_routes():
        return modules["tg_bot.app.dispatcher_cb_routes"].build_callback_routes()

    monkeypatch.setattr(dispatcher_module, "init_db", _init_db)
    monkeypatch.setattr(dispatcher_module, "build_log_prefix", lambda **_kwargs: "")
    monkeypatch.setattr(dispatcher_module, "process_callback_update", _process_callback_update)
    monkeypatch.setattr(dispatcher_module, "process_message_update", _process_message_update)
    monkeypatch.setattr(dispatcher_module, "extract_inline_keyboard_urls", _extract_inline_keyboard_urls)
    monkeypatch.setattr(dispatcher_module, "build_callback_routes", _build_callback_routes)
    return dispatcher_module, modules


def test_dispatcher_routes_and_update_entrypoints_follow_owner_names(monkeypatch) -> None:
    seen: list[tuple[str, tuple, dict]] = []

    async def _callback_v2(*args, **kwargs):
        seen.append(("callback", args, kwargs))

    async def _message_v2(*args, **kwargs):
        seen.append(("message", args, kwargs))

    monkeypatch.setattr(dispatcher_module, "process_callback_update", _callback_v2)
    monkeypatch.setattr(dispatcher_module, "process_message_update", _message_v2)
    monkeypatch.setattr(dispatcher_module, "build_callback_routes", lambda: ["route-v2"])
    monkeypatch.setattr(dispatcher_module, "extract_inline_keyboard_urls", lambda _msg: ["https://new.example"])

    dispatcher_module._CB_ROUTES = None
    assert dispatcher_module._get_cb_routes() == ["route-v2"]
    assert dispatcher_module._extract_inline_keyboard_urls({"message_id": 1}) == ["https://new.example"]

    callback_update = {"update_id": 1, "callback_query": {"id": "cb-1", "message": {"chat": {"id": 1, "type": "private"}}}}
    asyncio.run(dispatcher_module._process_update_inner(update=callback_update, _log_pfx="", update_id="1", trace_id="trace"))

    message_update = {"update_id": 2, "message": {"message_id": 2, "chat": {"id": 2, "type": "private"}, "from": {"id": 3}}}
    asyncio.run(dispatcher_module._process_update_inner(update=message_update, _log_pfx="", update_id="2", trace_id="trace"))

    assert seen[0][0] == "callback"
    assert seen[0][2]["update"] == callback_update
    assert seen[1][0] == "message"
    assert seen[1][2]["update"] == message_update


def test_get_cb_routes_rebuilds_after_settings_feature_toggle_hot_reload(monkeypatch) -> None:
    from settings.runtime import get_settings_bus

    calls: list[int] = []

    def _build_callback_routes() -> list[str]:
        calls.append(len(calls))
        return ["job", "alpha"] if len(calls) == 1 else ["job", "beta"]

    monkeypatch.setattr(dispatcher_module, "build_callback_routes", _build_callback_routes)
    dispatcher_module._cb_routes_cache = None
    if hasattr(dispatcher_module, "_cb_routes_cache_version"):
        dispatcher_module._cb_routes_cache_version = None

    assert dispatcher_module._get_cb_routes() == ["job", "alpha"]

    get_settings_bus().publish()

    assert dispatcher_module._get_cb_routes() == ["job", "beta"]
    assert calls == [0, 1]


def test_dispatcher_feature_and_storage_helpers_follow_owner_names(monkeypatch) -> None:
    seen: list[tuple[str, tuple, dict]] = []
    init_calls: list[str] = []

    async def _record_route(*, update, _log_pfx, update_id, trace_id):
        seen.append(("process", (), {"update": update, "_log_pfx": _log_pfx, "update_id": update_id, "trace_id": trace_id}))

    monkeypatch.setattr(dispatcher_module, "init_db", lambda: init_calls.append("init"))
    monkeypatch.setattr(dispatcher_module, "build_log_prefix", lambda **_kwargs: "")
    monkeypatch.setattr(dispatcher_module, "route_update", _record_route)
    monkeypatch.setattr(dispatcher_module, "set_trace_id_global", lambda *_args, **_kwargs: nullcontext())
    monkeypatch.setattr(dispatcher_module, "set_kind_global", lambda *_args, **_kwargs: nullcontext())
    monkeypatch.setattr(dispatcher_module, "biz", SimpleNamespace(entry=lambda **_kwargs: nullcontext()))

    asyncio.run(dispatcher_module.process_update({}))

    assert seen[0] == (
        "process",
        (),
        {"update": {}, "_log_pfx": "", "update_id": "", "trace_id": seen[0][2]["trace_id"]},
    )
    assert isinstance(seen[0][2]["trace_id"], str)
    assert seen[0][2]["trace_id"]
    assert init_calls == ["init"]


def test_dispatcher_source_uses_plain_feature_and_route_contract() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "from ..features import cloud115 as c115" not in source
    assert "from ..features import share as sh" not in source
    assert "dispatcher_deps" not in source
    assert "def __getattr__(name: str):" not in source
