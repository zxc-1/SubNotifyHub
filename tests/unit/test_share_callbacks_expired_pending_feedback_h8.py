from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from tg_bot.features.share import callbacks as cb


def _ctx(**kw: Any) -> SimpleNamespace:
    base = dict(chat_id=1, message_id=2, user_id=3, token="tok", data="x", callback_id="cbid", action="0")
    base.update(kw)
    return SimpleNamespace(**base)


def _install_deps(monkeypatch, *, pending: dict | None) -> dict[str, Any]:
    calls: dict[str, Any] = {"clear": [], "edit_kb": [], "worker": 0}

    async def _clear(chat_id: int, message_id: int) -> None:
        calls["clear"].append((chat_id, message_id))

    async def _edit_kb(chat_id: int, message_id: int, text: str, **k: Any) -> None:
        calls["edit_kb"].append((chat_id, message_id, text))

    def _get_pending(token: str) -> dict | None:
        return pending

    async def _answer(cbid: str, text: str, *args: Any) -> None:
        calls.setdefault("answers", []).append(text)

    deps = SimpleNamespace(
        init_db=lambda: None,
        get_pending_choice=_get_pending,
        delete_pending_choice=lambda t: None,
        tg_answer_callback=_answer,
        tg_clear_keyboard=_clear,
        tg_edit_message_kb=_edit_kb,
        tg_edit_message=_edit_kb,
    )
    monkeypatch.setattr(cb, "_deps", lambda: deps)
    return calls


@pytest.mark.asyncio
async def test_missing_pending_gives_visible_expiry_feedback(monkeypatch) -> None:
    """H8: 过期/已处理的候选按钮被点时，必须给用户可见文案，而非静默清键盘。"""
    calls = _install_deps(monkeypatch, pending=None)

    async def _worker(item: dict) -> str:
        calls["worker"] += 1
        return "worked"

    ctx = _ctx()
    result = await cb._with_pending_choice(ctx, action_name="commit", guard_ttl_sec=None, worker=_worker)

    assert result is None
    assert calls["worker"] == 0
    edit_texts = [t for _c, _m, t in calls["edit_kb"]]
    assert any("过期" in t or "重新" in t for t in edit_texts), f"expected visible expiry text, got edits={calls['edit_kb']}, clears={calls['clear']}"


@pytest.mark.asyncio
async def test_present_pending_runs_worker(monkeypatch) -> None:
    """回归保护：pending 存在且 owner 匹配时仍正常执行 worker。"""
    calls = _install_deps(monkeypatch, pending={"chat_id": 1, "user_id": 3})

    async def _worker(item: dict) -> str:
        calls["worker"] += 1
        return "worked"

    ctx = _ctx()
    result = await cb._with_pending_choice(ctx, action_name="commit", guard_ttl_sec=None, worker=_worker)

    assert result == "worked"
    assert calls["worker"] == 1
