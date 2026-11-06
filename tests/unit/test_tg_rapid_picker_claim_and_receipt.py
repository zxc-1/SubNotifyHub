"""秒传选择清单：提交途中再点（重复点提交 / 点取消 / 点浏览）不会再提交一次，也不会盖掉回执；提交回执编辑说不准时改发。

只替换 Telegram 接口、分享探测和网盘 facade；pick_jobs / callbacks / service 用真实实现。
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any, Callable, Optional

import pytest

from services.netdisk_rapid.models import RapidShareEntry, RapidShareListing
from tg_bot.features.rapid import callbacks, pick_jobs, service

pytestmark = pytest.mark.asyncio

CHAT = 1001
MID = 555


def setup_function() -> None:
    pick_jobs.reset_pick_jobs()


def _listing() -> RapidShareListing:
    return RapidShareListing(
        entries=(
            RapidShareEntry(name="a.mkv", size=100, is_dir=False, ref="fa"),
            RapidShareEntry(name="b.mkv", size=200, is_dir=False, ref="fb"),
            RapidShareEntry(name="season1", size=0, is_dir=True, ref="ds"),
        ),
        total=3,
    )


def _prefix() -> str:
    from importlib import import_module

    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.RAPID)


def _cb(action: str, arg: str) -> dict[str, Any]:
    return {"id": "cb-1", "data": f"{_prefix()}{action}:{arg}", "message": {"message_id": MID, "chat": {"id": CHAT}}}


async def _let_others_run(rounds: int = 5) -> None:
    for _ in range(rounds):
        await asyncio.sleep(0)


async def _reached(event: asyncio.Event) -> None:
    """等被测代码走到某一步；走不到（比如提交没被调用）就超时失败，而不是让整轮测试一直卡住。"""
    await asyncio.wait_for(event.wait(), timeout=5)


class _Tg:
    """记录 Telegram 调用；edit_result(text) 决定编辑返回 True / None（None = 说不准）。"""

    def __init__(self, edit_result: Callable[[str], Optional[bool]] = lambda _text: True) -> None:
        self.edit_result = edit_result
        self.calls: list[tuple] = []
        self._next_id = 900

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", chat_id, message_id, str(text), reply_markup))
        return self.edit_result(str(text))

    async def send(self, chat_id: int, text: Any, reply_markup: Any = None) -> None:
        self.calls.append(("send", chat_id, 0, str(text), reply_markup))

    async def send_ret(self, chat_id: int, text: Any, reply_markup: Any = None) -> Optional[int]:
        self._next_id += 1
        self.calls.append(("send", chat_id, self._next_id, str(text), reply_markup))
        return self._next_id

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("delete", chat_id, message_id))

    async def answer(self, *_args: Any, **_kwargs: Any) -> None:
        return None

    def edits(self) -> list[str]:
        return [c[3] for c in self.calls if c[0] == "edit"]

    def kinds(self) -> list[str]:
        return [c[0] for c in self.calls]


class _BlockingFacade:
    """夸克 bridge 逐文件提交：第一次 submit_selection 停在 gate 上，模拟提交还在进行。"""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()
        self.submits: list[list[str]] = []
        self.share_lister = SimpleNamespace(
            detect=lambda _url, _pw: SimpleNamespace(provider="quark_share", share_id="q"),
            is_bridge=lambda _detected: True,
            is_dynamic=lambda _detected: False,
        )

    async def submit_selection(self, *, refs: list[str], **_kwargs: Any) -> list[SimpleNamespace]:
        self.submits.append(sorted(refs))
        self.entered.set()
        await self.gate.wait()
        return [SimpleNamespace(task_id=f"task-{i}", status="pending") for i, _ in enumerate(refs)]


async def _noop(*_args: Any, **_kwargs: Any) -> None:
    return None


def _setup(monkeypatch: pytest.MonkeyPatch, tg: _Tg, facade: Any = None) -> None:
    async def _probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        return service.RapidProbeOutcome(ok=True, provider="quark_share", listing=_listing())

    monkeypatch.setattr(callbacks, "tg_answer_callback", tg.answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", tg.edit)
    monkeypatch.setattr(callbacks, "tg_send_message", tg.send)
    monkeypatch.setattr("ports.tg_bot_api.tg_send_message_ret", tg.send_ret)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", tg.delete)
    monkeypatch.setattr(callbacks, "probe_rapid_share", _probe)
    monkeypatch.setattr(service, "probe_rapid_share", _probe)
    monkeypatch.setattr(service, "schedule_rapid_task_terminal_notification_for_id", _noop)
    monkeypatch.setattr(service, "schedule_rapid_multi_task_terminal_notification", _noop)
    if facade is not None:
        monkeypatch.setattr(service, "get_rapid_facade", lambda: facade)


def _token(*refs: str) -> str:
    token = pick_jobs.create_pick_job(chat_id=CHAT, user_id=2002, url="https://pan.quark.cn/s/q", password=None)
    for ref in refs:
        pick_jobs.toggle_selection(token, ref)
    return token


async def test_double_tap_go_submits_once(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    _setup(monkeypatch, tg, facade)
    token = _token("fa", "fb")

    first = asyncio.create_task(callbacks.process_rapid_callback(_cb("go", token)))
    await _reached(facade.entered)
    second = asyncio.create_task(callbacks.process_rapid_callback(_cb("go", token)))
    await _let_others_run()
    facade.gate.set()
    await asyncio.gather(first, second)

    assert facade.submits == [["fa", "fb"]]
    assert sum("已提交所选 2 个文件" in t for t in tg.edits()) == 1
    assert pick_jobs.get_pick_job(token) is None


async def test_cancel_tap_while_go_in_flight_does_not_claim_cancelled(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    _setup(monkeypatch, tg, facade)
    token = _token("fa")

    go = asyncio.create_task(callbacks.process_rapid_callback(_cb("go", token)))
    await _reached(facade.entered)
    await callbacks.process_rapid_callback(_cb("pcancel", token))
    facade.gate.set()
    await go

    assert not any("已取消选择" in t for t in tg.edits())
    assert "已提交所选 1 个文件" in tg.edits()[-1]


def _slow_probe_gate(monkeypatch: pytest.MonkeyPatch) -> asyncio.Event:
    """浏览按钮那一下的探测停在 gate 上（提交走 service 自己的探测，不受影响）。"""
    gate = asyncio.Event()

    async def _slow_probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        await gate.wait()
        return service.RapidProbeOutcome(ok=True, provider="quark_share", listing=_listing())

    monkeypatch.setattr(callbacks, "probe_rapid_share", _slow_probe)
    return gate


# 勾选第 2 个文件 / 进第 3 项目录 / 全选本页：三种都要先探测分享，探测期间可能有人点了提交
_BROWSE_TAPS = [("pick", ":1"), ("din", ":2"), ("pall", "")]


@pytest.mark.parametrize(("action", "suffix"), _BROWSE_TAPS)
async def test_browse_tap_racing_go_does_not_overwrite_receipt(monkeypatch: pytest.MonkeyPatch, action: str, suffix: str) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()  # 提交本身不卡，卡的是浏览那一下的探测
    _setup(monkeypatch, tg, facade)
    probe_gate = _slow_probe_gate(monkeypatch)
    token = _token("fa")

    browse = asyncio.create_task(callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}")))
    await _let_others_run()
    await callbacks.process_rapid_callback(_cb("go", token))
    probe_gate.set()
    await browse

    assert facade.submits == [["fa"]]
    assert len(tg.edits()) == 1 and "已提交所选 1 个文件" in tg.edits()[0]


@pytest.mark.parametrize(("action", "suffix"), _BROWSE_TAPS)
async def test_browse_tap_landing_while_go_in_flight_changes_nothing(monkeypatch: pytest.MonkeyPatch, action: str, suffix: str) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    _setup(monkeypatch, tg, facade)
    probe_gate = _slow_probe_gate(monkeypatch)
    token = _token("fa")

    browse = asyncio.create_task(callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}")))
    await _let_others_run()
    go = asyncio.create_task(callbacks.process_rapid_callback(_cb("go", token)))
    await _reached(facade.entered)
    probe_gate.set()
    await browse  # 提交还卡在网盘那边，浏览这一下先回来

    job = pick_jobs.get_pick_job(token)
    assert job is not None and job.selected == {"fa"} and job.cwd_ref == "0"
    assert tg.edits() == []
    facade.gate.set()
    await go
    assert facade.submits == [["fa"]]
    assert len(tg.edits()) == 1 and "已提交所选 1 个文件" in tg.edits()[0]


async def test_page_tap_racing_go_does_not_redraw_picker_over_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    probe_gate = _slow_probe_gate(monkeypatch)
    token = _token("fa")

    page = asyncio.create_task(callbacks.process_rapid_callback(_cb("ppage", f"{token}:0")))
    await _let_others_run()  # 翻页不用探测就改好了状态，停在重画清单前的探测上
    await callbacks.process_rapid_callback(_cb("go", token))
    probe_gate.set()
    await page

    assert facade.submits == [["fa"]]
    assert len(tg.edits()) == 1 and "已提交所选 1 个文件" in tg.edits()[0]


async def test_go_receipt_resent_when_edit_result_unclear(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(lambda text: None if "已提交所选" in text else True), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    token = _token("fa")

    await callbacks.process_rapid_callback(_cb("go", token))

    assert tg.kinds() == ["edit", "send", "delete"]
    assert tg.calls[0][2] == MID and tg.calls[0][4] is None
    assert tg.calls[1][3] == tg.calls[0][3]
    assert tg.calls[2] == ("delete", CHAT, MID)


# 三种提交按钮各自调用的 service 函数、成功时的返回值，以及回执落在哪儿（编辑原消息 / 另发一条）
_SUBMIT_CASES = [
    ("go", "", "submit_rapid_selection", "⚡ 已提交所选 1 个文件的秒传", "edit"),
    ("dcfm", "", "submit_confirmed_rapid_directory", "⚡ 已提交整目录批量秒传", "send"),
    ("dall", ":2", "preview_or_submit_rapid_directory", ("⚡ 已提交整目录批量秒传", None), "send"),
]


@pytest.mark.parametrize(("action", "suffix", "func", "result", "lands"), _SUBMIT_CASES, ids=["go", "dcfm", "dall"])
async def test_submit_exception_releases_claim_for_retry(monkeypatch: pytest.MonkeyPatch, action: str, suffix: str, func: str, result: Any, lands: str) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    calls: list[str] = []

    async def _flaky(token: str, *_args: Any, **_kwargs: Any) -> Any:
        calls.append(token)
        if len(calls) == 1:
            raise RuntimeError("facade crashed")
        return result

    monkeypatch.setattr(service, func, _flaky)
    token = _token("fa")
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    with pytest.raises(RuntimeError):
        await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))
    await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))

    assert calls == [token, token]
    landed = [c[3] for c in tg.calls if c[0] == lands]
    assert landed and "已提交" in landed[-1]


def _blocking_confirm(monkeypatch: pytest.MonkeyPatch) -> tuple[list[str], asyncio.Event, asyncio.Event]:
    calls: list[str] = []
    gate, entered = asyncio.Event(), asyncio.Event()

    async def _confirm(token: str) -> str:
        calls.append(token)
        entered.set()
        await gate.wait()
        return "⚡ 已提交整目录批量秒传"

    monkeypatch.setattr(service, "submit_confirmed_rapid_directory", _confirm)
    return calls, gate, entered


async def test_double_tap_confirm_directory_submits_once(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    calls, gate, entered = _blocking_confirm(monkeypatch)
    token = _token()
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    first = asyncio.create_task(callbacks.process_rapid_callback(_cb("dcfm", token)))
    await _reached(entered)
    second = asyncio.create_task(callbacks.process_rapid_callback(_cb("dcfm", token)))
    await _let_others_run()
    gate.set()
    await asyncio.gather(first, second)

    assert calls == [token]
    assert sum("批量秒传" in c[3] for c in tg.calls if c[0] == "send") == 1
    assert pick_jobs.get_pick_job(token) is None


async def test_cancel_directory_tap_while_confirm_in_flight_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    calls, gate, entered = _blocking_confirm(monkeypatch)
    token = _token()
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    confirm = asyncio.create_task(callbacks.process_rapid_callback(_cb("dcfm", token)))
    await _reached(entered)
    await callbacks.process_rapid_callback(_cb("dcxl", token))
    gate.set()
    await confirm

    assert calls == [token]
    assert not any("取消整传" in t for t in tg.edits())


_PROMPT_KB = {"inline_keyboard": [[{"text": "✅ 确认整传（3）", "callback_data": "x"}]]}


def _stub_directory_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    """整传先出确认提示（bridge 的做法），确认后提交成功。"""

    async def _preview(token: str, dir_index: int) -> tuple[str, dict[str, Any]]:
        del dir_index
        pick_jobs.set_pending_dir(token, "ds", label="season1")
        return "📁 整传确认", _PROMPT_KB

    async def _confirm(_token: str) -> str:
        return "⚡ 已提交整目录批量秒传"

    monkeypatch.setattr(service, "preview_or_submit_rapid_directory", _preview)
    monkeypatch.setattr(service, "submit_confirmed_rapid_directory", _confirm)


async def test_directory_preview_releases_claim_so_confirm_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    _stub_directory_preview(monkeypatch)
    token = _token()

    await callbacks.process_rapid_callback(_cb("dall", f"{token}:2"))
    await callbacks.process_rapid_callback(_cb("dcfm", token))

    assert tg.calls[0][3:] == ("📁 整传确认", _PROMPT_KB)
    assert any(c[0] == "send" and "批量秒传" in c[3] for c in tg.calls)
    assert pick_jobs.get_pick_job(token) is None


async def test_directory_prompt_holds_session_until_written(monkeypatch: pytest.MonkeyPatch) -> None:
    """确认提示还没写进消息时，旧清单上的「提交」不处理：提示晚到一步会盖掉提交回执。"""
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    _stub_directory_preview(monkeypatch)
    edit_gate, editing = asyncio.Event(), asyncio.Event()
    plain_edit = tg.edit

    async def _slow_prompt_edit(chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        if "整传确认" in str(text):
            editing.set()
            await edit_gate.wait()
        return await plain_edit(chat_id, message_id, text, reply_markup=reply_markup)

    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _slow_prompt_edit)
    token = _token("fa")

    dall = asyncio.create_task(callbacks.process_rapid_callback(_cb("dall", f"{token}:2")))
    await _reached(editing)
    await callbacks.process_rapid_callback(_cb("go", token))
    edit_gate.set()
    await dall

    assert facade.submits == []
    job = pick_jobs.get_pick_job(token)
    assert job is not None and not job.claimed and job.pending_dir_ref == "ds"
    assert tg.edits() == ["📁 整传确认"]


async def test_directory_prompt_edit_failure_still_releases_session(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    _stub_directory_preview(monkeypatch)

    async def _broken_edit(*_args: Any, **_kwargs: Any) -> Optional[bool]:
        raise RuntimeError("telegram down")

    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _broken_edit)
    token = _token()

    with pytest.raises(RuntimeError):
        await callbacks.process_rapid_callback(_cb("dall", f"{token}:2"))

    job = pick_jobs.get_pick_job(token)
    assert job is not None and not job.claimed


async def test_double_tap_whole_directory_submits_once(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    calls: list[str] = []
    gate, entered = asyncio.Event(), asyncio.Event()

    async def _direct_submit(token: str, dir_index: int) -> tuple[str, None]:
        calls.append(f"{token}:{dir_index}")
        entered.set()
        await gate.wait()
        return "⚡ 已提交整目录批量秒传", None

    monkeypatch.setattr(service, "preview_or_submit_rapid_directory", _direct_submit)
    token = _token()

    first = asyncio.create_task(callbacks.process_rapid_callback(_cb("dall", f"{token}:2")))
    await _reached(entered)
    second = asyncio.create_task(callbacks.process_rapid_callback(_cb("dall", f"{token}:2")))
    await _let_others_run()
    gate.set()
    await asyncio.gather(first, second)

    assert calls == [f"{token}:2"]
    assert pick_jobs.get_pick_job(token) is None
