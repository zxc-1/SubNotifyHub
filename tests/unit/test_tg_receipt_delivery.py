"""最终回执的送达：编辑结果说不准时改发一条新回执，再删掉原来那条。

c94294ba 之后，编辑接口在「请求发出去了但不知道成没成」时返回 None，不再自动改发。
进度提示可以这样处理，最终回执不行：用户会一直看到「正在提交…」，以为没提交而重复操作。
"""

from __future__ import annotations

import asyncio
from importlib import import_module
from typing import Any

import pytest

from tg_bot.common import receipt

_KB = {"inline_keyboard": [[{"text": "查看", "callback_data": "v"}]]}
_TEXT = "✅ 已完成"


class _FakeTg:
    def __init__(self, *, edit_result: Any = True, edit_error: BaseException | None = None, send_result: Any = 77, send_error=None, delete_error=None):
        self.calls: list[tuple] = []
        self._edit_result = edit_result
        self._edit_error = edit_error
        self._send_result = send_result
        self._send_error = send_error
        self._delete_error = delete_error

    async def edit(self):
        self.calls.append(("edit",))
        if self._edit_error is not None:
            raise self._edit_error
        if isinstance(self._edit_result, list):
            return self._edit_result.pop(0)
        return self._edit_result

    async def send(self, chat_id, text, reply_markup=None):
        self.calls.append(("send", chat_id, text, reply_markup))
        if self._send_error is not None:
            raise self._send_error
        return self._send_result

    async def delete(self, chat_id, message_id):
        self.calls.append(("delete", chat_id, message_id))
        if self._delete_error is not None:
            raise self._delete_error


class _WarnRecorder:
    """记下每次告警走的是 warn_once 还是 warn、去重键和字段。"""

    def __init__(self) -> None:
        self.records: list[tuple[str, str, str, dict]] = []

    def warn_once(self, msg, *_args, key: str = "", **kwargs) -> None:
        self.records.append(("warn_once", str(key), str(msg), dict(kwargs)))

    def warn(self, msg, *_args, **kwargs) -> None:
        self.records.append(("warn", "", str(msg), dict(kwargs)))

    def keys(self) -> list[str]:
        return [key for _method, key, _msg, _kv in self.records]

    def fields(self, index: int) -> dict:
        return self.records[index][3]


def _deliver(monkeypatch, tg: _FakeTg, *, message_id: int = 5, reply_markup=_KB, use_defaults: bool = False) -> tuple[Any, _WarnRecorder]:
    warns = _WarnRecorder()
    monkeypatch.setattr(receipt, "biz", warns)
    kwargs: dict[str, Any] = {}
    if not use_defaults:
        kwargs = {"send": tg.send, "delete": tg.delete}
    result = asyncio.run(receipt.deliver_receipt(chat_id=9, message_id=message_id, text=_TEXT, reply_markup=reply_markup, edit=tg.edit, scope="demo", **kwargs))
    return result, warns


def test_confirmed_edit_keeps_original_message(monkeypatch) -> None:
    tg = _FakeTg(edit_result=True)
    result, warns = _deliver(monkeypatch, tg)
    assert result == 5
    assert tg.calls == [("edit",)]
    assert warns.records == []


def test_unclear_edit_resends_receipt_and_deletes_original(monkeypatch) -> None:
    tg = _FakeTg(edit_result=None, send_result=77)
    result, warns = _deliver(monkeypatch, tg)
    assert result == 77
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("delete", 9, 5)]
    assert warns.keys() == ["demo:receipt_resent:9:5"]
    assert warns.records[0][0] == "warn_once"
    fields = warns.fields(0)
    assert (fields["chat_id"], fields["message_id"], fields["new_message_id"], fields["scope"]) == (9, 5, 77, "demo")
    assert fields.get("exc_info") is None


def test_edit_exception_counts_as_unclear(monkeypatch) -> None:
    boom = RuntimeError("socket closed")
    tg = _FakeTg(edit_error=boom, send_result=78)
    result, warns = _deliver(monkeypatch, tg)
    assert result == 78
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("delete", 9, 5)]
    assert warns.keys() == ["demo:receipt_resent:9:5"]
    assert warns.fields(0).get("exc_info") is boom


def test_rejected_edit_is_settled_without_resend(monkeypatch) -> None:
    tg = _FakeTg(edit_result=False)
    result, warns = _deliver(monkeypatch, tg)
    assert result is None
    assert tg.calls == [("edit",)]
    assert warns.records == []


def test_failed_resend_keeps_original_and_warns(monkeypatch) -> None:
    tg = _FakeTg(edit_result=None, send_result=None)
    result, warns = _deliver(monkeypatch, tg)
    assert result is None
    # 改发没发出去时再编辑一次原消息（编辑是幂等的：第一次其实已经改好时 Telegram 回「not modified」也算改好）
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("edit",)]
    assert warns.keys() == ["demo:receipt_resend_failed:9:5"]
    assert warns.records[0][0] == "warn_once"


def test_failed_resend_then_confirmed_second_edit_keeps_original(monkeypatch) -> None:
    # Telegram 一时连不上：第一次编辑说不准、改发也失败，过一会再编辑原消息成功了，回执就在原消息里
    tg = _FakeTg(edit_result=[None, True], send_result=None)
    result, warns = _deliver(monkeypatch, tg)
    assert result == 5
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("edit",)]
    assert warns.keys() == ["demo:receipt_resend_retried_edit:9:5"]
    assert warns.records[0][0] == "warn_once"


