"""Share commit 首步进度可见性修复（L2）。

问题：`_ensure_commit_progress` 先 `ensure()`（编辑消息 → 刷新 _last_edit_ms），
紧接着 `step(1,5,...)` 默认 throttle_ms=900，距上次编辑 <900ms 被直接节流吞掉，
用户永远看不到「第1/5步」，可见进度从「2/5」开始，与代码意图不符。

修复：
- `TgProgressMessage.step()` 支持可选 throttle_ms 并透传给 set()；
- commit 首步以 throttle_ms=0 渲染，保证 1→5 连续可见。
"""

from __future__ import annotations

import asyncio
import time

import pytest

from tg_bot.common.progress import TgProgressMessage

pytestmark = pytest.mark.asyncio


async def test_step_forwards_throttle_ms_and_renders_right_after_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_edit(_chat_id: int, _message_id: int, text: str) -> bool:
        calls.append(text)
        return True

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", fake_edit)

    # 模拟 ensure 刚成功编辑：_last_edit_ms 为当前时间（节流窗口内）。
    progress = TgProgressMessage(
        chat_id=1,
        message_id=2,
        title="⏳ 处理中",
        job_id="job-1",
        _created_ms=0,
        _last_edit_ms=int(time.time() * 1000),
        _last_text="任务\n\n启动中",
        _lock=asyncio.Lock(),
    )

    # 默认 throttle：紧接编辑后被吞（不渲染）。
    await progress.step(1, 5, "默认节流步骤", ok=True)
    assert calls == []

    # throttle_ms=0：强制渲染首步。
    await progress.step(1, 5, "首步可见", ok=True, throttle_ms=0)
    assert len(calls) == 1
    assert "第1/5步" in calls[0]
