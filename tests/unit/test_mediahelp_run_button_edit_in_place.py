from __future__ import annotations

import asyncio

import tg_bot.features.mediahelp.handlers as handlers


def _patch_common(monkeypatch, *, execute_ok: bool = True, execute_result: tuple[bool, str] = (True, "ok")) -> dict[str, list]:
    calls: dict[str, list] = {"send": [], "edit": [], "answer": []}

    async def _fake_send(chat_id, text, *, reply_markup=None):
        calls["send"].append((chat_id, text, reply_markup))
        return 999

    async def _fake_edit(chat_id, message_id, text, *, reply_markup=None):
        calls["edit"].append((chat_id, message_id, text, reply_markup))
        return True  # 编辑成功；None 表示说不准，最终结果会改发

    async def _fake_answer(cbid, text, *args, **kwargs):
        calls["answer"].append((cbid, text))

    async def _fake_refresh(*args, **kwargs):
        return None

    # 和真实的 mh_execute_subscription 一样返回 (ok, detail)：5xx、404 这类失败不抛异常
    async def _fake_execute(uuid):
        if not execute_ok:
            raise RuntimeError("boom")
        return execute_result

    monkeypatch.setattr(handlers, "tg_send_message", _fake_send)
    monkeypatch.setattr(handlers, "tg_edit_message_kb", _fake_edit)
    monkeypatch.setattr(handlers, "tg_answer_callback", _fake_answer)
    monkeypatch.setattr(handlers, "refresh_sub_cache", _fake_refresh)
    monkeypatch.setattr(handlers, "mh_execute_subscription", _fake_execute)
    monkeypatch.setattr(handlers, "have_token", lambda: True)
    monkeypatch.setattr(handlers, "SUB_CACHE", {123: {"uuid": "u-123", "name": "Foo", "media_type": "movie"}})
    return calls


def test_run_button_edits_in_place_without_new_messages(monkeypatch) -> None:
    calls = _patch_common(monkeypatch, execute_ok=True)

    ctx = handlers._MenuCallbackContext(
        data="tgm:run:123",
        cbid="cb1",
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        message_id=555,
        kind="run",
        act="123",
        arg="",
    )
    asyncio.run(handlers._handle_menu_run(ctx))

    # Button path must NOT create new chat messages; it edits the original.
    assert calls["send"] == []
    assert calls["edit"], "expected in-place edit of the original message"
    # Every edit targets the original message_id.
    assert all(mid == 555 for (_cid, mid, _t, _kb) in calls["edit"])
    # Final edit shows the success result.
    assert "已触发执行" in calls["edit"][-1][2]


def test_run_command_path_still_sends_messages(monkeypatch) -> None:
    calls = _patch_common(monkeypatch, execute_ok=True)

    asyncio.run(handlers.handle_cmd_run(1001, ["123"]))

    # Command path (no message to edit) keeps sending messages.
    assert calls["send"], "command path should send messages"
    assert calls["edit"] == []


def test_run_command_reports_failure_when_mediahelp_rejects_without_raising(monkeypatch) -> None:
    # MediaHelp 回 5xx/404 时 mh_execute_subscription 返回 (False, 响应片段)，不抛异常：
    # 执行其实没成，不能回「✅ 已触发执行」；原始响应只进日志，不发给用户
    calls = _patch_common(monkeypatch, execute_result=(False, "<html>502 Bad Gateway</html>"))

    asyncio.run(handlers.handle_cmd_run(1001, ["123"]))

    texts = [text for (_cid, text, _kb) in calls["send"]]
    assert not any("已触发执行" in text for text in texts), texts
    assert texts[-1] == "❌ 执行失败，请稍后重试（已记录日志）"
    assert not any("Bad Gateway" in text for text in texts), texts


def test_run_button_reports_failure_in_place_when_mediahelp_rejects(monkeypatch) -> None:
    calls = _patch_common(monkeypatch, execute_result=(False, "subscription not found"))
    ctx = handlers._MenuCallbackContext(
        data="tgm:run:123",
        cbid="cb1",
        chat_id=1001,
        user_id=2002,
        chat_type="private",
        message_id=555,
        kind="run",
        act="123",
        arg="",
    )

    asyncio.run(handlers._handle_menu_run(ctx))

    assert calls["send"] == []
    assert calls["edit"][-1][2] == "❌ 执行失败，请稍后重试（已记录日志）"
