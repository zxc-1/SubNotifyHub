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


# 最终回执（done_ok / done_fail / finish_with_kb）：只写一次，编辑结果说不准就改发；写完以后进度更新不再改这条消息。
# done_ok / done_fail 的回执不挂进度标题：标题都是「⏳ …中」这种进行时，挂在「✅ / ❌」结果上面像是还没完。

_FINAL_NOW_MS = 10_000


def _final_progress(monkeypatch: pytest.MonkeyPatch, *, message_id: int = 2) -> TgProgressMessage:
    monkeypatch.setattr("tg_bot.common.progress._now_ms", lambda: _FINAL_NOW_MS)
    return TgProgressMessage(
        chat_id=1,
        message_id=message_id,
        title="任务",
        job_id="",
        _created_ms=_FINAL_NOW_MS - 3_000,
        _last_edit_ms=0,
        _last_text="",
        _lock=asyncio.Lock(),
    )


def _record_edits(monkeypatch: pytest.MonkeyPatch, *, result: object = True) -> tuple[list[str], list[tuple[str, object]]]:
    clears: list[str] = []
    kb_edits: list[tuple[str, object]] = []

    async def fake_clear(_chat_id: int, _message_id: int, text: str):
        clears.append(text)
        return result

    async def fake_kb(_chat_id: int, _message_id: int, text: str, *, reply_markup=None):
        kb_edits.append((text, reply_markup))
        return result

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", fake_clear)
    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_kb", fake_kb)
    return clears, kb_edits


def _record_resend(monkeypatch: pytest.MonkeyPatch, *, new_message_id: int | None = 77) -> tuple[list[tuple[str, object]], list[tuple[int, int]]]:
    sends: list[tuple[str, object]] = []
    deletes: list[tuple[int, int]] = []

    async def fake_send(_chat_id: int, text: str, reply_markup=None):
        sends.append((text, reply_markup))
        return new_message_id

    async def fake_delete(chat_id: int, message_id: int) -> None:
        deletes.append((chat_id, message_id))

    async def unexpected_port_send(*_args, **_kwargs):
        raise AssertionError("回执改发应当走 tg_bot.common.progress.tg_send_message_ret（测试替换的是它）")

    monkeypatch.setattr("tg_bot.common.progress.tg_send_message_ret", fake_send)
    monkeypatch.setattr("ports.tg_bot_api.tg_send_message_ret", unexpected_port_send)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", fake_delete)
    return sends, deletes


async def test_done_ok_resends_and_deletes_original_when_final_edit_result_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch, result=None)
    sends, deletes = _record_resend(monkeypatch)

    result = await progress.done_ok("已完成")

    final_text = "✅ 已完成\n总耗时：3s"
    assert clears == [final_text]
    assert kb_edits == []
    assert sends == [(final_text, None)]
    assert deletes == [(1, 2)]
    assert result == 77
    assert progress.message_id == 77


async def test_done_ok_keeps_message_when_final_edit_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, _kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch)

    result = await progress.done_ok("已完成")

    assert clears == ["✅ 已完成\n总耗时：3s"]
    assert sends == []
    assert deletes == []
    assert result == 2
    assert progress.message_id == 2


async def test_progress_updates_after_final_receipt_do_not_touch_message(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch)
    _record_resend(monkeypatch)

    await progress.done_ok("已完成")
    await progress.set("仍在处理中…", throttle_ms=0)
    await progress.set_with_kb("仍在处理中…", {"inline_keyboard": [[{"text": "取消", "callback_data": "x"}]]}, throttle_ms=0)
    await progress.step(2, 3, "下一步", throttle_ms=0)
    await progress.info("预算提示")

    assert clears == ["✅ 已完成\n总耗时：3s"]
    assert kb_edits == []


async def test_second_final_receipt_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch)
    sends, _deletes = _record_resend(monkeypatch)

    await progress.done_ok("已完成")
    second = await progress.done_fail("失败了")
    third = await progress.finish_with_kb("另一条结果", {"inline_keyboard": [[{"text": "返回", "callback_data": "back"}]]})

    assert second is None
    assert third is None
    assert clears == ["✅ 已完成\n总耗时：3s"]
    assert kb_edits == []
    assert sends == []


