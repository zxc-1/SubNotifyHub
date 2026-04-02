from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tests.unit.test_app_dispatch_callback_live_modules_pr105 import (
    MODULE_PATH,
    _load_dispatch_callback_with_fake_modules,
)


def test_dispatch_callback_builds_callback_ctx_from_live_context_module(monkeypatch) -> None:
    callback_module, modules = _load_dispatch_callback_with_fake_modules(monkeypatch)
    seen: list[tuple[str, object]] = []

    class _UpdateContextV2:
        def __init__(self, **kwargs) -> None:
            self.marker = "ctx-v2"
            for key, value in kwargs.items():
                setattr(self, key, value)

    async def _dispatch_v2(cb, routes, *, ctx):
        seen.append(("ctx_type", type(ctx)))
        seen.append(("ctx_marker", getattr(ctx, "marker", None)))
        seen.append(("ctx_chat", getattr(ctx, "chat_id", None)))
        return True

    modules["tg_bot.common.context"].UpdateContext = _UpdateContextV2
    modules["tg_bot.common.callback_router"].dispatch_callback = _dispatch_v2

    asyncio.run(
        callback_module.process_callback_update(
            update={
                "update_id": 7,
                "callback_query": {
                    "id": "cb-1",
                    "data": "job:run",
                    "message": {"message_id": 3, "chat": {"id": 99, "type": "private"}},
                    "from": {"id": 77},
                },
            },
            ctx=SimpleNamespace(update_id="7", settings=SimpleNamespace()),
            get_cb_routes=lambda: [SimpleNamespace(match=lambda data: True, name="job-route")],
        )
    )

    assert callback_module.UpdateContext is _UpdateContextV2
    assert seen == [
        ("ctx_type", _UpdateContextV2),
        ("ctx_marker", "ctx-v2"),
        ("ctx_chat", 99),
    ]


def test_dispatch_callback_source_does_not_keep_static_context_import() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "if TYPE_CHECKING:\n    from ..common.context import UpdateContext" in source
    assert source.count("from ..common.context import UpdateContext") == 1