def test_failed_resend_then_raising_second_edit_still_warns(monkeypatch) -> None:
    class _SecondEditRaises(_FakeTg):
        async def edit(self):
            self.calls.append(("edit",))
            if len(self.calls) > 1:
                raise RuntimeError("still down")
            return None

    tg = _SecondEditRaises(send_result=None)
    result, warns = _deliver(monkeypatch, tg)
    assert result is None
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("edit",)]
    assert warns.keys() == ["demo:receipt_resend_failed:9:5"]


def test_resend_exception_counts_as_failed_resend(monkeypatch) -> None:
    boom = RuntimeError("telegram down")
    tg = _FakeTg(edit_result=None, send_error=boom)
    result, warns = _deliver(monkeypatch, tg)
    assert result is None
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("edit",)]
    assert warns.keys() == ["demo:receipt_resend_failed:9:5"]
    assert warns.fields(0).get("exc_info") is boom


def test_failed_resend_after_edit_exception_keeps_edit_traceback(monkeypatch) -> None:
    boom = RuntimeError("socket closed")
    tg = _FakeTg(edit_error=boom, send_result=None)
    result, warns = _deliver(monkeypatch, tg)
    assert result is None
    assert warns.keys() == ["demo:receipt_resend_failed:9:5"]
    assert warns.fields(0).get("exc_info") is boom


def test_delete_failure_after_resend_still_returns_new_message(monkeypatch) -> None:
    boom = RuntimeError("message can't be deleted")
    tg = _FakeTg(edit_result=None, send_result=79, delete_error=boom)
    result, warns = _deliver(monkeypatch, tg)
    assert result == 79
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("delete", 9, 5)]
    assert warns.keys() == ["demo:receipt_resent:9:5", "demo:receipt_resent_delete_failed:9:5"]
    assert warns.fields(1).get("exc_info") is boom
    assert warns.fields(1)["new_message_id"] == 79


def test_resend_returning_same_id_does_not_delete_it(monkeypatch) -> None:
    tg = _FakeTg(edit_result=None, send_result=5)
    result, _warns = _deliver(monkeypatch, tg)
    assert result == 5
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB)]


def test_missing_message_id_sends_receipt_directly(monkeypatch) -> None:
    tg = _FakeTg(send_result=80)
    result, warns = _deliver(monkeypatch, tg, message_id=0)
    assert result == 80
    assert tg.calls == [("send", 9, _TEXT, _KB)]
    assert warns.records == []


def test_missing_message_id_and_failed_send_warns_every_time(monkeypatch) -> None:
    # 没有原消息时没有能去重的 ID；同一个聊天里下一次失败也必须告警，所以走 warn 而不是 warn_once
    boom = RuntimeError("telegram down")
    tg = _FakeTg(send_error=boom)
    result, warns = _deliver(monkeypatch, tg, message_id=0)
    assert result is None
    assert tg.calls == [("send", 9, _TEXT, _KB)]
    assert [record[0] for record in warns.records] == ["warn"]
    fields = warns.fields(0)
    assert (fields["chat_id"], fields["message_id"], fields["scope"]) == (9, 0, "demo")
    assert fields.get("exc_info") is boom


@pytest.mark.parametrize("markup", [None, {}, {"inline_keyboard": []}, {"inline_keyboard": None}])
def test_resend_drops_empty_keyboard(monkeypatch, markup) -> None:
    tg = _FakeTg(edit_result=None, send_result=81)
    result, _warns = _deliver(monkeypatch, tg, reply_markup=markup)
    assert result == 81
    assert tg.calls[1] == ("send", 9, _TEXT, None)


def test_cancellation_during_edit_propagates(monkeypatch) -> None:
    tg = _FakeTg(edit_error=asyncio.CancelledError())
    with pytest.raises(asyncio.CancelledError):
        _deliver(monkeypatch, tg)
    assert tg.calls == [("edit",)]


def test_default_send_and_delete_resolve_through_ports(monkeypatch) -> None:
    tg = _FakeTg(edit_result=None, send_result=82)
    ports = import_module("ports.tg_bot_api")
    monkeypatch.setattr(ports, "tg_send_message_ret", tg.send)
    monkeypatch.setattr(ports, "tg_delete_message", tg.delete)
    result, warns = _deliver(monkeypatch, tg, use_defaults=True)
    assert result == 82
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB), ("delete", 9, 5)]
    assert warns.keys() == ["demo:receipt_resent:9:5"]


def test_missing_delete_port_is_reported_as_delete_failure(monkeypatch) -> None:
    tg = _FakeTg(edit_result=None, send_result=83)
    ports = import_module("ports.tg_bot_api")
    monkeypatch.setattr(ports, "tg_send_message_ret", tg.send)
    monkeypatch.delattr(ports, "tg_delete_message")
    result, warns = _deliver(monkeypatch, tg, use_defaults=True)
    assert result == 83
    assert tg.calls == [("edit",), ("send", 9, _TEXT, _KB)]
    assert warns.keys() == ["demo:receipt_resent:9:5", "demo:receipt_resent_delete_failed:9:5"]
    assert isinstance(warns.fields(1).get("exc_info"), LookupError)


def test_missing_send_port_is_reported_as_failed_resend(monkeypatch) -> None:
    tg = _FakeTg(edit_result=None)
    ports = import_module("ports.tg_bot_api")
    monkeypatch.delattr(ports, "tg_send_message_ret")
    monkeypatch.setattr(ports, "tg_delete_message", tg.delete)
    result, warns = _deliver(monkeypatch, tg, use_defaults=True)
    assert result is None
    assert tg.calls == [("edit",), ("edit",)]
    assert warns.keys() == ["demo:receipt_resend_failed:9:5"]
    assert isinstance(warns.fields(0).get("exc_info"), LookupError)
