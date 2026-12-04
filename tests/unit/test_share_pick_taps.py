"""分享选择（候选按钮 / 取消 / 纠错）的点击应答和消息去留。

以前一收到点击就先应答（提交回「已收到，处理中…」，取消 / 纠错不出字），再查待选记录：
- 别人点的：把发起人的候选消息改成「❌ 无权限」并清掉按钮，发起人没法再选；点的人只看到「处理中」。
- 提交 / 取消以后晚到的点击（连点，轮询模式排在后面的那下）：记录已删，把进度消息或「❌ 已取消」改成「该选择已过期或已处理」。
- 取消和提交各拿各的锁：webhook 并发时两个都能执行，取消了照样订阅。
现在先查记录再应答，每次点击只应答一次。

只替换 Telegram 接口、待选记录存储、进度消息和后台任务；回调处理和 CALLBACK_GUARD 用真实实现。
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest

from tg_bot.common import pick_ui
from tg_bot.features.share import callbacks

pytestmark = pytest.mark.asyncio

CHAT, USER, MID = 42, 7, 11
TOKEN = "tok"
HANDLED = "已处理过，无需再点"
FORBID = "无权限：只有发起人能选择"
EXPIRED_TOAST = "该选择已过期或已处理"
EXPIRED_TEXT = "⏱️ 该选择已过期或已处理，请重新发送分享链接再识别后选择。"


class _Tg:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def answer(self, cbid: str, text: Any, *args: Any) -> None:
        self.calls.append(("answer", cbid, str(text), bool(args[0]) if args else False))

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", str(text)))
        return True

    def answers(self, cbid: Optional[str] = None) -> list[tuple]:
        return [c for c in self.calls if c[0] == "answer" and (cbid is None or c[1] == cbid)]

    def edits(self) -> list[str]:
        return [c[1] for c in self.calls if c[0] == "edit"]


class _Pending:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.deleted: list[str] = []

    def add(self) -> None:
        self.rows[TOKEN] = {
            "chat_id": CHAT,
            "user_id": USER,
            "share_url": "https://115.com/s/demo",
            "share_code": "sc1",
            "receive_code": "rc1",
            "season": None,
            "candidates": [{"tmdb_id": 1001, "title": "Foo", "media_type": "movie", "year": 2024}],
        }

    def get(self, token: str) -> Optional[dict[str, Any]]:
        row = self.rows.get(token)
        return dict(row) if row else None

    def delete(self, token: str) -> None:
        self.deleted.append(token)
        self.rows.pop(token, None)


class _Progress:
    def __init__(self) -> None:
        self.steps: list[str] = []

    async def step(self, idx: int, total: int, desc: str, *, ok: Any = None, throttle_ms: int = 900) -> None:
        self.steps.append(desc)

    async def done_fail(self, desc: str) -> None:
        self.steps.append(f"fail:{desc}")


def _setup(monkeypatch: pytest.MonkeyPatch) -> tuple[_Tg, _Pending, list[str]]:
    tg, pending, jobs = _Tg(), _Pending(), []
    pending.add()
    deps = callbacks._deps()
    monkeypatch.setattr(callbacks, "_HANDLED", {}, raising=False)
    monkeypatch.setattr(deps, "init_db", lambda: None, raising=False)
    monkeypatch.setattr(deps, "get_pending_choice", pending.get, raising=False)
    monkeypatch.setattr(deps, "delete_pending_choice", pending.delete, raising=False)
    monkeypatch.setattr(deps, "tg_answer_callback", tg.answer, raising=False)
    monkeypatch.setattr(deps, "tg_edit_message_kb", tg.edit, raising=False)

    async def _ensure(**kwargs: Any) -> _Progress:
        tg.calls.append(("edit", "⏳ 处理中（进度消息）"))
        return _Progress()

    async def _spawn(coro: Any, **kwargs: Any) -> None:
        jobs.append(str(kwargs.get("name") or ""))
        coro.close()

    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(_ensure))
    monkeypatch.setattr(callbacks, "spawn_bg_task", _spawn)
    return tg, pending, jobs


def _cb(action: str, *, user_id: int = USER, qid: str = "q") -> dict[str, Any]:
    return {"id": qid, "data": f"{pick_ui.CB_PREFIX}{TOKEN}:{action}", "from": {"id": user_id}, "message": {"message_id": MID, "chat": {"id": CHAT}}}


async def _tap(action: str, **kwargs: Any) -> None:
    await asyncio.wait_for(callbacks.process_pick_callback(_cb(action, **kwargs)), timeout=10)


@pytest.mark.parametrize("action", ["0", "x", "e"], ids=["commit", "cancel", "correction"])
async def test_someone_elses_tap_only_alerts_and_keeps_the_picker(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    tg, pending, jobs = _setup(monkeypatch)

    await _tap(action, user_id=999)

    assert tg.calls == [("answer", "q", FORBID, True)]
    assert TOKEN in pending.rows and jobs == []
    await _tap("0", qid="owner")
    assert tg.answers("owner") == [("answer", "owner", "已收到，处理中…", False)]
    assert len(jobs) == 1 and jobs[0].startswith("tg_share_pick_commit:")


@pytest.mark.parametrize(
    ("first", "late"),
    [("0", "0"), ("0", "x"), ("x", "x"), ("x", "0")],
    ids=["commit-commit", "commit-cancel", "cancel-cancel", "cancel-commit"],
)
async def test_late_tap_after_commit_or_cancel_only_answers_handled(monkeypatch: pytest.MonkeyPatch, first: str, late: str) -> None:
    tg, pending, jobs = _setup(monkeypatch)

    await _tap(first, qid="first")
    edits_before, jobs_before = list(tg.edits()), list(jobs)
    await _tap(late, qid="late")

    assert tg.answers("late") == [("answer", "late", HANDLED, False)]
    assert tg.edits() == edits_before
    assert jobs == jobs_before
    assert pending.deleted == [TOKEN]


async def test_late_tap_after_handled_from_someone_else_also_answers_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, _jobs = _setup(monkeypatch)

    await _tap("0", qid="first")
    await _tap("x", user_id=999, qid="late")

    assert tg.answers("late") == [("answer", "late", HANDLED, False)]


async def test_never_handled_missing_choice_still_shows_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, pending, _jobs = _setup(monkeypatch)
    pending.rows.clear()

    await _tap("0")

    assert tg.calls == [("answer", "q", EXPIRED_TOAST, False), ("edit", EXPIRED_TEXT)]


@pytest.mark.parametrize(("action", "ack", "edits"), [("0", "已收到，处理中…", ["⏳ 处理中（进度消息）"]), ("x", "", ["❌ 已取消"])], ids=["commit", "cancel"])
async def test_owner_tap_is_answered_once_before_the_work(monkeypatch: pytest.MonkeyPatch, action: str, ack: str, edits: list[str]) -> None:
    tg, _pending, _jobs = _setup(monkeypatch)

    await _tap(action)

    assert tg.answers() == [("answer", "q", ack, False)]
    assert tg.calls[0] == ("answer", "q", ack, False)
    assert tg.edits() == edits


async def test_correction_owner_tap_is_answered_silently(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, pending, _jobs = _setup(monkeypatch)

    await _tap("e")

    assert tg.answers() == [("answer", "q", "", False)]
    assert TOKEN in pending.rows


@pytest.mark.parametrize("second", ["x", "0"], ids=["cancel", "commit"])
async def test_tap_while_commit_holds_the_choice_is_busy(monkeypatch: pytest.MonkeyPatch, second: str) -> None:
    """提交拿着锁（进度消息还在写）时再点取消或提交：回「处理中」，不执行；取消和提交共用一把锁。"""
    tg, pending, jobs = _setup(monkeypatch)
    entered, gate = asyncio.Event(), asyncio.Event()

    async def _slow_ensure(**kwargs: Any) -> _Progress:
        entered.set()
        await asyncio.wait_for(gate.wait(), timeout=5)
        return _Progress()

    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(_slow_ensure))

    first = asyncio.create_task(_tap("0", qid="first"))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        await _tap(second, qid="second")
        assert tg.answers("second") == [("answer", "second", "处理中，请勿重复点击", False)]
        assert "❌ 已取消" not in tg.edits()
    finally:
        gate.set()
        await first

    assert len(jobs) == 1
    assert pending.deleted == [TOKEN]


async def test_invalid_index_is_answered(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, pending, jobs = _setup(monkeypatch)

    await _tap("zz")

    assert tg.calls == [("answer", "q", "参数错误", False), ("edit", "❌ 参数错误：回调索引无效（已记录日志）")]
    assert TOKEN in pending.rows and jobs == []


async def test_handled_mark_lasts_thirty_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, _jobs = _setup(monkeypatch)
    clock = {"now": 1000.0}
    monkeypatch.setattr(callbacks, "_monotonic", lambda: clock["now"])

    await _tap("x", qid="first")
    clock["now"] += 1800
    await _tap("x", qid="at-1800")
    clock["now"] += 1
    await _tap("x", qid="at-1801")

    assert tg.answers("at-1800") == [("answer", "at-1800", HANDLED, False)]
    assert tg.answers("at-1801") == [("answer", "at-1801", EXPIRED_TOAST, False)]


async def test_marking_forgets_expired_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 0.0}
    handled: dict[str, float] = {}
    monkeypatch.setattr(callbacks, "_HANDLED", handled)
    monkeypatch.setattr(callbacks, "_monotonic", lambda: clock["now"])

    callbacks._mark_handled("a")
    clock["now"] = 1800.0
    callbacks._mark_handled("b")
    assert set(handled) == {"a", "b"}
    clock["now"] = 1801.0
    callbacks._mark_handled("c")
    assert set(handled) == {"b", "c"}
