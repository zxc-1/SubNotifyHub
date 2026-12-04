from __future__ import annotations

import asyncio
from types import SimpleNamespace

import tg_bot.features.cloud115.offdir_picker as offdir_picker


class _Msg:
    def __init__(self, text: str, reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup


def _patch_common(monkeypatch, *, receipts):
    calls: dict[str, list] = {"clear": [], "edit": [], "send": []}

    async def _fake_clear(chat_id, message_id):
        calls["clear"].append((chat_id, message_id))

    # Telegram 确认改成功返回 True；None 表示结果说不准，回执那次会改发新消息
    async def _fake_edit_kb(chat_id, message_id, text, *, reply_markup=None):
        calls["edit"].append((chat_id, message_id, text, reply_markup))
        return True

    async def _fake_edit(chat_id, message_id, text):
        calls["edit"].append((chat_id, message_id, text, None))
        return True

    async def _fake_send_ret(chat_id, text, *, reply_markup=None):
        calls["send"].append((chat_id, text, reply_markup))
        return 4242

    fake_tg = SimpleNamespace(
        tg_clear_keyboard=_fake_clear,
        tg_edit_message_kb=_fake_edit_kb,
        tg_edit_message=_fake_edit,
        tg_send_message_ret=_fake_send_ret,
    )

    async def _fake_handle_offline(chat_id, urls, *, wp_path_id_override=None, user_id=0):
        return list(receipts)

    fake_offline = SimpleNamespace(handle_cloud115_offline=_fake_handle_offline)

    monkeypatch.setattr(offdir_picker, "_tg_bot_api_module", lambda: fake_tg)
    monkeypatch.setattr(offdir_picker, "_offline_submit_module", lambda: fake_offline)
    return calls


def test_submit_edits_placeholder_with_first_receipt_no_leftover(monkeypatch) -> None:
    receipts = [_Msg("✅ 已提交离线任务", reply_markup={"inline_keyboard": []})]
    calls = _patch_common(monkeypatch, receipts=receipts)

    asyncio.run(
        offdir_picker._run_submit_result(
            1001,
            555,
            "📥 正在提交…",
            ["magnet:?xt=1"],
            user_id=2002,
            wp_path_id_override=None,
        )
    )

    # Single-receipt submit must not leave the "正在提交…" placeholder as its own
    # message plus a separate receipt card: the receipt replaces the placeholder.
    assert calls["send"] == [], "single receipt should edit in place, not new-send"
    # The receipt content lands on the original placeholder message (555).
    edit_texts = [(mid, text) for (_cid, mid, text, _kb) in calls["edit"]]
    assert any(mid == 555 and "已提交" in text for (mid, text) in edit_texts)


def test_submit_multi_receipts_first_edits_rest_new(monkeypatch) -> None:
    receipts = [
        _Msg("回执1", reply_markup=None),
        _Msg("回执2", reply_markup=None),
        _Msg("回执3", reply_markup=None),
    ]
    calls = _patch_common(monkeypatch, receipts=receipts)

    asyncio.run(
        offdir_picker._run_submit_result(
            1001,
            555,
            "📥 正在提交…",
            ["magnet:?xt=1"],
            user_id=2002,
            wp_path_id_override=None,
        )
    )

    # First receipt edits placeholder; the remaining 2 are new messages.
    assert len(calls["send"]) == 2
    assert any(mid == 555 and "回执1" in text for (_c, mid, text, _kb) in calls["edit"])
