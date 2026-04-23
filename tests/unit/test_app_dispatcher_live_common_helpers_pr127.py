from __future__ import annotations

import asyncio
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import tg_bot.app.dispatcher as dispatcher_module


def test_dispatcher_update_context_builder_uses_owner_update_context(monkeypatch) -> None:
    class _UpdateContextV2:
        def __init__(self, **kwargs) -> None:
            self.marker = "ctx-v2"
            for key, value in kwargs.items():
                setattr(self, key, value)

    monkeypatch.setattr(dispatcher_module, "UpdateContext", _UpdateContextV2)
    monkeypatch.setattr(dispatcher_module, "get_settings", lambda: "settings-v2")

    ctx = dispatcher_module._build_update_context(
        update={"update_id": 9, "message": {"chat": {"id": 12, "type": "private"}, "from": {"id": 34}}},
        update_id="9",
    )

    assert isinstance(ctx, _UpdateContextV2)
    assert ctx.marker == "ctx-v2"
    assert ctx.chat_id == 12
    assert ctx.user_id == 34
    assert ctx.settings == "settings-v2"


def test_dispatcher_process_update_uses_owner_log_prefix_helper(monkeypatch) -> None:
    seen: list[tuple[str, str]] = []

    async def _record_route(*, update, _log_pfx, update_id, trace_id):
        seen.append((_log_pfx, update_id))

    monkeypatch.setattr(dispatcher_module, "init_db", lambda: None)
    monkeypatch.setattr(dispatcher_module, "build_log_prefix", lambda **_kwargs: "pfx-v2")
    monkeypatch.setattr(dispatcher_module, "route_update", _record_route)
    monkeypatch.setattr(dispatcher_module, "set_trace_id_global", lambda *_args, **_kwargs: nullcontext())
    monkeypatch.setattr(dispatcher_module, "set_kind_global", lambda *_args, **_kwargs: nullcontext())
    monkeypatch.setattr(dispatcher_module, "biz", SimpleNamespace(entry=lambda **_kwargs: nullcontext()))

    asyncio.run(dispatcher_module.process_update({"update_id": 123}))

    assert seen == [("pfx-v2", "123")]


def test_dispatcher_source_uses_plain_common_helper_contract() -> None:
    source = Path(dispatcher_module.__file__).read_text(encoding="utf-8")

    assert "dispatcher_deps" not in source
    assert "def __getattr__(name: str):" not in source
    assert "from tg_bot.common.outmsg import TgOutMessage" not in source
    assert "from tg_bot.common.session_manager import SESSION_MANAGER" not in source
    assert "from tg_bot.storage import get_lixian_dir_pick_mode, init_db" not in source
