"""115 离线重复确认（「跳过 / 仍然提交」）的结束与回执。

- 结束后晚到的点击不再把回执改成「该确认已过期」；
- 提交成功后的收尾出错不再显示「强制提交失败」，也不会让消息停在「正在强制提交…」；
- 最终回执编辑结果说不准时改发；
- 跳过和强制同时点只执行一个。

只替换 Telegram 接口、待确认记录存储、115 客户端 / Cookie 和回执卡片渲染；dedup 和 CALLBACK_GUARD 用真实实现。
"""

from __future__ import annotations

import asyncio
import threading
from importlib import import_module
from typing import Any, Callable, Optional

import pytest

from tg_bot.callbacks.prefixes import CBPrefix
from tg_bot.features.cloud115 import dedup

pytestmark = pytest.mark.asyncio

CHAT = 11
USER = 33
MID = 22
TOKEN = "tok-1"
URL = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567&dn=Demo.Movie"
# 交给 115 的是规范过的磁力（只留 btih），和正常提交一样
SUBMITTED_URL = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"
HANDLED_ANSWER = "已处理过，无需再点"
BUSY_ANSWER = "处理中，请勿重复点击"


class _Tg:
    """记录 Telegram 调用；progress / final 决定进度编辑和最终回执编辑返回 True 还是 None（None = 说不准）。"""

    def __init__(self, *, progress: Optional[bool] = True, final: Optional[bool] = True) -> None:
        self.progress = progress
        self.final = final
        self.calls: list[tuple] = []
        self._next_id = 900

    async def answer(self, qid: str, text: Any) -> None:
        self.calls.append(("answer", qid, str(text)))

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", chat_id, message_id, str(text), reply_markup))
        return self.progress if "正在强制提交" in str(text) else self.final

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear", chat_id, message_id))

    async def send_ret(self, chat_id: int, text: Any, reply_markup: Any = None) -> Optional[int]:
        self._next_id += 1
        self.calls.append(("send", chat_id, self._next_id, str(text), reply_markup))
        return self._next_id

    async def delete(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("delete", chat_id, message_id))

    def edits(self) -> list[str]:
        return [c[3] for c in self.calls if c[0] == "edit"]

    def last_edit_markup(self) -> Any:
        return [c for c in self.calls if c[0] == "edit"][-1][4]


class _Pending:
    """待确认记录（替代 sqlite 表）。dedup 经 asyncio.to_thread 调用这两个函数。"""

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.deleted: list[str] = []
        self.delete_error: Optional[BaseException] = None

    def add(self, token: str = TOKEN) -> str:
        self.rows[token] = {"token": token, "chat_id": CHAT, "user_id": USER, "url": URL, "key": "k", "wp_path_id": None, "cnt": 3, "created_at": 0}
        return token

    def get(self, token: str) -> Optional[dict[str, Any]]:
        row = self.rows.get(token)
        return dict(row) if row else None

    def delete(self, token: str) -> None:
        self.deleted.append(token)
        if self.delete_error is not None:
            raise self.delete_error
        self.rows.pop(token, None)


class _Cloud:
    """115 客户端替身：init_error / submit_error 让构造或提交抛异常；gate 让提交停住，模拟提交还在进行。"""

    def __init__(self) -> None:
        self.cookie = "cookie-x"
        self.init_error: Optional[BaseException] = None
        self.submit_error: Optional[BaseException] = None
        self.response: Any = {"state": True, "task_id": 77, "name": "响应标题"}
        self.inits: list[str] = []
        self.submits: list[tuple[str, Optional[int]]] = []
        self.closed = 0
        self.entered = asyncio.Event()
        self.gate: Optional[asyncio.Event] = None

    def client_class(self) -> type:
        cloud = self

        class _Client:
            def __init__(self, cookie: str) -> None:
                cloud.inits.append(cookie)
                if cloud.init_error is not None:
                    raise cloud.init_error

            async def add_offline_url(self, url: str, wp_path_id: Optional[int] = None) -> Any:
                cloud.submits.append((url, wp_path_id))
                cloud.entered.set()
                if cloud.gate is not None:
                    await asyncio.wait_for(cloud.gate.wait(), timeout=5)
                if cloud.submit_error is not None:
                    raise cloud.submit_error
                return cloud.response

            async def close(self) -> None:
                cloud.closed += 1

        return _Client


