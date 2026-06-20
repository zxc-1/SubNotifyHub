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
        return True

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
        return True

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


async def test_progress_set_with_kb_deduplicates_same_text_and_keyboard(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict | None]] = []

    async def fake_edit(_chat_id: int, _message_id: int, text: str, *, reply_markup=None) -> bool:
        calls.append((text, reply_markup))
        return True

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
    keyboard = {"inline_keyboard": [[{"text": "取消", "callback_data": "cancel"}]]}

    await progress.set_with_kb("处理中", keyboard, throttle_ms=0)
    await progress.set_with_kb("处理中", keyboard, throttle_ms=0)

    assert calls == [("任务\n\n处理中", keyboard)]


async def test_progress_set_does_not_cache_text_when_edit_result_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_edit(_chat_id: int, _message_id: int, text: str):
        calls.append(text)
        return None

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

    assert calls == ["任务\n\n处理中"]
    assert progress._last_text == ""


async def test_progress_ensure_does_not_cache_initial_text_when_reuse_edit_result_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_edit(_chat_id: int, _message_id: int, _text: str):
        return None

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", fake_edit)

    progress = await TgProgressMessage.ensure(
        chat_id=1,
        message_id=2,
        job_id="job-1",
        title="任务",
        initial="启动中",
    )

    assert progress.message_id == 2
    assert progress._last_text == ""


async def test_progress_ensure_does_not_cache_initial_text_when_send_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_send(_chat_id: int, _text: str):
        return None

    monkeypatch.setattr("tg_bot.common.progress.tg_send_message_ret", fake_send)

    progress = await TgProgressMessage.ensure(
        chat_id=1,
        message_id=None,
        job_id="job-1",
        title="任务",
        initial="启动中",
    )

    assert progress.message_id == 0
    assert progress._last_text == ""


async def test_tg_send_message_ret_stops_after_first_chunk_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_send_ops

    calls: list[str] = []

    monkeypatch.setattr(telegram_send_ops.core_api, "_coerce_text_and_markup", lambda text, reply_markup: (str(text), reply_markup), raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_split_tg_text", lambda _text: ["chunk-1", "chunk-2"], raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_audit_max_len", lambda: None, raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_needs_html_parse_mode", lambda _chunk: False, raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_audit_hash", lambda _text: "hash", raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_warn_ignored_html_parse_mode", lambda: None, raising=False)

    async def fake_call(_chat_id: int, _method: str, *, json_payload=None, **_kwargs):
        calls.append(str((json_payload or {}).get("text") or ""))
        return None

    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_call_json_ordered", fake_call, raising=False)

    message_id = await telegram_send_ops.tg_send_message_ret(123, "long text")

    assert message_id is None
    assert calls == ["chunk-1"]


async def test_tg_send_message_ret_returns_none_when_later_chunk_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_send_ops

    calls: list[str] = []

    monkeypatch.setattr(telegram_send_ops.core_api, "_coerce_text_and_markup", lambda text, reply_markup: (str(text), reply_markup), raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_split_tg_text", lambda _text: ["chunk-1", "chunk-2"], raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_audit_max_len", lambda: None, raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_needs_html_parse_mode", lambda _chunk: False, raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_audit_hash", lambda _text: "hash", raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_warn_ignored_html_parse_mode", lambda: None, raising=False)

    async def fake_call(_chat_id: int, _method: str, *, json_payload=None, **_kwargs):
        calls.append(str((json_payload or {}).get("text") or ""))
        if len(calls) == 1:
            return {"ok": True, "result": {"message_id": 101}}
        return {"ok": False, "error_code": 500, "description": "second chunk failed"}

    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_call_json_ordered", fake_call, raising=False)

    message_id = await telegram_send_ops.tg_send_message_ret(123, "long text")

    assert message_id is None
    assert calls == ["chunk-1", "chunk-2"]


async def test_tg_send_message_with_token_returns_none_when_later_chunk_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_bot.infra import telegram_send_ops

    calls: list[str] = []

    monkeypatch.setattr(telegram_send_ops.core_api, "_coerce_text_and_markup", lambda text, reply_markup: (str(text), reply_markup), raising=False)
    monkeypatch.setattr(telegram_send_ops.core_api, "_split_tg_text", lambda _text: ["chunk-1", "chunk-2"], raising=False)

    async def fake_call(_chat_id: int, _method: str, *, json_payload=None, **_kwargs):
        calls.append(str((json_payload or {}).get("text") or ""))
        if len(calls) == 1:
            return {"ok": True, "result": {"message_id": 101}}
        return {"ok": False, "error_code": 500, "description": "second chunk failed"}

    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_call_json_ordered", fake_call, raising=False)

    message_id = await telegram_send_ops.tg_send_message_with_token(123, "long text", token="bot-token")

    assert message_id is None
    assert calls == ["chunk-1", "chunk-2"]
