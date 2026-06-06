from __future__ import annotations

import asyncio

import pytest

from tg_bot.common.progress import TgProgressMessage

pytestmark = pytest.mark.asyncio


async def test_progress_set_does_not_cache_text_before_successful_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_edit(_chat_id: int, _message_id: int, text: str) -> None:
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("telegram transient failure")

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", fake_edit)
    progress = TgProgressMessage(
        chat_id=1,
        message_id=2,
        title="任务",
        job_id="",
        _created_ms=0,
        _last_edit_ms=0,
        _last_text="",
        _lock=asyncio.Lock(),
    )

    await progress.set("处理中", throttle_ms=0)
    await progress.set("处理中", throttle_ms=0)

    assert len(calls) == 2
    assert progress._last_text == calls[-1]


async def test_progress_set_with_kb_does_not_cache_text_before_successful_edit(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_edit(_chat_id: int, _message_id: int, text: str, *, reply_markup=None) -> None:
        del reply_markup
        calls.append(text)
        if len(calls) == 1:
            raise RuntimeError("telegram transient failure")

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_kb", fake_edit)
    progress = TgProgressMessage(
        chat_id=1,
        message_id=2,
        title="任务",
        job_id="",
        _created_ms=0,
        _last_edit_ms=0,
        _last_text="",
        _lock=asyncio.Lock(),
    )

    await progress.set_with_kb("处理中", {"inline_keyboard": []}, throttle_ms=0)
    await progress.set_with_kb("处理中", {"inline_keyboard": []}, throttle_ms=0)

    assert len(calls) == 2
    assert progress._last_text == calls[-1]
