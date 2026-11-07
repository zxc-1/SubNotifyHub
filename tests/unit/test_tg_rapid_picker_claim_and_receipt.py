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


# 三种提交按钮各自调用的 service 函数、成功时的返回值；回执都写进点按钮的那条消息
_SUBMIT_CASES = [
    ("go", "", "submit_rapid_selection", "⚡ 已提交所选 1 个文件的秒传"),
    ("dcfm", "", "submit_confirmed_rapid_directory", "⚡ 已提交整目录批量秒传"),
    ("dall", ":2", "preview_or_submit_rapid_directory", ("⚡ 已提交整目录批量秒传", None)),
]


@pytest.mark.parametrize(("action", "suffix", "func", "result"), _SUBMIT_CASES, ids=["go", "dcfm", "dall"])
async def test_submit_exception_releases_claim_for_retry(monkeypatch: pytest.MonkeyPatch, action: str, suffix: str, func: str, result: Any) -> None:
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
    if action == "dcfm":
        # 只有「确认整传」需要待确认目录；它在的时候清单上的其它按钮不处理（见 test_stale_picker_tap_…）
        pick_jobs.set_pending_dir(token, "ds", label="season1")

    with pytest.raises(RuntimeError):
        await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))
    await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))

    assert calls == [token, token]
    assert tg.kinds() == ["edit"]
    assert tg.calls[0][4] is None and "已提交" in tg.edits()[0]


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
    assert sum("批量秒传" in t for t in tg.edits()) == 1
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
    assert tg.edits() == ["📁 整传确认", "⚡ 已提交整目录批量秒传"]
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


# —— 会话结束以后才到的点击：polling 一条一条处理更新，连点两下时第二下要等第一下处理完、会话删掉以后才轮到 ——


async def test_late_taps_after_go_keep_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    token = _token("fa")

    await callbacks.process_rapid_callback(_cb("go", token))
    for action, suffix in [("go", ""), ("pick", ":1"), ("pcancel", ""), ("ppage", ":1"), ("dall", ":2")]:
        await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))

    assert facade.submits == [["fa"]]
    assert tg.kinds() == ["edit"]
    assert "已提交所选 1 个文件" in tg.edits()[0]


async def test_late_taps_after_cancel_keep_cancel_notice(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    token = _token("fa")

    await callbacks.process_rapid_callback(_cb("pcancel", token))
    for action, suffix in [("go", ""), ("pick", ":0"), ("pcancel", "")]:
        await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))

    assert facade.submits == []
    assert tg.edits() == ["❌ 已取消选择。"]


async def test_late_confirm_after_directory_cancel_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    calls, gate, _entered = _blocking_confirm(monkeypatch)
    gate.set()
    token = _token()
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    await callbacks.process_rapid_callback(_cb("dcxl", token))
    await callbacks.process_rapid_callback(_cb("dcfm", token))

    assert calls == []
    # 取消整传回到选择清单（同一个会话，按钮照常能点）；晚到的「确认整传」不提交，也不再改消息
    job = pick_jobs.get_pick_job(token)
    assert job is not None and not job.claimed
    assert tg.kinds() == ["edit"]
    assert tg.edits() == [callbacks.build_picker_text(job, _listing())]
    assert tg.calls[0][4] == callbacks.build_picker_keyboard(job, _listing())


async def test_directory_cancel_returns_to_picker_and_picking_continues(monkeypatch: pytest.MonkeyPatch) -> None:
    # 以前取消整传只剩一句「❌ 已取消整传。」，没有按钮，想换成逐个勾选只能重发链接
    tg = _Tg()
    facade = _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    token = _token()
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    await callbacks.process_rapid_callback(_cb("dcxl", token))
    await callbacks.process_rapid_callback(_cb("pick", f"{token}:1"))
    await callbacks.process_rapid_callback(_cb("go", token))

    assert "取消整传" not in "".join(tg.edits())
    assert len(facade.submits) == 1
    assert pick_jobs.get_pick_job(token) is None


