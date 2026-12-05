"""HTTP 其他链接离线提交到 115：最终回执编辑说不准时改发，取消晚了不丢回执，失败也有回执。

只替换 Telegram 接口、115 离线提交和任务表；回执改发 / 删除用真实的 tg_bot.common.receipt。
"""

from __future__ import annotations

import asyncio
import inspect
import sqlite3
from types import SimpleNamespace
from typing import Any, Callable, Optional

import pytest

import tg_bot.features.http_other.http_other_usecase as usecase
from tg_bot.common.outmsg import TgOutMessage, user_error_text
from tg_bot.features.cloud115.offdir_picker import start_offdir_picker as real_start_offdir_picker

pytestmark = pytest.mark.asyncio

CHAT = 10
MID = 20
USER = 30
URLS = ["https://example.com/a.mkv", "https://example.com/b.mkv"]
CARD_KB = {"inline_keyboard": [[{"text": "复制链接", "callback_data": "copy:1"}]]}
FAIL_TEXT = user_error_text("离线提交")


class _Tg:
    """记录所有 Telegram 调用；edit_result(text) 决定编辑接口返回 True / False / None（None = 说不准）。"""

    def __init__(
        self,
        edit_result: Callable[[str], Optional[bool]] = lambda _text: True,
        *,
        fail_send: Optional[str] = None,
        fail_send_exc: BaseException | None = None,
    ) -> None:
        self.edit_result = edit_result
        self.fail_send = fail_send
        self.fail_send_exc = fail_send_exc or RuntimeError("telegram 502")
        self.calls: list[tuple] = []
        self.answers: list[str] = []
        self._next_id = 500

    async def edit_kb(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", chat_id, message_id, str(text), reply_markup))
        return self.edit_result(str(text))

    async def edit_clear(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        self.calls.append(("edit", chat_id, message_id, str(text), None))
        return self.edit_result(str(text))

    async def send_ret(self, chat_id: int, text: Any, reply_markup: Any = None) -> Optional[int]:
        if self.fail_send and self.fail_send in str(text):
            raise self.fail_send_exc
        self._next_id += 1
        self.calls.append(("send", chat_id, self._next_id, str(text), reply_markup))
        return self._next_id

    async def send(self, chat_id: int, text: Any, reply_markup: Any = None) -> None:
        await self.send_ret(chat_id, text, reply_markup=reply_markup)

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("delete", chat_id, message_id))

    async def answer(self, _cbid: str, text: Any) -> None:
        self.answers.append(str(text))

    async def clear_keyboard(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear_kb", chat_id, message_id))

    def kinds(self, calls: Optional[list[tuple]] = None) -> list[str]:
        return [c[0] for c in (self.calls if calls is None else calls)]

    def after(self, marker: str) -> list[tuple]:
        """最后一次把消息改成「…{marker}…」之后的调用：也就是最终回执阶段。"""
        idx = max(i for i, c in enumerate(self.calls) if c[0] == "edit" and marker in c[3])
        return self.calls[idx + 1 :]


class _Warns:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def warn_once(self, msg: str, *_args: Any, key: Any = None, **kwargs: Any) -> None:
        self.events.append({"msg": msg, "key": key, **kwargs})

    def warn(self, msg: str, *_args: Any, key: Any = None, **kwargs: Any) -> None:
        self.events.append({"msg": msg, "key": key, **kwargs})

    def detail(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def reasons(self) -> list[str]:
        return [str(e.get("reason") or "") for e in self.events]


class _Jobs:
    """内存版任务表：只实现 http_other 用到的四个函数。fail_get_on 里的序号（从 1 数）那次 get_job 会抛异常。"""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.get_calls = 0
        self.fail_get_on: set[int] = set()

    def create_job(self, *, chat_id: int, user_id: int, job_type: str, payload: dict[str, Any]) -> str:
        jid = f"job-{len(self.rows) + 1}"
        self.rows[jid] = {
            "job_id": jid,
            "chat_id": chat_id,
            "user_id": user_id,
            "job_type": job_type,
            "payload": payload,
            "status": "queued",
            "result": None,
            "cancel_requested": False,
        }
        return jid

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        self.get_calls += 1
        if self.get_calls in self.fail_get_on:
            raise sqlite3.OperationalError("database is locked")
        row = self.rows.get(job_id)
        return dict(row) if row else None

    def update_job(self, job_id: str, *, status: Any = None, progress: Any = None, message: Any = None, result: Any = None) -> None:
        del progress
        row = self.rows[job_id]
        if status is not None:
            row["status"] = status
        if message is not None:
            row["message"] = message
        if result is not None:
            row["result"] = result

    def request_cancel(self, job_id: str) -> None:
        self.rows[job_id]["cancel_requested"] = True

    def only_id(self) -> str:
        (jid,) = self.rows
        return jid


class _Offline:
    """115 离线提交：返回给定回执或抛给定异常；during 在提交进行中调用（模拟这时用户点了取消）。"""

    def __init__(self, messages: Optional[list[TgOutMessage]] = None, *, error: BaseException | None = None) -> None:
        self.messages = list(messages or [])
        self.error = error
        self.during: Optional[Callable[[], None]] = None
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> list[TgOutMessage]:
        self.calls.append(kwargs)
        if self.during is not None:
            self.during()
        if self.error is not None:
            raise self.error
        return list(self.messages)


class _Sessions:
    def __init__(self, meta: dict[str, Any]) -> None:
        self.meta = meta
        self.popped: list[str] = []

    async def require_callback(self, _scope: str, _token: str, **_kwargs: Any) -> dict[str, Any]:
        return self.meta

    def pop(self, _scope: str, token: str) -> None:
        self.popped.append(token)


class _Env:
    def __init__(self, jobs: _Jobs, warns: _Warns) -> None:
        self.jobs = jobs
        self.warns = warns
        self.spawned: list[Any] = []


def _setup(monkeypatch: pytest.MonkeyPatch, tg: _Tg, offline: _Offline, *, job_enabled: bool = False) -> _Env:
    env = _Env(_Jobs(), _Warns())
    for name, fn in {
        "tg_answer_callback": tg.answer,
        "tg_clear_keyboard": tg.clear_keyboard,
        "tg_edit_message_clear_kb": tg.edit_clear,
        "tg_edit_message_kb": tg.edit_kb,
        "tg_send_message": tg.send,
        "tg_send_message_ret": tg.send_ret,
    }.items():
        monkeypatch.setattr(usecase, name, fn)
        monkeypatch.setattr(f"ports.tg_bot_api.{name}", fn)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", tg.delete)
    meta = {"urls": list(URLS), "groups": ["rec", "rec"], "sel": [0, 1], "share_urls": [], "wp_path_id": None}
    monkeypatch.setattr(usecase, "SESSION_MANAGER", _Sessions(meta))
    monkeypatch.setattr(usecase, "_http_other_cb_prefix", lambda: "h:")
    monkeypatch.setattr(usecase, "_job_cb_prefix", lambda: "job:")
    monkeypatch.setattr(usecase, "get_lixian_dir_pick_mode", lambda _user_id: "fixed")
    monkeypatch.setattr(usecase, "get_settings", lambda: SimpleNamespace(TG_JOB_ENABLED=job_enabled))
    monkeypatch.setattr(usecase, "jobs_tbl", env.jobs)
    monkeypatch.setattr(usecase, "create_task_logged", lambda coro, **_kwargs: env.spawned.append(coro))
    monkeypatch.setattr(usecase, "handle_cloud115_offline", offline)
    monkeypatch.setattr(usecase, "biz", env.warns)
    return env


def _commit_cb(token: str) -> dict[str, Any]:
    return {"data": f"h:commit:{token}", "id": "cb-1", "message": {"chat": {"id": CHAT}, "message_id": MID}, "from": {"id": USER}}


def _unclear_when(*markers: str) -> Callable[[str], Optional[bool]]:
    """文本里带 markers 之一的编辑返回 None（说不准），其余编辑成功。"""
    return lambda text: None if any(m in text for m in markers) else True


def _make_job(env: _Env, **payload: Any) -> str:
    body = {"chat_id": CHAT, "message_id": MID, "user_id": USER, "urls": list(URLS), "wp_path_id_override": None, "ask_each": False}
    body.update(payload)
    return env.jobs.create_job(chat_id=CHAT, user_id=USER, job_type="h_offline", payload=body)


async def test_directory_read_failure_keeps_selection_and_does_not_submit(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    offline = _Offline([TgOutMessage("不应提交")])
    env = _setup(monkeypatch, tg, offline, job_enabled=True)

    def unavailable(_user_id):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(usecase, "get_lixian_dir_pick_mode", unavailable)

    await usecase.process_http_other_callback(_commit_cb("mode-failure"))

    assert offline.calls == []
    assert env.jobs.rows == {}
    assert env.spawned == []
    assert usecase.SESSION_MANAGER.popped == []
    assert tg.calls == []
    assert len(tg.answers) == 1
    assert "未提交" in tg.answers[0]


async def test_inline_commit_resends_first_receipt_when_edit_result_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(_unclear_when("卡片A"))
    offline = _Offline([TgOutMessage("卡片A", CARD_KB), TgOutMessage("卡片B", CARD_KB)])
    _setup(monkeypatch, tg, offline)

    await usecase.process_http_other_callback(_commit_cb("t-inline-unclear"))

    assert tg.answers == ["已提交"]
    assert tg.calls[0][:4] == ("edit", CHAT, MID, "📥 ⏳ 已收到 2 条离线任务，正在处理…")
    receipts = tg.after("正在处理")
    assert tg.kinds(receipts) == ["edit", "send", "delete", "send"]
    assert receipts[0][3:] == ("卡片A", CARD_KB)
    assert receipts[1][3:] == ("卡片A", CARD_KB)
    assert receipts[2] == ("delete", CHAT, MID)
    assert receipts[3][3:] == ("卡片B", CARD_KB)
    assert offline.calls == [{"chat_id": CHAT, "urls": URLS, "wp_path_id_override": None, "user_id": USER}]


async def test_inline_commit_keeps_edited_receipt_when_edit_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A", CARD_KB), TgOutMessage("卡片B")]))

    await usecase.process_http_other_callback(_commit_cb("t-inline-ok"))

    receipts = tg.after("正在处理")
    assert tg.kinds(receipts) == ["edit", "send"]
    assert receipts[0][1:] == (CHAT, MID, "卡片A", CARD_KB)
    assert receipts[1][3:] == ("卡片B", None)


async def test_inline_commit_delegate_failure_replaces_processing_placeholder(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(lambda text: None if text == FAIL_TEXT else True)
    env = _setup(monkeypatch, tg, _Offline(error=RuntimeError("115 down token=abc123")))

    await usecase.process_http_other_callback(_commit_cb("t-inline-fail"))

    receipts = tg.after("正在处理")
    assert tg.kinds(receipts) == ["edit", "send", "delete"]
    assert receipts[0][1:] == (CHAT, MID, FAIL_TEXT, None)
    assert receipts[1][3:] == (FAIL_TEXT, None)
    assert receipts[2] == ("delete", CHAT, MID)
    assert "abc123" not in repr(tg.calls)
    assert env.warns.reasons() == ["tg_bot.features.cloud115.offline_submit.handle_cloud115_offline:cloud115_offline_delegate_failed"]


async def test_inline_commit_later_receipt_send_failure_does_not_drop_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(fail_send="卡片B")
    env = _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A"), TgOutMessage("卡片B"), TgOutMessage("卡片C")]))

    await usecase.process_http_other_callback(_commit_cb("t-inline-rest"))

    receipts = tg.after("正在处理")
    assert [(c[0], c[3]) for c in receipts] == [("edit", "卡片A"), ("send", "卡片C")]
    assert [r for r in env.warns.reasons() if r.endswith(":receipt_send_failed")], env.warns.events


async def test_job_commit_resends_first_receipt_when_edit_result_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(_unclear_when("卡片A"))
    env = _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A"), TgOutMessage("卡片B")]), job_enabled=True)

    await usecase.process_http_other_callback(_commit_cb("t-job-unclear"))
    assert len(env.spawned) == 1
    await env.spawned[0]

    assert env.jobs.rows[env.jobs.only_id()]["status"] == "done"
    receipts = tg.after("正在处理")
    assert tg.kinds(receipts) == ["edit", "send", "delete", "send"]
    assert receipts[0][3:] == ("卡片A", None)
    assert receipts[1][3:] == ("卡片A", None)
    assert receipts[3][3] == "卡片B"


async def test_job_cancel_after_submit_still_delivers_every_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    offline = _Offline([TgOutMessage("卡片A"), TgOutMessage("卡片B"), TgOutMessage("卡片C")])
    env = _setup(monkeypatch, tg, offline, job_enabled=True)
    offline.during = lambda: env.jobs.request_cancel(env.jobs.only_id())

    await usecase.process_http_other_callback(_commit_cb("t-job-late-cancel"))
    await env.spawned[0]

    receipts = tg.after("正在处理")
    assert [(c[0], c[3]) for c in receipts[:3]] == [("edit", "卡片A"), ("send", "卡片B"), ("send", "卡片C")]
    assert len(receipts) == 4 and receipts[3][0] == "send" and "撤不回" in receipts[3][3]
    row = env.jobs.rows[env.jobs.only_id()]
    assert row["status"] == "done"
    assert row["result"] == {"messages": 3, "cancel_too_late": True}


async def test_job_cancel_before_start_resends_cancel_receipt_when_edit_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(_unclear_when("已取消"))
    offline = _Offline([TgOutMessage("卡片A")])
    env = _setup(monkeypatch, tg, offline)
    jid = _make_job(env)
    env.jobs.request_cancel(jid)

    await usecase._run_h_offline_job(jid)

    assert offline.calls == []
    assert env.jobs.rows[jid]["status"] == "cancelled"
    assert tg.kinds() == ["edit", "send", "delete"]
    assert "已取消" in tg.calls[0][3] and tg.calls[0][4] is None
    assert tg.calls[1][3] == tg.calls[0][3]
    assert tg.calls[2] == ("delete", CHAT, MID)


async def test_job_failure_receipt_resends_when_edit_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(lambda text: None if text == FAIL_TEXT else True)
    env = _setup(monkeypatch, tg, _Offline(error=RuntimeError("115 down token=abc123")))
    jid = _make_job(env)

    await usecase._run_h_offline_job(jid)

    assert env.jobs.rows[jid]["status"] == "failed"
    assert tg.kinds() == ["edit", "send", "delete"]
    assert tg.calls[0][3:] == (FAIL_TEXT, None)
    assert tg.calls[1][3:] == (FAIL_TEXT, None)
    assert "abc123" not in repr(tg.calls)


async def test_job_ask_each_opens_picker_on_same_message(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    offline = _Offline([TgOutMessage("卡片A")])
    env = _setup(monkeypatch, tg, offline)
    picker_calls: list[dict[str, Any]] = []

    async def _fake_picker(*args: Any, **kwargs: Any) -> int:
        picker_calls.append(dict(inspect.signature(real_start_offdir_picker).bind(*args, **kwargs).arguments))
        return MID

    monkeypatch.setattr(usecase, "start_offdir_picker", _fake_picker)
    jid = _make_job(env, ask_each=True)

    await usecase._run_h_offline_job(jid)

    assert picker_calls == [{"chat_id": CHAT, "user_id": USER, "urls": URLS, "edit_message_id": MID}]
    assert env.jobs.rows[jid]["status"] == "done"
    assert offline.calls == []
    assert tg.calls == []


async def test_job_shutdown_during_submit_does_not_claim_nothing_was_submitted(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    env = _setup(monkeypatch, tg, _Offline(error=asyncio.CancelledError()))
    jid = _make_job(env)

    # 停服的取消处理完以后照常往上抛：任务算被取消，不算正常结束
    with pytest.raises(asyncio.CancelledError):
        await usecase._run_h_offline_job(jid)

    assert env.jobs.rows[jid]["status"] == "cancelled"
    assert len(tg.calls) == 1 and tg.calls[0][0] == "edit"
    assert "已取消" not in tg.calls[0][3]
    assert "115" in tg.calls[0][3]


async def test_job_shutdown_after_submit_keeps_delivered_receipts(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg(fail_send="卡片B", fail_send_exc=asyncio.CancelledError())
    env = _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A"), TgOutMessage("卡片B")]))
    jid = _make_job(env)

    with pytest.raises(asyncio.CancelledError):
        await usecase._run_h_offline_job(jid)

    assert env.jobs.rows[jid]["status"] == "done"
    assert [(c[0], c[3]) for c in tg.calls] == [("edit", "卡片A")]


async def test_job_error_after_submit_does_not_turn_receipt_into_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    env = _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A")]))
    jid = _make_job(env)

    async def _deliver_boom(*_args: Any, **_kwargs: Any) -> None:
        raise KeyError("unexpected")

    monkeypatch.setattr(usecase, "_deliver_offline_receipts", _deliver_boom)

    await usecase._run_h_offline_job(jid)

    assert env.jobs.rows[jid]["status"] == "done"
    assert tg.calls == []
    assert [r for r in env.warns.reasons() if r.endswith(":after_submit_failed")], env.warns.events


async def test_job_late_cancel_check_failure_still_delivers_receipts(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    env = _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A"), TgOutMessage("卡片B")]))
    jid = _make_job(env)
    # get_job 第 1 次读任务、第 2 次开始前查取消、第 3 次提交以后查取消：只让第 3 次失败
    env.jobs.fail_get_on = {3}

    await usecase._run_h_offline_job(jid)

    assert env.jobs.rows[jid]["status"] == "done"
    assert [(c[0], c[3]) for c in tg.calls] == [("edit", "卡片A"), ("send", "卡片B")]
    assert [r for r in env.warns.reasons() if r.endswith(":job_cancel_check_failed")], env.warns.events


async def test_job_done_status_write_failure_still_delivers_receipts(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    env = _setup(monkeypatch, tg, _Offline([TgOutMessage("卡片A"), TgOutMessage("卡片B")]))
    jid = _make_job(env)
    real_update = env.jobs.update_job

    def _update(job_id: str, **kwargs: Any) -> None:
        if kwargs.get("status") == "done":
            raise sqlite3.OperationalError("database is locked")
        real_update(job_id, **kwargs)

    monkeypatch.setattr(env.jobs, "update_job", _update)

    await usecase._run_h_offline_job(jid)

    assert [(c[0], c[3]) for c in tg.calls] == [("edit", "卡片A"), ("send", "卡片B")]
    assert [r for r in env.warns.reasons() if r.endswith("mark_done:job_status_update_failed")], env.warns.events


async def test_job_shutdown_during_picker_says_nothing_was_submitted(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    env = _setup(monkeypatch, tg, _Offline())

    async def _picker_interrupted(*_args: Any, **_kwargs: Any) -> int:
        raise asyncio.CancelledError()

    monkeypatch.setattr(usecase, "start_offdir_picker", _picker_interrupted)
    jid = _make_job(env, ask_each=True)

    with pytest.raises(asyncio.CancelledError):
        await usecase._run_h_offline_job(jid)

    assert env.jobs.rows[jid]["status"] == "cancelled"
    assert len(tg.calls) == 1 and "没有提交任何链接" in tg.calls[0][3]