def _card(*, top1: str, top2: str, title: str, title_or_guess: str, url: str, chat_id: int, user_id: int, dedup_text: str) -> str:
    return f"{top1}|{top2}|{title}|{dedup_text}"


def _copy_kb(url: str, chat_id: int, user_id: int) -> dict[str, Any]:
    return {"inline_keyboard": [[{"text": "🔗 复制链接", "callback_data": f"copy:{chat_id}:{user_id}:{len(url)}"}]]}


def _offline_table() -> Any:
    # tg_bot.storage 的 __init__ 会把 tables 从包属性里删掉，字符串路径 setattr 找不到它，只能拿模块对象替换
    return import_module("tg_bot.storage.tables.offline")


def _setup(monkeypatch: pytest.MonkeyPatch, tg: _Tg, pending: _Pending, cloud: _Cloud) -> None:
    async def _resolve_wp(_client: Any) -> tuple[str, str, str]:
        return "default", "0", "默认目录"

    monkeypatch.setattr(dedup, "_HANDLED", {})
    monkeypatch.setattr("ports.tg_bot_api.tg_answer_callback", tg.answer)
    monkeypatch.setattr("ports.tg_bot_api.tg_edit_message_kb", tg.edit)
    monkeypatch.setattr("ports.tg_bot_api.tg_clear_keyboard", tg.clear)
    monkeypatch.setattr("ports.tg_bot_api.tg_send_message_ret", tg.send_ret)
    monkeypatch.setattr("ports.tg_bot_api.tg_delete_message", tg.delete)
    monkeypatch.setattr(_offline_table(), "get_pending_offline_dup", pending.get)
    monkeypatch.setattr(_offline_table(), "delete_pending_offline_dup", pending.delete)
    monkeypatch.setattr("tg_bot.features.cloud115.persistence.current_cloud115_cookie", lambda: cloud.cookie)
    monkeypatch.setattr("tg_bot.features.cloud115.persistence._cloud115_resolve_wp_path_id", _resolve_wp)
    monkeypatch.setattr(dedup, "Cloud115Client", cloud.client_class())
    monkeypatch.setattr("tg_bot.features.cloud115.templates._render_magnet_receipt_card", _card)
    monkeypatch.setattr("tg_bot.features.cloud115.templates._copy_link_kb", _copy_kb)


def _cb(action: str, token: str = TOKEN, *, user_id: int = USER, chat_id: int = CHAT, qid: str = "q") -> dict[str, Any]:
    data = f"{CBPrefix.C115_DUP}{action}:{token}" if token else f"{CBPrefix.C115_DUP}{action}"
    return {"id": qid, "data": data, "message": {"message_id": MID, "chat": {"id": chat_id}}, "from": {"id": user_id}}


async def _run(cb: dict[str, Any]) -> None:
    """走不到头（比如被锁卡住）就超时失败，而不是让整轮测试一直卡住。"""
    await asyncio.wait_for(dedup._process_115dup_callback_impl(cb), timeout=10)


async def _reached(event: asyncio.Event) -> None:
    await asyncio.wait_for(event.wait(), timeout=5)


def _fresh(monkeypatch: pytest.MonkeyPatch, *, tg: Optional[_Tg] = None) -> tuple[_Tg, _Pending, _Cloud]:
    tg = tg or _Tg()
    pending, cloud = _Pending(), _Cloud()
    _setup(monkeypatch, tg, pending, cloud)
    pending.add()
    return tg, pending, cloud


async def _late_tap_is_quiet(tg: _Tg, cloud: _Cloud, action: str = "force") -> None:
    calls_before, submits_before = len(tg.calls), list(cloud.submits)
    await _run(_cb(action, qid="late"))
    assert tg.calls[calls_before:] == [("answer", "late", HANDLED_ANSWER)]
    assert cloud.submits == submits_before


