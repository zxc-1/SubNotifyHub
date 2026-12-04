"""115 离线目录选择：提交 / 取消只执行一次，翻页等导航不会把清单画回已经提交的消息上。

提交 / 取消在第一个 await 之前就结束会话，并发的第二下只回「已处理过」（这里钉住这个行为）。
导航在等 115 目录列表时用户点了提交：以前导航回来以后把目录清单画回去，盖掉「正在提交…」或回执。

会话管理器、回调入口、CALLBACK_GUARD 用真实实现；只替换 Telegram 接口、115 目录列表和离线提交。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Optional

import pytest

from tg_bot.common.outmsg import TgOutMessage
from tg_bot.common.session_manager import SessionManager
from tg_bot.features.cloud115 import offdir_picker

pytestmark = pytest.mark.asyncio

CHAT, USER, MID = 10, 20, 30
URLS = ["magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"]
HANDLED = "已处理过，无需再点"


class _Tg:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def answer(self, qid: str, text: Any, *args: Any) -> None:
        self.calls.append(("answer", qid, str(text)))

    async def edit_kb(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", str(text)))
        return True

    async def edit(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        self.calls.append(("edit", str(text)))
        return True

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear",))

    async def send(self, chat_id: int, text: Any, reply_markup: Any = None) -> None:
        self.calls.append(("send", str(text)))

    async def send_ret(self, chat_id: int, text: Any, reply_markup: Any = None) -> int:
        self.calls.append(("send", str(text)))
        return 99

    def answers(self, qid: str) -> list[str]:
        return [c[2] for c in self.calls if c[0] == "answer" and c[1] == qid]

    def edits(self) -> list[str]:
        return [c[1] for c in self.calls if c[0] == "edit"]


def _setup(monkeypatch: pytest.MonkeyPatch) -> tuple[_Tg, SessionManager, list[tuple[list[str], Optional[int]]], str]:
    tg, sm = _Tg(), SessionManager()
    submits: list[tuple[list[str], Optional[int]]] = []
    monkeypatch.setattr(sm, "_use_sqlite", lambda: False)
    monkeypatch.setattr(offdir_picker, "SESSION_MANAGER", sm)
    api = SimpleNamespace(
        tg_answer_callback=tg.answer,
        tg_edit_message_kb=tg.edit_kb,
        tg_edit_message=tg.edit,
        tg_clear_keyboard=tg.clear,
        tg_send_message=tg.send,
        tg_send_message_ret=tg.send_ret,
    )
    monkeypatch.setattr(offdir_picker, "_tg_bot_api_module", lambda: api)
    monkeypatch.setattr(offdir_picker, "_persistence_module", lambda: SimpleNamespace(current_cloud115_cookie=lambda: "cookie"))

    async def _folders(**_kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        return [{"cid": 5, "name": "电影"}], 1

    async def _submit(chat_id: int, urls: list[str], *, wp_path_id_override: Optional[int] = None, user_id: int = 0) -> list[TgOutMessage]:
        submits.append((list(urls), wp_path_id_override))
        return [TgOutMessage("✅ 已提交离线任务")]

    monkeypatch.setattr(offdir_picker, "fetch_child_folders", _folders)
    monkeypatch.setattr(offdir_picker, "_offline_submit_module", lambda: SimpleNamespace(handle_cloud115_offline=_submit))
    token = sm.create(
        offdir_picker.OFFDIR_SCOPE,
        chat_id=CHAT,
        user_id=USER,
        message_id=MID,
        data={"urls": list(URLS), "stack": [{"cid": 0, "name": "根目录"}], "name_map": {}, "offset": 0, "page": 20},
        ttl_sec=600,
    )
    return tg, sm, submits, token


def _cb(action: str, token: str, *, qid: str = "q", extra: str = "") -> dict[str, Any]:
    data = f"{offdir_picker._offdir_cb_prefix()}{action}:{token}{extra}"
    return {"id": qid, "data": data, "from": {"id": USER}, "message": {"message_id": MID, "chat": {"id": CHAT}}}


async def _tap(cb: dict[str, Any]) -> None:
    await asyncio.wait_for(offdir_picker._process_115offdir_callback_impl(cb), timeout=10)


@pytest.mark.parametrize(("first", "second"), [("default", "pick"), ("pick", "default"), ("default", "cancel"), ("cancel", "pick")])
async def test_submit_and_cancel_are_mutually_exclusive(monkeypatch: pytest.MonkeyPatch, first: str, second: str) -> None:
    tg, _sm, submits, token = _setup(monkeypatch)
    entered, gate = asyncio.Event(), asyncio.Event()
    real_clear = tg.clear

    async def _slow_clear(chat_id: int, message_id: int) -> None:
        # 第一下拿着锁、停在收起键盘上（提交 / 取消都先收起键盘）
        entered.set()
        await asyncio.wait_for(gate.wait(), timeout=5)
        await real_clear(chat_id, message_id)

    monkeypatch.setattr(tg, "clear", _slow_clear)
    monkeypatch.setattr(offdir_picker._tg_bot_api_module(), "tg_clear_keyboard", _slow_clear)

    task = asyncio.create_task(_tap(_cb(first, token, qid="first")))
    await asyncio.wait_for(entered.wait(), timeout=5)
    await _tap(_cb(second, token, qid="second"))
    gate.set()
    await task

    # 第一下在第一个 await 之前就结束了会话：第二下只回「已处理过」，不再执行
    assert tg.answers("second") == [HANDLED]
    assert len(submits) == (0 if first == "cancel" else 1)


@pytest.mark.parametrize("late", ["default", "pick", "cancel", "next"])
async def test_late_tap_after_submit_only_answers_handled(monkeypatch: pytest.MonkeyPatch, late: str) -> None:
    tg, _sm, submits, token = _setup(monkeypatch)

    await _tap(_cb("default", token, qid="first"))
    edits_before = list(tg.edits())
    await _tap(_cb(late, token, qid="late"))

    assert tg.answers("late") == [HANDLED]
    assert tg.edits() == edits_before
    assert len(submits) == 1


async def test_navigation_in_flight_does_not_redraw_over_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _sm, submits, token = _setup(monkeypatch)
    entered, gate = asyncio.Event(), asyncio.Event()

    async def _slow_folders(**_kwargs: Any) -> tuple[list[dict[str, Any]], int]:
        entered.set()
        await asyncio.wait_for(gate.wait(), timeout=5)
        return [{"cid": 5, "name": "电影"}], 1

    monkeypatch.setattr(offdir_picker, "fetch_child_folders", _slow_folders)

    nav = asyncio.create_task(_tap(_cb("next", token, qid="nav")))
    await asyncio.wait_for(entered.wait(), timeout=5)
    monkeypatch.setattr(offdir_picker, "fetch_child_folders", _slow_folders)
    await _tap(_cb("default", token, qid="submit"))
    gate.set()
    await nav

    assert len(submits) == 1
    assert tg.edits()[-1] == "✅ 已提交离线任务"
    assert not any(text.startswith("📂 请选择本次离线任务保存目录") for text in tg.edits())