async def test_late_taps_after_directory_confirm_keep_outcome(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    calls, gate, _entered = _blocking_confirm(monkeypatch)
    gate.set()
    token = _token()
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    await callbacks.process_rapid_callback(_cb("dcfm", token))
    await callbacks.process_rapid_callback(_cb("dcfm", token))
    await callbacks.process_rapid_callback(_cb("dcxl", token))

    assert calls == [token]
    # 结果直接写进确认提示那条消息：成功、失败都看得到真实结果，不再固定显示「✅ 已确认整传」
    assert tg.kinds() == ["edit"]
    assert tg.edits() == ["⚡ 已提交整目录批量秒传"]


def _patch_mount_directory_share(monkeypatch: pytest.MonkeyPatch, called: dict[str, Any]) -> None:
    """来源认不出、目录 ref 是挂载路径：整传不出确认提示，直接建批任务。"""

    async def _probe(_raw_url: str, **_kwargs: Any) -> service.RapidProbeOutcome:
        listing = RapidShareListing(entries=(RapidShareEntry(name="season1", size=0, is_dir=True, ref="/mount/season1"),), total=1)
        return service.RapidProbeOutcome(ok=True, provider="baidu_share", listing=listing)

    class _MountFacade:
        async def submit_dynamic_directory(self, *, path: str, **_kwargs: Any) -> SimpleNamespace:
            called.setdefault("paths", []).append(path)
            return SimpleNamespace(batch_id="batch-1")

    monkeypatch.setattr(callbacks, "probe_rapid_share", _probe)
    monkeypatch.setattr(service, "probe_rapid_share", _probe)
    monkeypatch.setattr(service, "get_rapid_facade", lambda: _MountFacade())
    monkeypatch.setattr(service, "schedule_rapid_batch_terminal_notification", _noop)


async def test_direct_whole_directory_result_lands_in_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    called: dict[str, Any] = {}
    _patch_mount_directory_share(monkeypatch, called)
    token = _token()

    await callbacks.process_rapid_callback(_cb("dall", f"{token}:0"))
    await callbacks.process_rapid_callback(_cb("dall", f"{token}:0"))
    await callbacks.process_rapid_callback(_cb("pick", f"{token}:0"))

    assert called["paths"] == ["/mount/season1"]
    # 结果写进清单那条消息、去掉按钮；不再另发一条、把还能点的旧清单留在上面
    assert tg.kinds() == ["edit"]
    assert tg.calls[0][4] is None and "批量秒传" in tg.edits()[0]


async def test_tap_on_unknown_session_still_says_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    token = _token("fa")
    pick_jobs.delete_pick_job(token)  # 不是自己结束的（过期清掉 / 重启丢了）

    await callbacks.process_rapid_callback(_cb("go", token))
    await callbacks.process_rapid_callback(_cb("pick", "nosuchtoken:0"))

    assert tg.edits() == ["⚠️ 选择会话已过期，请重新发送分享链接。"] * 2


# —— 什么都没交给网盘（没勾文件 / 整传预览不出东西 / 运行时没就绪）：清单留着能接着选，提示另发一条 ——


async def test_go_without_selection_keeps_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    token = _token()

    await callbacks.process_rapid_callback(_cb("go", token))

    assert facade.submits == []
    assert tg.kinds() == ["send"] and "尚未选择任何文件" in tg.calls[0][3]
    job = pick_jobs.get_pick_job(token)
    assert job is not None and not job.claimed

    await callbacks.process_rapid_callback(_cb("pick", f"{token}:0"))
    await callbacks.process_rapid_callback(_cb("go", token))
    assert facade.submits == [["fa"]]
    assert "已提交所选 1 个文件" in tg.edits()[-1]


class _EmptyDirectoryFacade(_BlockingFacade):
    """整传预览展开后一个文件都没有。"""

    async def preview_bridge_selection(self, **_kwargs: Any) -> tuple[int, int]:
        return 0, 0


async def test_empty_directory_preview_keeps_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _EmptyDirectoryFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    token = _token("fa")

    await callbacks.process_rapid_callback(_cb("dall", f"{token}:2"))

    assert tg.kinds() == ["send"] and "没有可秒传的文件" in tg.calls[0][3]
    job = pick_jobs.get_pick_job(token)
    assert job is not None and not job.claimed and job.selected == {"fa"}

    await callbacks.process_rapid_callback(_cb("go", token))
    assert facade.submits == [["fa"]]


async def test_confirm_directory_while_runtime_unavailable_keeps_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg)
    monkeypatch.setattr(service, "get_rapid_facade", lambda: None)
    token = _token()
    pick_jobs.set_pending_dir(token, "ds", label="season1")

    await callbacks.process_rapid_callback(_cb("dcfm", token))

    assert tg.kinds() == ["send"] and "秒传运行时未就绪" in tg.calls[0][3]
    job = pick_jobs.get_pick_job(token)
    assert job is not None and not job.claimed and job.pending_dir_ref == "ds"

    monkeypatch.setattr(service, "get_rapid_facade", lambda: facade)
    await callbacks.process_rapid_callback(_cb("dcfm", token))
    assert facade.submits == [["ds"]]
    assert "已提交所选" in tg.edits()[-1]


