"""目录选择「选当前目录 / 使用默认目录」和文件确认「提交」：首条回执编辑结果说不准时改发新回执、删掉原消息。

跟 tg_bot/app/handlers_cloud115.py 的 _render_first_receipt 同一个问题：任务这时已经提交了，编辑返回 None
（5xx、限流、没有响应）原来不看结果，原消息可能一直停在「正在提交…」，用户以为没提交又发一次。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import tg_bot.features.cloud115.offdir_picker as offdir_picker
import tg_bot.features.cloud115.offline_file_confirm as offline_file_confirm

_COPY_KB = {"inline_keyboard": [[{"text": "复制链接", "callback_data": "c"}]]}
_RECEIPT = "✅ 离线回执"


class _Receipt:
    def __init__(self, text: str, reply_markup=None) -> None:
        self.text = text
        self.reply_markup = reply_markup


class _FakeTg:
    """按顺序记下调用；只有写回执的那次编辑用 receipt_edit 的结果，「正在提交…」占位那次算改成功。"""

    def __init__(self, *, receipt_edit, send_result, delete_error=None) -> None:
        self.calls: list[tuple] = []
        self._receipt_edit = receipt_edit
        self._send_result = send_result
        self._delete_error = delete_error

    def _edit_result(self, text: str):
        return self._receipt_edit if text == _RECEIPT else True

    async def tg_clear_keyboard(self, _chat_id, message_id):
        self.calls.append(("clear", message_id))

    async def tg_edit_message(self, _chat_id, message_id, text):
        self.calls.append(("edit", message_id, text))
        return self._edit_result(text)

    async def tg_edit_message_kb(self, _chat_id, message_id, text, reply_markup=None):
        self.calls.append(("edit", message_id, text))
        return self._edit_result(text)

    async def tg_send_message_ret(self, _chat_id, text, reply_markup=None):
        self.calls.append(("send", text, reply_markup))
        return self._send_result

    async def tg_delete_message(self, _chat_id, message_id):
        self.calls.append(("delete", message_id))
        if self._delete_error is not None:
            raise self._delete_error


class _WarnRecorder:
    def __init__(self, real) -> None:
        self._real = real
        self.keys: list[str] = []

    def warn_once(self, *_args, key: str = "", **_kwargs) -> None:
        self.keys.append(str(key))

    def __getattr__(self, name):
        return getattr(self._real, name)


def _run_offdir_pick(monkeypatch, tg: _FakeTg, receipts) -> None:
    async def _handle_offline(_chat_id, _urls, *, wp_path_id_override=None, user_id=0):
        return list(receipts)

    monkeypatch.setattr(offdir_picker, "_tg_bot_api_module", lambda: tg)
    monkeypatch.setattr(offdir_picker, "_offline_submit_module", lambda: SimpleNamespace(handle_cloud115_offline=_handle_offline))
    asyncio.run(offdir_picker._run_submit_result(10, 91, "📥 已选择默认目录，正在提交…", ["magnet:?xt=1"], user_id=20, wp_path_id_override=None))


def _run_file_confirm(monkeypatch, tg: _FakeTg, receipts) -> None:
    async def _never_ask(_user_id):
        return False

    async def _submit_flow(**_kwargs):
        return list(receipts)

    monkeypatch.setattr(offline_file_confirm, "_should_ask_each_dir", _never_ask)
    monkeypatch.setattr(offline_file_confirm, "_run_offline_submit_flow", _submit_flow)
    for name in ("tg_edit_message", "tg_edit_message_kb", "tg_send_message_ret", "tg_delete_message"):
        monkeypatch.setattr(offline_file_confirm, name, getattr(tg, name), raising=False)
    asyncio.run(offline_file_confirm._submit_offline_with_placeholder(chat_id=10, user_id=20, urls=["magnet:?xt=1"], message_id=91))


_SITES = {
    "offdir_pick": (offdir_picker, _run_offdir_pick),
    "file_confirm": (offline_file_confirm, _run_file_confirm),
}


def _drive(monkeypatch, site: str, *, receipt_edit, send_result, delete_error=None, receipts=None):
    module, runner = _SITES[site]
    tg = _FakeTg(receipt_edit=receipt_edit, send_result=send_result, delete_error=delete_error)
    warns = _WarnRecorder(module.biz)
    monkeypatch.setattr(module, "biz", warns)
    runner(monkeypatch, tg, receipts if receipts is not None else [_Receipt(_RECEIPT, reply_markup=_COPY_KB)])
    return tg, warns


def _after_receipt_edit(tg: _FakeTg) -> list[tuple]:
    return tg.calls[tg.calls.index(("edit", 91, _RECEIPT)) + 1 :]


@pytest.mark.parametrize("site", sorted(_SITES))
def test_unclear_receipt_edit_resends_receipt_then_deletes_placeholder(monkeypatch, site: str) -> None:
    # 先发新回执（带原来的键盘），发出去了再删原消息，后面的回执照常新发
    tg, _warns = _drive(monkeypatch, site, receipt_edit=None, send_result=77, receipts=[_Receipt(_RECEIPT, reply_markup=_COPY_KB), _Receipt("📎 第二条")])

    assert _after_receipt_edit(tg) == [("send", _RECEIPT, _COPY_KB), ("delete", 91), ("send", "📎 第二条", None)]


@pytest.mark.parametrize("site", sorted(_SITES))
def test_unclear_receipt_edit_keeps_placeholder_when_resend_fails(monkeypatch, site: str) -> None:
    # 新回执没发出去时原消息是用户唯一能看到的那条，不能删；打告警说任务已经提交
    tg, warns = _drive(monkeypatch, site, receipt_edit=None, send_result=None)

    assert _after_receipt_edit(tg) == [("send", _RECEIPT, _COPY_KB)]
    assert any("receipt_resend_failed" in key for key in warns.keys)


@pytest.mark.parametrize("site", sorted(_SITES))
def test_deleting_placeholder_failure_only_warns(monkeypatch, site: str) -> None:
    tg, warns = _drive(monkeypatch, site, receipt_edit=None, send_result=77, delete_error=RuntimeError("delete failed"))

    assert _after_receipt_edit(tg) == [("send", _RECEIPT, _COPY_KB), ("delete", 91)]
    assert any("receipt_resent_delete_failed" in key for key in warns.keys)


@pytest.mark.parametrize("site", sorted(_SITES))
def test_resend_returning_placeholder_id_is_not_deleted(monkeypatch, site: str) -> None:
    # 改发拿回来的 ID 跟原消息相同时不删：删的就是刚发的回执
    tg, _warns = _drive(monkeypatch, site, receipt_edit=None, send_result=91)

    assert _after_receipt_edit(tg) == [("send", _RECEIPT, _COPY_KB)]


@pytest.mark.parametrize("receipt_edit", [True, False], ids=["confirmed", "rejected"])
@pytest.mark.parametrize("site", sorted(_SITES))
def test_settled_receipt_edit_does_not_resend(monkeypatch, site: str, receipt_edit) -> None:
    # 编辑明确成功不用改发；明确拒绝（False 只在没有 chat_id 时出现）改发也发不出去
    tg, _warns = _drive(monkeypatch, site, receipt_edit=receipt_edit, send_result=77)

    assert _after_receipt_edit(tg) == []
