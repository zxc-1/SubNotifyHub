"""MediaHelp「▶️ 执行」按钮：「正在执行」之后的结果是最终回执，编辑说不准时改发。

以前结果编辑不看返回值：说不准时消息停在「▶️ 正在执行：… …」，用户以为没执行又点一次，订阅就执行两遍。
「正在执行」本身是进度提示，说不准不改发。命令路径（/run）本来就是发新消息，不变。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

import tg_bot.features.mediahelp.handlers as handlers

pytestmark = pytest.mark.asyncio

CHAT, MID = 1001, 555


class _Tg:
    def __init__(self, *, final: Optional[bool]) -> None:
        self.final = final
        self.calls: list[tuple] = []

    async def edit(self, chat_id: int, message_id: int, text: Any, *, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", message_id, str(text)))
        return True if "正在执行" in str(text) else self.final

    async def send(self, chat_id: int, text: Any, *, reply_markup: Any = None) -> int:
        self.calls.append(("send", str(text)))
        return 1

    async def send_ret(self, chat_id: int, text: Any, reply_markup: Any = None) -> int:
        self.calls.append(("send_ret", str(text), reply_markup))
        return 900

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("delete", message_id))


def _setup(monkeypatch: pytest.MonkeyPatch, tg: _Tg, *, result: Any = (True, "ok")) -> None:
    async def _refresh(*args: Any, **kwargs: Any) -> None:
        return None

    async def _execute(uuid: str) -> Any:
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(handlers, "tg_edit_message_kb", tg.edit)
    monkeypatch.setattr(handlers, "tg_send_message", tg.send)
    monkeypatch.setattr("ports.tg_bot_api.tg_send_message_ret", tg.send_ret)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", tg.delete)
    monkeypatch.setattr(handlers, "refresh_sub_cache", _refresh)
    monkeypatch.setattr(handlers, "mh_execute_subscription", _execute)
    monkeypatch.setattr(handlers, "have_token", lambda: True)
    monkeypatch.setattr(handlers, "SUB_CACHE", {("tv", 123): {"uuid": "u-123", "name": "Foo", "media_type": "tv"}})


@pytest.mark.parametrize(
    ("result", "receipt"),
    [((True, "ok"), "✅ 已触发执行"), ((False, "<html>502</html>"), "执行"), (RuntimeError("boom"), "执行")],
    ids=["ok", "rejected", "raised"],
)
async def test_unclear_result_edit_is_resent(monkeypatch: pytest.MonkeyPatch, result: Any, receipt: str) -> None:
    tg = _Tg(final=None)
    _setup(monkeypatch, tg, result=result)

    await handlers.handle_cmd_run(CHAT, ["123"], edit_message_id=MID)

    edits = [c for c in tg.calls if c[0] == "edit"]
    assert edits[0] == ("edit", MID, "▶️ 正在执行：123 …")
    resent = [c for c in tg.calls if c[0] == "send_ret"]
    assert len(resent) == 1 and receipt in resent[0][1] and resent[0][1] == edits[-1][2]
    assert resent[0][2] is None
    assert tg.calls[-1] == ("delete", MID)


async def test_clear_result_edit_is_not_resent(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(final=True)
    _setup(monkeypatch, tg)

    await handlers.handle_cmd_run(CHAT, ["123"], edit_message_id=MID)

    assert tg.calls == [("edit", MID, "▶️ 正在执行：123 …"), ("edit", MID, "✅ 已触发执行")]


async def test_unclear_progress_edit_is_not_resent(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(final=True)
    _setup(monkeypatch, tg)

    async def _edit(chat_id: int, message_id: int, text: Any, *, reply_markup: Any = None) -> Optional[bool]:
        tg.calls.append(("edit", message_id, str(text)))
        return None if "正在执行" in str(text) else True

    monkeypatch.setattr(handlers, "tg_edit_message_kb", _edit)

    await handlers.handle_cmd_run(CHAT, ["123"], edit_message_id=MID)

    assert [c for c in tg.calls if c[0] in {"send_ret", "delete"}] == []
    assert tg.calls[-1] == ("edit", MID, "✅ 已触发执行")


async def test_command_path_still_sends_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(final=None)
    _setup(monkeypatch, tg)

    await handlers.handle_cmd_run(CHAT, ["123"])

    assert tg.calls == [("send", "▶️ 正在执行：123 …"), ("send", "✅ 已触发执行")]