class _FailingSubmitFacade(_BlockingFacade):
    """交给网盘那一步报错：可能已经建了一部分任务。"""

    async def submit_selection(self, *, refs: list[str], **_kwargs: Any) -> list[SimpleNamespace]:
        self.submits.append(sorted(refs))
        raise RuntimeError("quark save failed")


async def test_submit_failure_still_ends_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """交给网盘以后才失败，不当「没提交」处理：会话结束、结果写进清单，再点不会再交一次。"""
    tg, facade = _Tg(), _FailingSubmitFacade()
    _setup(monkeypatch, tg, facade)
    token = _token("fa")

    await callbacks.process_rapid_callback(_cb("go", token))
    await callbacks.process_rapid_callback(_cb("go", token))

    assert facade.submits == [["fa"]]
    assert tg.kinds() == ["edit"] and "秒传所选文件失败" in tg.edits()[0]
    assert pick_jobs.get_pick_job(token) is None


def _preview_prompt(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """整传预览：记住待确认目录、返回确认提示（和真实 bridge 预览一样）。"""
    previews: list[str] = []

    async def _preview(token: str, _index: int) -> tuple[str, dict[str, Any]]:
        previews.append(token)
        pick_jobs.set_pending_dir(token, "ds", label="season1")
        return "📁 整传确认", {"inline_keyboard": [[{"text": "✅ 确认整传（3）", "callback_data": f"{_prefix()}dcfm:{token}"}]]}

    monkeypatch.setattr(service, "preview_or_submit_rapid_directory", _preview)
    return previews


# 整传确认提示在等用户点的时候，旧清单上排队的点击（连点、轮询模式排在后面的那几下）：以前勾选 / 翻页会把清单画回来、
# 盖掉确认提示和它的按钮；「提交」会把勾选的文件交出去，用户以为在确认整传。
_STALE_PICKER_TAPS = [("pick", ":1"), ("ppage", ":0"), ("din", ":2"), ("pall", ""), ("pclr", ""), ("go", ""), ("dall", ":2"), ("pcancel", "")]


@pytest.mark.parametrize(("action", "suffix"), _STALE_PICKER_TAPS, ids=[a for a, _s in _STALE_PICKER_TAPS])
async def test_stale_picker_tap_while_directory_confirm_is_pending_is_ignored(monkeypatch: pytest.MonkeyPatch, action: str, suffix: str) -> None:
    tg, facade = _Tg(), _BlockingFacade()
    facade.gate.set()
    _setup(monkeypatch, tg, facade)
    previews = _preview_prompt(monkeypatch)
    token = _token("fa")

    await callbacks.process_rapid_callback(_cb("dall", f"{token}:2"))
    calls_before = list(tg.calls)
    await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))

    assert tg.calls == calls_before
    assert tg.edits() == ["📁 整传确认"]
    assert previews == [token]
    assert facade.submits == []
    job = pick_jobs.get_pick_job(token)
    assert job is not None and job.pending_dir_ref == "ds" and job.selected == {"fa"}