@pytest.mark.parametrize("late_kind", ["set", "set_with_kb"])
async def test_progress_update_queued_behind_final_receipt_is_dropped(monkeypatch: pytest.MonkeyPatch, late_kind: str) -> None:
    progress = _final_progress(monkeypatch)
    _record_resend(monkeypatch)
    applied: list[str] = []
    gate = asyncio.Event()
    calls = 0

    async def slow_clear(_chat_id: int, _message_id: int, text: str) -> bool:
        nonlocal calls
        calls += 1
        if calls == 1:
            await gate.wait()
        applied.append(text)  # 记的是 Telegram 实际改成的顺序
        return True

    async def fake_kb(_chat_id: int, _message_id: int, text: str, *, reply_markup=None) -> bool:
        applied.append("kb:" + text)
        return True

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", slow_clear)
    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_kb", fake_kb)

    # 心跳正在编辑（拿着锁、请求还没回来）；回执排在它后面；又一次进度更新排在回执后面。
    first = asyncio.create_task(progress.set("进度A", throttle_ms=0))
    await asyncio.sleep(0)
    final = asyncio.create_task(progress.done_ok("已完成"))
    await asyncio.sleep(0)
    if late_kind == "set":
        late = asyncio.create_task(progress.set("进度B", throttle_ms=0))
    else:
        late = asyncio.create_task(progress.set_with_kb("进度B", {"inline_keyboard": [[{"text": "取消", "callback_data": "x"}]]}, throttle_ms=0))
    await asyncio.sleep(0)
    gate.set()
    await asyncio.gather(first, final, late)

    assert applied == ["任务\n\n进度A", "✅ 已完成\n总耗时：3s"]


async def test_finish_with_kb_resends_with_keyboard_when_final_edit_result_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch, result=None)
    sends, deletes = _record_resend(monkeypatch)
    keyboard = {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:t:115"}]]}

    result = await progress.finish_with_kb("✅ 获取成功\n🔗 链接:\nhttps://example.test/s/1", keyboard)

    final_text = "任务\n\n✅ 获取成功\n🔗 链接:\nhttps://example.test/s/1"
    assert clears == []
    assert kb_edits == [(final_text, keyboard)]
    assert sends == [(final_text, keyboard)]
    assert deletes == [(1, 2)]
    assert result == 77


async def test_finish_with_kb_keeps_message_and_keyboard_when_final_edit_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch)
    keyboard = {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:t:115"}]]}

    result = await progress.finish_with_kb("✅ 获取成功", keyboard)

    assert clears == []
    assert kb_edits == [("任务\n\n✅ 获取成功", keyboard)]
    assert sends == []
    assert deletes == []
    assert result == 2


async def test_finish_with_kb_without_title_writes_body_verbatim_and_resends_same_text(monkeypatch: pytest.MonkeyPatch) -> None:
    # 结果本身就是一页完整内容（HDHive 链接页）：不要在「✅ 获取成功」上面再挂「⏳ 获取资源链接中」。
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch, result=None)
    sends, deletes = _record_resend(monkeypatch)
    keyboard = {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:t:quark"}]]}

    result = await progress.finish_with_kb("  ✅ 获取成功\n🔗 链接:\nhttps://example.test/s/1\n", keyboard, keep_title=False)

    final_text = "✅ 获取成功\n🔗 链接:\nhttps://example.test/s/1"
    assert clears == []
    assert kb_edits == [(final_text, keyboard)]
    assert sends == [(final_text, keyboard)]
    assert deletes == [(1, 2)]
    assert result == 77


async def test_finish_with_kb_without_title_falls_back_to_title_when_body_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    # Telegram 不接受空消息：没有正文时仍写标题。
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch)

    result = await progress.finish_with_kb("  \n", None, keep_title=False)

    assert clears == []
    assert kb_edits == [("任务", None)]
    assert sends == []
    assert deletes == []
    assert result == 2


