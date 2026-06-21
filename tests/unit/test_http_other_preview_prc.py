from __future__ import annotations

from types import SimpleNamespace

import pytest

from tg_bot.features.http_other import http_other_usecase


@pytest.mark.asyncio
async def test_render_preview_parses_corrupt_page_as_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    item = SimpleNamespace(
        data={
            "urls": ["https://example.test/a"],
            "groups": ["other"],
            "sel": [],
            "page": "oops",
        }
    )
    rendered: dict[str, object] = {}

    monkeypatch.setattr(http_other_usecase.SESSION_MANAGER, "get_item", lambda *args, **kwargs: item)

    async def _edit(chat_id, message_id, text, reply_markup=None):
        rendered.update({"chat_id": chat_id, "message_id": message_id, "text": text, "reply_markup": reply_markup})

    monkeypatch.setattr(http_other_usecase, "tg_edit_message_kb", _edit)

    await http_other_usecase._render_preview(1, 2, "tok")

    assert item.data["page"] == 0
    assert rendered["chat_id"] == 1