async def test_unclear_confirm_prompt_edit_does_not_lock_the_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    # 确认提示没写进消息（编辑说不准）：用户看到的可能还是清单，不能因为「在等确认」就让清单点不动
    tg = _Tg(lambda text: None if "整传确认" in text else True)
    _setup(monkeypatch, tg)
    _preview_prompt(monkeypatch)
    token = _token()

    await callbacks.process_rapid_callback(_cb("dall", f"{token}:2"))
    await callbacks.process_rapid_callback(_cb("pick", f"{token}:1"))

    job = pick_jobs.get_pick_job(token)
    assert job is not None and job.pending_dir_ref is None and job.selected == {"fb"}
    assert len(tg.edits()) == 2 and tg.edits()[-1] == callbacks.build_picker_text(job, _listing())


async def test_confirm_prompt_edit_exception_does_not_lock_the_picker(monkeypatch: pytest.MonkeyPatch) -> None:
    tg = _Tg()
    _setup(monkeypatch, tg)
    _preview_prompt(monkeypatch)
    token = _token()

    async def _boom(chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        raise RuntimeError("telegram down")

    monkeypatch.setattr(callbacks, "tg_edit_message_kb", _boom)
    with pytest.raises(RuntimeError):
        await callbacks.process_rapid_callback(_cb("dall", f"{token}:2"))

    job = pick_jobs.get_pick_job(token)
    assert job is not None and job.pending_dir_ref is None and not job.claimed


INTERRUPTED = "⚠️ 提交途中服务停止：不确定有没有交给网盘。先到网盘里看看，没有再重新发送分享链接。"


_INTERRUPTIBLE_SUBMITS = [("go", "", "submit_rapid_selection"), ("dcfm", "", "submit_confirmed_rapid_directory")]


@pytest.mark.parametrize(("action", "suffix", "func"), _INTERRUPTIBLE_SUBMITS, ids=["go", "dcfm"])
async def test_service_stop_mid_submit_ends_session_and_says_unknown(monkeypatch: pytest.MonkeyPatch, action: str, suffix: str, func: str) -> None:
    # 停服打断提交时，提交可能已经交给网盘：会话按已结束处理（排队的再点不会重复提交），消息改成「不确定」，取消照常往上抛
    tg = _Tg(lambda _text: None)
    _setup(monkeypatch, tg)
    entered = asyncio.Event()

    async def _hang(*_args: Any, **_kwargs: Any) -> Any:
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(service, func, _hang)
    token = _token("fa")
    if action == "dcfm":
        pick_jobs.set_pending_dir(token, "ds", label="season1")

    task = asyncio.create_task(callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}")))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert pick_jobs.get_pick_job(token) is None and pick_jobs.pick_job_finished(token)
    # 只编辑一次（就是点按钮的那条清单）：说不准也不改发，不拖慢停机
    assert tg.calls == [("edit", CHAT, MID, INTERRUPTED, None)]
    await callbacks.process_rapid_callback(_cb(action, f"{token}{suffix}"))
    assert tg.kinds() == ["edit"]


async def test_service_stop_during_whole_directory_step_ends_session(monkeypatch: pytest.MonkeyPatch) -> None:
    # 整传这一步对挂载路径的来源是直接提交，事先分不出来：被打断时和提交一样按已结束、结果不确定处理
    tg = _Tg()
    _setup(monkeypatch, tg)
    entered = asyncio.Event()

    async def _hang(*_args: Any, **_kwargs: Any) -> Any:
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(service, "preview_or_submit_rapid_directory", _hang)
    token = _token("fa")

    task = asyncio.create_task(callbacks.process_rapid_callback(_cb("dall", f"{token}:2")))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert pick_jobs.get_pick_job(token) is None and pick_jobs.pick_job_finished(token)
    assert tg.calls == [("edit", CHAT, MID, INTERRUPTED, None)]
