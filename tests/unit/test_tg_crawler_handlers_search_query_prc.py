from __future__ import annotations

import asyncio

from tg_bot.features.crawler import handlers


def test_handle_cmd_csearch_uses_full_argument_text(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    async def _show_search(**kwargs):  # type: ignore[no-untyped-def]
        calls.append(kwargs)
        return 123

    async def _send_message(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("usage message should not be sent when query contains words")

    monkeypatch.setattr(handlers, "_show_search", _show_search)
    monkeypatch.setattr(handlers, "tg_send_message", _send_message)

    asyncio.run(handlers.handle_cmd_csearch(1, 2, "private", "foo bar baz"))

    assert calls == [
        {
            "chat_id": 1,
            "user_id": 2,
            "chat_type": "private",
            "q": "foo bar baz",
            "page": 0,
            "message_id": None,
        }
    ]
