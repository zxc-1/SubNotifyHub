from __future__ import annotations

import asyncio
from types import SimpleNamespace

from tg_bot.features.hdhive import callbacks


class _SessionManager:
    def get_item(self, scope: str, token: str, *, touch: bool = True):  # type: ignore[no-untyped-def]
        assert scope == "hdhive"
        assert token == "tok-1"
        assert touch is True
        return SimpleNamespace(chat_id=100, user_id=200, data={})


def test_hdhive_callback_forbidden_user_does_not_edit_original_message(monkeypatch) -> None:
    answers: list[tuple[str, str, tuple[object, ...]]] = []
    edits: list[tuple[object, ...]] = []

    async def _answer(cbid: str, text: str, *args):  # type: ignore[no-untyped-def]
        answers.append((cbid, text, args))

    async def _edit(*args, **kwargs):  # type: ignore[no-untyped-def]
        edits.append(args)

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _SessionManager())
    monkeypatch.setattr(callbacks, "tg_answer_callback", _answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _edit)

    asyncio.run(
        callbacks.process_hdhive_callback(
            {
                "data": "hdhive:back:tok-1",
                "id": "cb-1",
                "message": {"chat": {"id": 100}, "message_id": 300},
                "from": {"id": 999},
            }
        )
    )

    assert edits == []
    assert answers[-1][0] == "cb-1"
    assert "无权限" in answers[-1][1]
