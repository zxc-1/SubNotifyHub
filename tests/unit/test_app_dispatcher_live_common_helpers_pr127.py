from __future__ import annotations

import asyncio

from tests.unit.test_app_dispatcher_live_modules_pr103 import MODULE_PATH, _load_dispatcher_with_fake_modules


def test_dispatcher_update_context_builder_follows_live_context_module(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)

    class _UpdateContextV2:
        def __init__(self, **kwargs) -> None:
            self.marker = "ctx-v2"
            for key, value in kwargs.items():
                setattr(self, key, value)

    modules["tg_bot.common.context"].UpdateContext = _UpdateContextV2

    ctx = dispatcher._build_update_context(
        update={"update_id": 9, "message": {"chat": {"id": 12, "type": "private"}, "from": {"id": 34}}},
        update_id="9",
    )

    assert isinstance(ctx, _UpdateContextV2)
    assert ctx.marker == "ctx-v2"
    assert ctx.chat_id == 12
    assert ctx.user_id == 34


def test_dispatcher_process_update_follows_live_log_prefix_helper(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    seen: list[tuple[str, str]] = []

    async def _record_inner(*, update, _log_pfx, update_id, trace_id):
        seen.append((_log_pfx, update_id))

    modules["tg_bot.common.log_ctx"].build_log_prefix = lambda **_kwargs: "pfx-v2"
    dispatcher._process_update_inner = _record_inner  # type: ignore[assignment]

    asyncio.run(dispatcher.process_update({"update_id": 123}))

    assert seen == [("pfx-v2", "123")]


def test_dispatcher_timeout_messages_follow_live_outmsg_module(monkeypatch) -> None:
    dispatcher, modules = _load_dispatcher_with_fake_modules(monkeypatch)
    seen: list[dict[str, object]] = []

    async def _handler_v2(**kwargs):
        seen.append(dict(kwargs))
        return {"job_id": "", "error_code": None, "messages": [], "processing_message_id": 99, "terminal": False}

    modules["tg_bot.app.handlers_cloud115"].run_cloud115_offline_submit = _handler_v2

    result = asyncio.run(
        dispatcher._run_cloud115_offline_submit(
            chat_id=30,
            user_id=40,
            urls=["magnet:?xt=urn:btih:abc"],
            wp_path_id_override=None,
            edit_message_id=99,
        )
    )

    assert result["processing_message_id"] == 99
    assert seen == [
        {
            "chat_id": 30,
            "user_id": 40,
            "urls": ["magnet:?xt=urn:btih:abc"],
            "wp_path_id_override": None,
            "edit_message_id": 99,
            "job_id": None,
        }
    ]


def test_dispatcher_source_does_not_keep_static_common_helper_imports() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")

    assert "if TYPE_CHECKING:\n    from tg_bot.common.context import UpdateContext" in source
    assert source.count("from tg_bot.common.context import UpdateContext") == 1
    assert "from ..common.context import UpdateContext" not in source
    assert "from ..common.log_ctx import build_log_prefix" not in source
    assert "from ..common.outmsg import TgOutMessage" not in source
