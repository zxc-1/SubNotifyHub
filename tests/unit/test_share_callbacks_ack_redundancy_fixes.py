"""Share pick 回调：ACK/编辑冗余修复回归。

覆盖 review findings：
- M1：取消成功后不得同时 clear_keyboard + edit(空键盘)，只保留一次带空键盘的编辑。
- M2：cancel/correction 是瞬时操作，ACK 文案不得再说“处理中…”（改为静默停 spinner）；
       commit 是长耗时后台任务，保留“已收到，处理中…”toast。ACK 在查过待选记录以后才发（每次点击只应答一次）。
- L1：非本前缀回调（不可达路径）不得由 owner 再打一次“已忽略”ACK（dispatcher 负责非匹配 ACK）。
"""

from __future__ import annotations

from typing import Any

import pytest

from tg_bot.common import pick_ui
from tg_bot.features.share import callbacks


def _make_callback(data: str, *, user_id: int = 7) -> dict[str, Any]:
    return {
        "id": "cb-1",
        "data": data,
        "from": {"id": user_id},
        "message": {"message_id": 11, "chat": {"id": 42}},
    }


class _GuardContext:
    async def __aenter__(self) -> bool:
        return True

    async def __aexit__(self, *_a: Any) -> None:
        return None


class _GuardFactory:
    def guard(self, key: str, ttl_sec: float) -> _GuardContext:
        return _GuardContext()


async def _run_to_thread(func, /, *args, **kwargs):  # type: ignore[no-untyped-def]
    return func(*args, **kwargs)


def _install_owned_pending(monkeypatch: pytest.MonkeyPatch, answers: list[tuple[str, str]]) -> None:
    """待选记录归点按钮的人（chat 42 / user 7）；应答在查过记录以后才发。"""

    async def _answer(cbid: str, text: str) -> None:
        answers.append((cbid, text))

    async def _edit(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _ensure(**_kwargs: Any) -> Any:
        return _FakeProgress()

    async def _spawn(coro: Any, **_kwargs: Any) -> None:
        coro.close()

    pending = {"chat_id": 42, "user_id": 7, "candidates": [{"tmdb_id": 1001, "title": "Foo"}]}
    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", _GuardFactory())
    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "get_pending_choice", lambda tok: dict(pending), raising=False)
    monkeypatch.setattr(callbacks._deps(), "delete_pending_choice", lambda tok: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", _answer, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", _edit, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_send_message", _edit, raising=False)
    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(_ensure))
    monkeypatch.setattr(callbacks, "spawn_bg_task", _spawn)


class _FakeProgress:
    async def step(self, *_args: Any, **_kwargs: Any) -> None:
        return None


@pytest.mark.asyncio
async def test_parse_does_not_answer_before_the_pending_choice_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []

    async def _answer(cbid: str, text: str) -> None:
        answers.append((cbid, text))

    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", _answer, raising=False)

    ctx = await callbacks.parse_and_authorize_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:0"))

    assert ctx is not None and ctx.action == "0"
    assert answers == []


@pytest.mark.asyncio
async def test_commit_ack_keeps_processing_toast(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []
    _install_owned_pending(monkeypatch, answers)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:0"))

    assert answers == [("cb-1", "已收到，处理中…")]


@pytest.mark.asyncio
async def test_cancel_ack_is_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []
    _install_owned_pending(monkeypatch, answers)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:x"))

    assert answers == [("cb-1", "")]


@pytest.mark.asyncio
async def test_correction_ack_is_silent(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []
    _install_owned_pending(monkeypatch, answers)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:e"))

    assert answers == [("cb-1", "")]


@pytest.mark.asyncio
async def test_non_prefix_callback_returns_none_without_ack(monkeypatch: pytest.MonkeyPatch) -> None:
    answers: list[tuple[str, str]] = []

    async def _answer(cbid: str, text: str) -> None:
        answers.append((cbid, text))

    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", _answer, raising=False)

    result = await callbacks.parse_and_authorize_callback(_make_callback("other-prefix:tok:x"))

    assert result is None
    assert answers == []


@pytest.mark.asyncio
async def test_cancel_does_not_double_edit_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    cleared: list[tuple[int, int]] = []
    edits: list[str] = []

    async def _answer(cbid: str, text: str) -> None:
        return None

    async def _clear(chat_id: int, message_id: int) -> None:
        cleared.append((chat_id, message_id))

    async def _edit(chat_id: int, message_id: int, text: str, **_k: Any) -> None:
        edits.append(text)

    monkeypatch.setattr(callbacks, "CALLBACK_GUARD", _GuardFactory())
    monkeypatch.setattr(callbacks.asyncio, "to_thread", _run_to_thread)
    monkeypatch.setattr(callbacks._deps(), "init_db", lambda: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "get_pending_choice", lambda tok: {"chat_id": 42, "user_id": 7}, raising=False)
    monkeypatch.setattr(callbacks._deps(), "delete_pending_choice", lambda tok: None, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_answer_callback", _answer, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_clear_keyboard", _clear, raising=False)
    monkeypatch.setattr(callbacks._deps(), "tg_edit_message_kb", _edit, raising=False)

    await callbacks.process_pick_callback(_make_callback(f"{pick_ui.CB_PREFIX}tok:x"))

    assert cleared == []
    assert edits == ["❌ 已取消"]