async def test_final_edit_exception_counts_as_unclear_and_resends(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    _clears, kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch)

    async def broken_clear(_chat_id: int, _message_id: int, _text: str) -> bool:
        raise ConnectionResetError("connection reset by peer")

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", broken_clear)

    result = await progress.done_fail("后台提交失败：网络错误")

    final_text = "❌ 后台提交失败：网络错误\n总耗时：3s"
    assert kb_edits == []
    assert sends == [(final_text, None)]
    assert deletes == [(1, 2)]
    assert result == 77
    assert progress.message_id == 77


async def test_final_receipt_without_placeholder_sends_fresh_message(monkeypatch: pytest.MonkeyPatch) -> None:
    # 占位消息当初没发出去（message_id=0）：以前 done_* 直接什么都不做，用户看不到任何结果。
    progress = _final_progress(monkeypatch, message_id=0)
    clears, kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch, new_message_id=55)

    result = await progress.done_fail("后台提交失败：网络错误")

    assert clears == []
    assert kb_edits == []
    assert sends == [("❌ 后台提交失败：网络错误\n总耗时：3s", None)]
    assert deletes == []
    assert result == 55
    assert progress.message_id == 55


async def test_failed_final_receipt_still_blocks_later_progress_updates(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch, result=None)
    sends, deletes = _record_resend(monkeypatch, new_message_id=None)

    result = await progress.done_ok("已完成")
    await progress.set("仍在处理中…", throttle_ms=0)

    final_text = "✅ 已完成\n总耗时：3s"
    assert result is None
    # 改发失败后回执自己再编辑一次原消息（同样的文本）；之后的进度更新不再改这条消息
    assert clears == [final_text, final_text]
    assert kb_edits == []
    assert sends == [(final_text, None)]
    assert deletes == []
    assert progress.message_id == 2


async def test_heartbeat_stops_after_final_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, _kb_edits = _record_edits(monkeypatch)
    _record_resend(monkeypatch)

    task, stop = progress.start_heartbeat(interval_sec=0.01, hint="仍在处理中…")
    try:
        await progress.done_ok("已完成")
        # 用 asyncio.wait：它超时不取消任务。wait_for 超时会取消任务，而 _beat 吞掉取消正常返回，测不出心跳停没停。
        done, _pending = await asyncio.wait({task}, timeout=1.0)
    finally:
        stop.set()
        if not task.done():
            task.cancel()
            await task

    assert task in done
    assert clears == ["✅ 已完成\n总耗时：3s"]


@pytest.mark.parametrize(
    ("method", "final_text"),
    [("done_ok", "✅ 已完成\n总耗时：3s"), ("done_fail", "❌ 已完成\n总耗时：3s")],
    ids=["ok", "fail"],
)
async def test_final_receipt_drops_in_progress_title(monkeypatch: pytest.MonkeyPatch, method: str, final_text: str) -> None:
    progress = _final_progress(monkeypatch)
    progress.title = "⏳ 115 分享处理中"
    clears, kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch)

    await getattr(progress, method)("已完成")

    assert clears == [final_text]
    assert kb_edits == [] and sends == [] and deletes == []


async def test_done_fail_with_keyboard_keeps_buttons(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch)
    sends, deletes = _record_resend(monkeypatch)
    keyboard = {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:t:quark"}]]}

    result = await progress.done_fail("处理失败：网络错误", reply_markup=keyboard)

    assert kb_edits == [("❌ 处理失败：网络错误\n总耗时：3s", keyboard)]
    assert clears == [] and sends == [] and deletes == []
    assert result == 2


async def test_done_fail_with_keyboard_resends_with_buttons_when_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    progress = _final_progress(monkeypatch)
    clears, kb_edits = _record_edits(monkeypatch, result=None)
    sends, deletes = _record_resend(monkeypatch)
    keyboard = {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:t:quark"}]]}

    result = await progress.done_fail("处理失败：网络错误", reply_markup=keyboard)

    assert kb_edits == [("❌ 处理失败：网络错误\n总耗时：3s", keyboard)]
    assert sends == [("❌ 处理失败：网络错误\n总耗时：3s", keyboard)]
    assert deletes == [(1, 2)]
    assert clears == []
    assert result == 77
