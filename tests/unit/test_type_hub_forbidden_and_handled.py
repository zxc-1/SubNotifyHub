"""type_hub 类型汇总卡：别人点的、取消以后晚到的点击，都不再改发起人的卡片。

- 别人点：以前回「无权限」后把整张卡片改成「❌ 无权限：该按钮只允许原发送者操作」并清掉按钮，发起人没法再选。
  现在只弹窗提示。
- 取消（会话被删）以后晚到的点击：以前按过期处理，把「❌ 已取消」改成「⏳ 会话已过期」。现在只回「已处理过」。
- 真过期：照旧提示并把卡片改成过期。

会话管理器用真实实现（不落 SQLite），只替换 Telegram 接口。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from tg_bot.common.session_manager import SessionManager
from tg_bot.features.type_hub import type_hub_usecase as usecase

pytestmark = pytest.mark.asyncio

CHAT, USER, MID = 1, 2, 5


class _Tg:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def answer(self, cbid: str, text: Any, show_alert: bool = False) -> None:
        self.calls.append(("answer", cbid, str(text), show_alert))

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear", chat_id, message_id))

    async def edit_clear(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        self.calls.append(("edit_clear", chat_id, message_id, str(text)))
        return True


def _setup(monkeypatch: pytest.MonkeyPatch) -> tuple[_Tg, SessionManager]:
    tg = _Tg()
    sm = SessionManager()
    monkeypatch.setattr(sm, "_use_sqlite", lambda: False)
    monkeypatch.setattr(usecase, "SESSION_MANAGER", sm)
    monkeypatch.setattr(usecase, "tg_answer_callback", tg.answer)
    monkeypatch.setattr(usecase, "tg_clear_keyboard", tg.clear)
    monkeypatch.setattr(usecase, "tg_edit_message_clear_kb", tg.edit_clear)
    return tg, sm


def _cb(action: str, tok: str, *, user_id: int = USER) -> dict[str, Any]:
    data = f"{usecase._type_hub_cb_prefix()}{action}:{tok}"
    return {"data": data, "id": "cb-1", "from": {"id": user_id}, "message": {"chat": {"id": CHAT}, "message_id": MID}}


@pytest.mark.parametrize("action", ["offline", "share", "close"])
async def test_someone_elses_tap_only_alerts(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    tg, sm = _setup(monkeypatch)
    sm.create(usecase._SCOPE, chat_id=CHAT, user_id=USER, message_id=MID, data={"offline_urls": ["magnet:?xt=urn:btih:x"]}, token="TOK1")

    await usecase.process_type_hub_callback(_cb(action, "TOK1", user_id=999))

    assert tg.calls == [("answer", "cb-1", "无权限：该按钮只允许原发送者操作", True)]
    item = sm.get_item(usecase._SCOPE, "TOK1", touch=False)
    assert item is not None and not item.data.get("done")


async def test_tap_after_close_answers_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, sm = _setup(monkeypatch)
    sm.create(usecase._SCOPE, chat_id=CHAT, user_id=USER, message_id=MID, data={}, token="TOK1")

    await usecase.process_type_hub_callback(_cb("close", "TOK1"))
    tg.calls.clear()
    await usecase.process_type_hub_callback(_cb("offline", "TOK1"))

    assert tg.calls == [("answer", "cb-1", "已处理过，无需再点", False)]


async def test_expired_card_still_says_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _sm = _setup(monkeypatch)

    await usecase.process_type_hub_callback(_cb("offline", "GONE"))

    assert tg.calls == [
        ("answer", "cb-1", "会话已过期，请重新发送链接", False),
        ("clear", CHAT, MID),
        ("edit_clear", CHAT, MID, "⏳ 会话已过期，请重新发送链接"),
    ]
