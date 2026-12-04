"""HDHive 会话过期（10 分钟没操作）后再点按钮：弹窗提示、只清按钮，不再把整条消息改成「⏳ 会话已过期」。

最常见的是结果页：「✅ 获取成功 … 🔗 链接」下面带「⬅️ 返回资源列表」。以前一点就把链接页整条改掉，
花积分换来的链接只能去翻聊天记录或重新解锁。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from tg_bot.features.hdhive import callbacks

pytestmark = pytest.mark.asyncio

CHAT, USER, MID = 100, 200, 300


class _Tg:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def answer(self, cbid: str, text: Any, show_alert: bool = False) -> None:
        self.calls.append(("answer", cbid, str(text), show_alert))

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", chat_id, message_id, str(text)))
        return True

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear", chat_id, message_id))


class _NoSessions:
    def get_item(self, scope: str, token: str, *, touch: bool = True) -> Any:
        return None


def _cb(data: str) -> dict[str, Any]:
    return {"data": data, "id": "cb-1", "message": {"chat": {"id": CHAT}, "message_id": MID}, "from": {"id": USER}}


def _setup(monkeypatch: pytest.MonkeyPatch, tg: _Tg) -> str:
    monkeypatch.setattr(callbacks, "SESSION_MANAGER", _NoSessions())
    monkeypatch.setattr(callbacks, "tg_answer_callback", tg.answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", tg.edit)
    monkeypatch.setattr(callbacks, "tg_clear_keyboard", tg.clear, raising=False)
    return callbacks._hdhive_cb_prefix()


@pytest.mark.parametrize("data", ["pan:tok-1:pan115", "back:tok-1", "unlock:tok-1:pan115:s1", "retry:tok-1"], ids=["pan", "back", "unlock", "retry"])
async def test_expired_tap_keeps_the_message_and_only_clears_buttons(monkeypatch: pytest.MonkeyPatch, data: str) -> None:
    tg = _Tg()
    prefix = _setup(monkeypatch, tg)

    await callbacks.process_hdhive_callback(_cb(f"{prefix}{data}"))

    assert tg.calls == [("answer", "cb-1", "会话已过期，请重新发送链接", True), ("clear", CHAT, MID)]


async def test_clear_failure_is_logged_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    prefix = _setup(monkeypatch, tg)

    async def _broken_clear(chat_id: int, message_id: int) -> None:
        raise RuntimeError("message to edit not found")

    monkeypatch.setattr(callbacks, "tg_clear_keyboard", _broken_clear, raising=False)

    await callbacks.process_hdhive_callback(_cb(f"{prefix}back:tok-1"))

    assert tg.calls == [("answer", "cb-1", "会话已过期，请重新发送链接", True)]