@pytest.mark.parametrize(
    ("first", "late", "receipt"),
    [
        ("force", "force", "✅ 已提交离线任务（强制）"),
        ("force", "skip", "✅ 已提交离线任务（强制）"),
        ("skip", "skip", "⏭️ 已跳过重复链接"),
        ("skip", "force", "⏭️ 已跳过重复链接"),
    ],
    ids=["force-then-force", "force-then-skip", "skip-then-skip", "skip-then-force"],
)
async def test_late_tap_after_outcome_keeps_receipt(monkeypatch: pytest.MonkeyPatch, first: str, late: str, receipt: str) -> None:
    tg, pending, cloud = _fresh(monkeypatch)

    await _run(_cb(first, qid="first"))

    assert receipt in tg.edits()[-1]
    assert tg.last_edit_markup() == _copy_kb(URL, CHAT, USER)
    assert pending.deleted == [TOKEN]
    await _late_tap_is_quiet(tg, cloud, late)
    assert pending.deleted == [TOKEN]


async def test_force_receipt_shows_task_and_response_title(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, pending, cloud = _fresh(monkeypatch)

    await _run(_cb("force"))

    assert tg.edits() == [
        "📥 正在强制提交（重复第3次）…|请稍候|Demo.Movie|重复第3次，强制中",
        "✅ 已提交离线任务（强制）|➕ 已创建离线任务（id=77）|响应标题|重复第3次，强制",
    ]
    assert cloud.submits == [(SUBMITTED_URL, None)]
    assert cloud.closed == 1
    assert ("answer", "q", "提交中…") in tg.calls


async def test_unknown_token_still_says_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, cloud = _fresh(monkeypatch)

    await _run(_cb("force", "never-issued"))

    assert tg.calls == [("answer", "q", "已过期"), ("clear", CHAT, MID), ("edit", CHAT, MID, "⚠️ 该确认已过期", {"inline_keyboard": []})]
    assert cloud.inits == []


def _break_hint(monkeypatch: pytest.MonkeyPatch, _pending: _Pending, _cloud: _Cloud) -> None:
    def _boom(_resp: Any) -> str:
        raise RuntimeError("hint parser broke")

    monkeypatch.setattr("integrations.cloud115.extract._extract_task_hint_from_resp", _boom)


def _break_title(monkeypatch: pytest.MonkeyPatch, _pending: _Pending, _cloud: _Cloud) -> None:
    def _boom(_resp: Any) -> str:
        raise RuntimeError("title parser broke")

    monkeypatch.setattr("tg_bot.features.cloud115.offline_submit_resp.extract_title_from_resp", _boom)


def _break_delete(_monkeypatch: pytest.MonkeyPatch, pending: _Pending, _cloud: _Cloud) -> None:
    pending.delete_error = RuntimeError("cannot schedule new futures after shutdown")


def _drop_cookie(_monkeypatch: pytest.MonkeyPatch, _pending: _Pending, cloud: _Cloud) -> None:
    cloud.cookie = ""


Breaker = Callable[[pytest.MonkeyPatch, _Pending, _Cloud], None]


@pytest.mark.parametrize(
    ("action", "breakers", "expected", "submits"),
    [
        ("force", (_break_hint,), ("✅ 已提交离线任务（强制）", "（已进入队列）", "|响应标题|"), 1),
        ("force", (_break_title,), ("✅ 已提交离线任务（强制）", "（id=77）", "|Demo.Movie|"), 1),
        ("force", (_break_delete,), ("✅ 已提交离线任务（强制）", "（id=77）"), 1),
        ("skip", (_break_delete,), ("⏭️ 已跳过重复链接",), 0),
        ("force", (_drop_cookie, _break_delete), ("❌ 未配置 CLOUD115_COOKIE",), 0),
    ],
    ids=["hint-parse-fails", "title-parse-fails", "force-delete-fails", "skip-delete-fails", "no-cookie-delete-fails"],
)
async def test_bookkeeping_failure_after_outcome_still_shows_receipt(
    monkeypatch: pytest.MonkeyPatch, action: str, breakers: tuple[Breaker, ...], expected: tuple[str, ...], submits: int
) -> None:
    tg, pending, cloud = _fresh(monkeypatch)
    for breaker in breakers:
        breaker(monkeypatch, pending, cloud)

    await _run(_cb(action))

    final = tg.edits()[-1]
    for text in expected:
        assert text in final
    assert all("强制提交失败" not in text for text in tg.edits())
    assert len(cloud.submits) == submits
    await _late_tap_is_quiet(tg, cloud)


def _fail_init(_monkeypatch: pytest.MonkeyPatch, cloud: _Cloud) -> None:
    cloud.init_error = RuntimeError("bad cookie format")


def _fail_resolve(monkeypatch: pytest.MonkeyPatch, _cloud: _Cloud) -> None:
    async def _boom(_client: Any) -> tuple[str, str, str]:
        raise KeyError("wp")

    monkeypatch.setattr("tg_bot.features.cloud115.persistence._cloud115_resolve_wp_path_id", _boom)


def _fail_submit(_monkeypatch: pytest.MonkeyPatch, cloud: _Cloud) -> None:
    cloud.submit_error = RuntimeError("115 says no")


@pytest.mark.parametrize(
    ("fail", "reason", "submits", "closed"),
    [(_fail_init, "bad cookie format", 0, 0), (_fail_resolve, "'wp'", 0, 1), (_fail_submit, "115 says no", 1, 1)],
    ids=["client-init", "resolve-dir", "submit"],
)
async def test_submit_failure_ends_prompt_with_failure_receipt(
    monkeypatch: pytest.MonkeyPatch, fail: Callable[[pytest.MonkeyPatch, _Cloud], None], reason: str, submits: int, closed: int
) -> None:
    tg, pending, cloud = _fresh(monkeypatch)
    fail(monkeypatch, cloud)

    await _run(_cb("force"))

    assert tg.edits()[-1] == f"❌ 强制提交失败|⚠️ 原因：{reason}|Demo.Movie|重复第3次，强制失败"
    assert tg.last_edit_markup() == _copy_kb(URL, CHAT, USER)
    assert len(cloud.submits) == submits
    assert cloud.closed == closed
    assert pending.deleted == [TOKEN]
    assert TOKEN not in pending.rows
    await _late_tap_is_quiet(tg, cloud)


@pytest.mark.parametrize(
    ("message", "shown"),
    [("x" * 120, "x" * 120), ("x" * 121, "x" * 118 + "…"), ("  spaced out  ", "spaced out"), ("", "失败")],
    ids=["120-kept", "121-cut", "stripped", "empty"],
)
async def test_failure_reason_is_trimmed(monkeypatch: pytest.MonkeyPatch, message: str, shown: str) -> None:
    tg, _pending, cloud = _fresh(monkeypatch)
    cloud.submit_error = RuntimeError(message)

    await _run(_cb("force"))

    assert f"|⚠️ 原因：{shown}|" in tg.edits()[-1]


def _no_change(_cloud: _Cloud) -> None:
    return None


@pytest.mark.parametrize(
    ("action", "prepare", "receipt", "copy_button"),
    [
        ("force", _no_change, "✅ 已提交离线任务（强制）", True),
        ("force", lambda c: setattr(c, "submit_error", RuntimeError("115 says no")), "❌ 强制提交失败", True),
        ("skip", _no_change, "⏭️ 已跳过重复链接", True),
        ("force", lambda c: setattr(c, "cookie", ""), "❌ 未配置 CLOUD115_COOKIE", False),
    ],
    ids=["force-ok", "force-failed", "skip", "missing-cookie"],
)
async def test_unclear_final_edit_resends_receipt(
    monkeypatch: pytest.MonkeyPatch, action: str, prepare: Callable[[_Cloud], None], receipt: str, copy_button: bool
) -> None:
    tg, _pending, cloud = _fresh(monkeypatch, tg=_Tg(final=None))
    prepare(cloud)

    await _run(_cb(action))

    sends = [c for c in tg.calls if c[0] == "send"]
    assert len(sends) == 1
    assert receipt in sends[0][3]
    assert sends[0][4] == (_copy_kb(URL, CHAT, USER) if copy_button else None)
    assert tg.calls[-1] == ("delete", CHAT, MID)


async def test_unclear_progress_edit_does_not_resend(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, _cloud = _fresh(monkeypatch, tg=_Tg(progress=None))

    await _run(_cb("force"))

    assert [c for c in tg.calls if c[0] in {"send", "delete"}] == []
    assert "✅ 已提交离线任务（强制）" in tg.edits()[-1]


async def test_missing_cookie_ends_prompt_without_client(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, pending, cloud = _fresh(monkeypatch)
    cloud.cookie = ""

    await _run(_cb("force"))

    assert tg.edits()[-1] == "❌ 未配置 CLOUD115_COOKIE，请先 /115login 扫码登录"
    assert tg.last_edit_markup() == {"inline_keyboard": []}
    assert cloud.inits == []
    assert TOKEN not in pending.rows
    await _late_tap_is_quiet(tg, cloud)


@pytest.mark.parametrize("second", ["force", "skip"])
async def test_tap_while_force_in_flight_is_busy(monkeypatch: pytest.MonkeyPatch, second: str) -> None:
    tg, pending, cloud = _fresh(monkeypatch)
    cloud.gate = asyncio.Event()

    first = asyncio.create_task(_run(_cb("force", qid="first")))
    try:
        await _reached(cloud.entered)
        await _run(_cb(second, qid="second"))
        assert ("answer", "second", BUSY_ANSWER) in tg.calls
        assert pending.deleted == []
    finally:
        cloud.gate.set()
        await first

    assert len(cloud.submits) == 1
    assert pending.deleted == [TOKEN]
    assert "✅ 已提交离线任务（强制）" in tg.edits()[-1]
    assert all("已跳过" not in text for text in tg.edits())


@pytest.mark.parametrize("second", ["force", "skip"])
async def test_tap_that_read_prompt_before_it_was_handled_does_nothing(monkeypatch: pytest.MonkeyPatch, second: str) -> None:
    """第二下读到记录时第一下还在提交；等它拿到锁，第一下已经处理完。只靠锁拦不住，要在锁里再认一次。"""
    tg, pending, cloud = _fresh(monkeypatch)
    cloud.gate = asyncio.Event()
    second_read, first_done = threading.Event(), threading.Event()
    reads: list[str] = []

    def _get(token: str) -> Optional[dict[str, Any]]:
        row = pending.get(token)
        reads.append(token)
        if len(reads) == 2:
            second_read.set()
            first_done.wait(timeout=5)
        return row

    monkeypatch.setattr(_offline_table(), "get_pending_offline_dup", _get)

    first = asyncio.create_task(_run(_cb("force", qid="first")))
    late = None
    try:
        await _reached(cloud.entered)
        late = asyncio.create_task(_run(_cb(second, qid="second")))
        assert await asyncio.to_thread(second_read.wait, 5)
        cloud.gate.set()
        await first
    finally:
        cloud.gate.set()
        first_done.set()
        if late is not None:
            await late

    assert ("answer", "second", HANDLED_ANSWER) in tg.calls
    assert len(cloud.submits) == 1
    assert pending.deleted == [TOKEN]
    assert "✅ 已提交离线任务（强制）" in tg.edits()[-1]
    assert all("已跳过" not in text for text in tg.edits())


async def test_handled_prompt_is_remembered_for_the_pending_row_lifetime(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, _cloud = _fresh(monkeypatch)
    clock = {"now": 1000.0}
    monkeypatch.setattr(dedup, "_monotonic", lambda: clock["now"])

    await _run(_cb("skip", qid="q1"))
    clock["now"] = 1000.0 + 1800
    await _run(_cb("skip", qid="q2"))
    clock["now"] = 1000.0 + 1801
    await _run(_cb("skip", qid="q3"))

    assert [c for c in tg.calls if c[0] == "answer"] == [("answer", "q1", "已跳过"), ("answer", "q2", HANDLED_ANSWER), ("answer", "q3", "已过期")]


async def test_marking_a_prompt_forgets_expired_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"now": 0.0}
    handled: dict[str, float] = {}
    monkeypatch.setattr(dedup, "_HANDLED", handled)
    monkeypatch.setattr(dedup, "_monotonic", lambda: clock["now"])

    dedup._mark_handled("a")
    clock["now"] = 1800.0
    dedup._mark_handled("b")
    assert set(handled) == {"a", "b"}
    clock["now"] = 1801.0
    dedup._mark_handled("c")
    assert set(handled) == {"b", "c"}


@pytest.mark.parametrize(
    ("action", "token", "user_id", "chat_id", "answer"),
    [
        ("force", TOKEN, 999, CHAT, "无权限"),
        # 确认记录同时绑定聊天和发起人：同一个人从别的聊天点进来也不算本人操作
        ("force", TOKEN, USER, 44, "无权限"),
        ("retry", TOKEN, USER, CHAT, "未知操作"),
        ("force", "", USER, CHAT, "无效"),
    ],
    ids=["other-user", "other-chat", "unknown-action", "no-token"],
)
async def test_rejected_tap_leaves_prompt_open(monkeypatch: pytest.MonkeyPatch, action: str, token: str, user_id: int, chat_id: int, answer: str) -> None:
    tg, pending, cloud = _fresh(monkeypatch)

    await _run(_cb(action, token, user_id=user_id, chat_id=chat_id))

    assert tg.calls == [("answer", "q", answer)]
    assert TOKEN in pending.rows
    assert cloud.inits == []
    await _run(_cb("skip", qid="owner"))
    assert ("answer", "owner", "已跳过") in tg.calls


# 结果说不准的几种：链接已经交给 115 以后超时、服务停止打断提交。不能报成功也不能报失败，请用户先去 115 离线列表看。
UNCERTAIN = "115 没有及时回应，可能已经提交：先到 115 离线列表看看，没有再重发"
ReadTimeout = type("ReadTimeout", (Exception,), {})


@pytest.mark.parametrize("error", [TimeoutError("cloud115 add_url timeout after 30.0s"), ReadTimeout("timed out")], ids=["wait-for", "sdk-read-timeout"])
async def test_submit_timeout_says_result_unknown(monkeypatch: pytest.MonkeyPatch, error: BaseException) -> None:
    tg, pending, cloud = _fresh(monkeypatch)
    cloud.submit_error = error

    await _run(_cb("force"))

    assert tg.edits()[-1] == f"⚠️ 提交结果不确定|⚠️ {UNCERTAIN}|Demo.Movie|重复第3次，结果不确定"
    assert tg.last_edit_markup() == _copy_kb(URL, CHAT, USER)
    assert pending.deleted == [TOKEN]
    await _late_tap_is_quiet(tg, cloud)


async def test_timeout_before_handing_link_to_115_is_a_plain_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, cloud = _fresh(monkeypatch)

    async def _slow(_client: Any) -> tuple[str, str, str]:
        raise TimeoutError("cloud115 downpath timeout after 30.0s")

    monkeypatch.setattr("tg_bot.features.cloud115.persistence._cloud115_resolve_wp_path_id", _slow)

    await _run(_cb("force"))

    assert tg.edits()[-1] == "❌ 强制提交失败|⚠️ 原因：cloud115 downpath timeout after 30.0s|Demo.Movie|重复第3次，强制失败"
    assert cloud.submits == []


async def test_service_stop_mid_submit_says_interrupted_and_keeps_cancelling(monkeypatch: pytest.MonkeyPatch) -> None:
    # 只编辑一次（编辑说不准也不改发，不拖慢停机），取消照常往上抛
    tg, _pending, cloud = _fresh(monkeypatch, tg=_Tg(final=None))
    cloud.gate = asyncio.Event()

    task = asyncio.create_task(_run(_cb("force")))
    await _reached(cloud.entered)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert tg.edits()[-1] == "⚠️ 提交途中服务停止|不确定 115 有没有收到：先到 115 离线列表看看，没有再重发链接|Demo.Movie|重复第3次，结果不确定"
    assert tg.last_edit_markup() == _copy_kb(URL, CHAT, USER)
    assert [c for c in tg.calls if c[0] in {"send", "delete"}] == []
    assert cloud.closed == 1


@pytest.mark.parametrize(
    ("action", "broken", "receipt"),
    [
        ("force", "✅", f"✅ 已提交离线任务（强制）\n➕ 已创建离线任务（id=77）\n{URL}"),
        ("skip", "⏭️", f"⏭️ 已跳过重复链接\n🧾 重复第3次，已跳过\n{URL}"),
    ],
    ids=["force", "skip"],
)
async def test_receipt_card_failure_falls_back_to_plain_text(monkeypatch: pytest.MonkeyPatch, action: str, broken: str, receipt: str) -> None:
    # 结果已定（已经提交或已经跳过）：卡片排版出错也要有回执，不能停在「正在强制提交…」或确认按钮上
    tg, pending, _cloud = _fresh(monkeypatch)

    def _card_or_boom(**fields: Any) -> str:
        if str(fields["top1"]).startswith(broken):
            raise ValueError("bad template")
        return _card(**fields)

    monkeypatch.setattr("tg_bot.features.cloud115.templates._render_magnet_receipt_card", _card_or_boom)

    await _run(_cb(action))

    assert tg.edits()[-1] == receipt
    assert pending.deleted == [TOKEN]


async def test_copy_button_failure_still_leaves_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, _pending, cloud = _fresh(monkeypatch)

    def _boom(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("session db locked")

    monkeypatch.setattr("tg_bot.features.cloud115.templates._copy_link_kb", _boom)

    await _run(_cb("force"))

    assert tg.edits()[-1] == "✅ 已提交离线任务（强制）|➕ 已创建离线任务（id=77）|响应标题|重复第3次，强制"
    assert tg.last_edit_markup() == {"inline_keyboard": []}
    assert len(cloud.submits) == 1


@pytest.mark.parametrize(
    ("action", "receipt"),
    [
        ("skip", "⏭️ 已跳过重复链接|🧾 重复第3次，已跳过||第3次已跳过"),
        ("force", "✅ 已提交离线任务（强制）|➕ 已创建离线任务（id=77）|响应标题|重复第3次，强制"),
    ],
    ids=["skip", "force"],
)
async def test_title_parse_failure_still_handles_the_tap(monkeypatch: pytest.MonkeyPatch, action: str, receipt: str) -> None:
    tg, pending, _cloud = _fresh(monkeypatch)

    def _boom(_url: str) -> tuple[str, str]:
        raise ValueError("odd url")

    monkeypatch.setattr("integrations.cloud115.extract._offline_title_and_brief", _boom)

    await _run(_cb(action))

    assert tg.edits()[-1] == receipt
    assert pending.deleted == [TOKEN]


BTIH = "0123456789abcdef0123456789abcdef01234567"


async def test_force_submits_the_same_canonical_magnet_as_regular_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    # 主流程把磁力规范成 magnet:?xt=urn:btih:<hash> 再提交（tr / dn 等参数和 TG 拆出来的空格都去掉）；以前「仍然提交」原样提交待确认记录里的链接
    tg, pending, cloud = _fresh(monkeypatch)
    raw = f"magnet:?xt=urn:btih:{BTIH.upper()}&dn=Demo.Movie&tr=udp://tracker.example:80"
    pending.rows[TOKEN]["url"] = raw

    await _run(_cb("force"))

    assert cloud.submits == [(f"magnet:?xt=urn:btih:{BTIH}", None)]
    assert tg.edits()[-1].startswith("✅ 已提交离线任务（强制）")


async def test_force_with_broken_magnet_fails_without_submitting(monkeypatch: pytest.MonkeyPatch) -> None:
    tg, pending, cloud = _fresh(monkeypatch)
    pending.rows[TOKEN]["url"] = "magnet:?dn=no-hash-here"

    await _run(_cb("force"))

    assert cloud.submits == []
    assert tg.edits()[-1].startswith("❌ 强制提交失败|⚠️ 原因：错误的链接（")
    assert pending.deleted == [TOKEN]
