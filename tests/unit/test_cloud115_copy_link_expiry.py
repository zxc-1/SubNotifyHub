"""离线回执上的「🔗 复制链接」：一天内都能用；过期以后只弹窗提示，不清掉这条消息的键盘。

以前按钮只活 15 分钟，过期一点就把整条消息的键盘清掉。这个键盘有时不止复制按钮：重复确认提示的「⏭️ 跳过 / ✅ 仍然提交」
和复制按钮在同一个键盘里，确认提示本身还没过期，点一下过期的复制按钮就把确认按钮一起清掉了。链接本身就写在回执正文里。

会话管理器、复制按钮的登记、回调入口用真实实现（不落 SQLite），只替换 Telegram 接口和时钟。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.common import session_manager as sm_module
from tg_bot.common.session_manager import SessionManager
from tg_bot.features.cloud115 import copy_link, templates

pytestmark = pytest.mark.asyncio

CHAT, USER, MID = 10, 20, 30
URL = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"


class _Tg:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def answer(self, qid: str, text: Any, *args: Any) -> None:
        self.calls.append(("answer", str(text), bool(args[0]) if args else False))

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear",))

    async def send(self, chat_id: int, text: Any, **_kwargs: Any) -> None:
        self.calls.append(("send", str(text)))


def _setup(monkeypatch: pytest.MonkeyPatch) -> tuple[_Tg, dict[str, float], str]:
    tg, clock = _Tg(), {"now": 1_000_000.0}
    sm = SessionManager()
    monkeypatch.setattr(sm, "_use_sqlite", lambda: False)
    monkeypatch.setattr(sm, "_now", lambda: clock["now"])
    monkeypatch.setattr(sm_module, "SESSION_MANAGER", sm)
    monkeypatch.setattr(copy_link, "SESSION_MANAGER", sm)
    monkeypatch.setattr(templates, "SESSION_MANAGER", sm)
    api = SimpleNamespace(tg_answer_callback=tg.answer, tg_clear_keyboard=tg.clear, tg_send_message=tg.send)
    monkeypatch.setattr(copy_link, "_tg_bot_api_module", lambda: api)
    kb = templates._copy_link_kb(URL, CHAT, USER)
    data = kb["inline_keyboard"][-1][0]["callback_data"]
    return tg, clock, data


def _cb(data: str) -> dict[str, Any]:
    return {"id": "q", "data": data, "from": {"id": USER}, "message": {"message_id": MID, "chat": {"id": CHAT}}}


async def test_copy_button_still_works_within_a_day(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, clock, data = _setup(monkeypatch)
    clock["now"] += 24 * 3600 - 1

    await copy_link._process_115copy_callback(_cb(data))

    assert tg.calls == [("answer", "已发送", False), ("send", f"🔗 复制链接：\n{URL}")]


async def test_expired_copy_button_only_alerts_and_keeps_the_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, clock, data = _setup(monkeypatch)
    clock["now"] += 24 * 3600 + 1

    await copy_link._process_115copy_callback(_cb(data))

    assert tg.calls == [("answer", "复制按钮已过期：链接就在这条消息里，长按正文复制", True)]
