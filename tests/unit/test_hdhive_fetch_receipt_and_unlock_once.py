"""HDHive 获取 / 解锁资源：最终回执保留链接和按钮；同一个资源同时只解锁一次；解锁后的链接写回会话。"""

from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from tg_bot.features.hdhive import callbacks
from tg_bot.features.hdhive import service as real_service
from tg_bot.features.hdhive.errors import HDHiveUnlockUncertain

pytestmark = pytest.mark.asyncio

QUARK_URL = "https://pan.quark.cn/s/abc123"
URL_115 = "https://115cdn.com/s/swabc?password=x1y2"


class _Service:
    """只替换会走网络的两个接口，链接拼接和 115 判断用真实实现。"""

    build_full_url = staticmethod(real_service.build_full_url)
    is_115_url = staticmethod(real_service.is_115_url)

    def __init__(self, url: str) -> None:
        self.url = url
        self.unlock_calls = 0
        self.get_url_calls = 0
        self.unlock_gate: threading.Event | None = None
        self.fail_next_unlock = False
        self.uncertain_next_unlock: BaseException | None = None

    def unlock_resource(self, _slug: str, _pan_type: str) -> dict:
        self.unlock_calls += 1
        if self.unlock_gate is not None:
            assert self.unlock_gate.wait(5), "测试没有放行解锁"
        if self.fail_next_unlock:
            self.fail_next_unlock = False
            raise RuntimeError("HDHive 暂时不可用")
        if self.uncertain_next_unlock is not None:
            exc, self.uncertain_next_unlock = self.uncertain_next_unlock, None
            raise exc
        return {"full_url": self.url}

    def get_resource_url(self, _slug: str, _pan_type: str) -> dict:
        self.get_url_calls += 1
        return {"full_url": self.url}


class _Session:
    def __init__(self, pan_type: str, resources: list[dict]) -> None:
        self.items = {"tok-1": self._menu(300, pan_type, resources)}
        self.saved: list[dict] = []

    @staticmethod
    def _menu(message_id: int, pan_type: str, resources: list[dict]) -> SimpleNamespace:
        return SimpleNamespace(
            chat_id=100,
            user_id=200,
            message_id=message_id,
            data={"group_data": {pan_type: resources}, "media_info": {"name": "九门", "year": "2026"}},
        )

    def add_menu(self, token: str, message_id: int, pan_type: str, resources: list[dict]) -> None:
        """同一个链接又发了一次：同一个聊天里多一份菜单（新 token、新消息）。"""
        self.items[token] = self._menu(message_id, pan_type, resources)

    def get_item(self, _scope: str, token: str, touch: bool = True):  # noqa: ARG002
        return self.items.get(token)

    def set_data(self, _scope: str, token: str, data: dict) -> bool:
        item = self.items.get(token)
        if item is None:
            return False
        self.saved.append(data)
        item.data = data
        return True


@dataclass
class _Env:
    service: _Service
    session: _Session
    edits: list[tuple[str, str, Any]] = field(default_factory=list)
    answers: list[tuple[str, str]] = field(default_factory=list)
    tasks: list[asyncio.Task] = field(default_factory=list)


def _install(monkeypatch: pytest.MonkeyPatch, fake: _Service, *, pan_type: str, resources: list[dict]) -> _Env:
    env = _Env(service=fake, session=_Session(pan_type, resources))

    async def answer(cbid: str, text: str, *_args: Any) -> None:
        env.answers.append((cbid, text))

    async def edit_kb(_chat_id: int, _message_id: int, text: str, *, reply_markup: Any = None) -> bool:
        env.edits.append(("kb", text, reply_markup))
        return True

    async def edit_clear(_chat_id: int, _message_id: int, text: str) -> bool:
        env.edits.append(("clear", text, None))
        return True

    async def unexpected_send(*_args: Any, **_kwargs: Any) -> int:
        raise AssertionError("编辑都成功了，不应改发")

    async def spawn(coro: Any, **_kwargs: Any) -> None:
        env.tasks.append(asyncio.create_task(coro))

    monkeypatch.setattr(callbacks, "SESSION_MANAGER", env.session)
    monkeypatch.setattr(callbacks, "tg_answer_callback", answer)
    monkeypatch.setattr(callbacks, "tg_edit_message_kb", edit_kb)
    monkeypatch.setattr(callbacks, "spawn_bg_task", spawn)
    monkeypatch.setattr(callbacks, "_service_module", lambda: fake)
    monkeypatch.setattr(callbacks, "_INFLIGHT_JOBS", {}, raising=False)
    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_kb", edit_kb)
    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", edit_clear)
    monkeypatch.setattr("tg_bot.common.progress.tg_send_message_ret", unexpected_send)
    return env


def _cb(data: str, cbid: str, *, message_id: int = 300) -> dict:
    return {"data": f"hdhive:{data}", "id": cbid, "message": {"chat": {"id": 100}, "message_id": message_id}, "from": {"id": 200}}


async def _wait_until(predicate: Callable[[], bool]) -> None:
    for _ in range(500):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("等待超时")


async def _drain(env: _Env) -> None:
    await asyncio.gather(*env.tasks)
    env.tasks.clear()


def _paid(slug: str = "s1") -> dict:
    return {"slug": slug, "unlock_points": 5, "is_unlocked": False, "share_size": "12 GB"}


async def test_unlock_result_keeps_link_and_back_button(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _install(monkeypatch, _Service(QUARK_URL), pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    kind, text, markup = env.edits[-1]
    assert kind == "kb"
    assert text.startswith("✅ 获取成功")
    assert f"🔗 链接:\n{QUARK_URL}" in text
    assert markup["inline_keyboard"][0][0]["text"] == "⬅️ 返回资源列表"
    assert markup["inline_keyboard"][0][0]["callback_data"] == "hdhive:pan:tok-1:quark"


async def test_unlocked_link_is_written_back_to_session(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _install(monkeypatch, _Service(QUARK_URL), pan_type="quark", resources=[_paid("s0"), _paid("s1")])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    resources = env.session.saved[-1]["group_data"]["quark"]
    assert resources[1]["full_url"] == QUARK_URL
    assert resources[1]["is_unlocked"] is True
    assert "full_url" not in resources[0]
    assert env.session.saved[-1]["media_info"] == {"name": "九门", "year": "2026"}


async def test_tapping_resource_again_after_unlock_reuses_link(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _install(monkeypatch, _Service(QUARK_URL), pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)
    # 返回资源列表后再点同一个资源：直接用写回的链接，不再出「确认解锁」页
    await callbacks.process_hdhive_callback(_cb("res:tok-1:quark:0", "cb-2"))
    await _drain(env)

    assert env.service.unlock_calls == 1
    assert env.service.get_url_calls == 0
    kind, text, _markup = env.edits[-1]
    assert kind == "kb"
    assert QUARK_URL in text


async def test_second_unlock_tap_while_unlocking_does_not_unlock_again(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Service(QUARK_URL)
    fake.unlock_gate = threading.Event()
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    try:
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
        await _wait_until(lambda: fake.unlock_calls == 1)
        # 网络慢：第一次的解锁还没回来，用户又点了一次「确认解锁」
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-2"))
    finally:
        fake.unlock_gate.set()
    tasks = list(env.tasks)
    await _drain(env)

    assert fake.unlock_calls == 1
    assert len(tasks) == 1
    # Telegram 只认每个回调的第一次 answer：「正在处理中」必须是 cb-2 收到的唯一一条，前面不能先回「已收到」。
    assert [text for cbid, text in env.answers if cbid == "cb-2"] == ["正在处理中，请勿重复点击"]


async def test_tapping_paid_resource_while_unlocking_keeps_progress_message(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Service(QUARK_URL)
    fake.unlock_gate = threading.Event()
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    try:
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
        await _wait_until(lambda: fake.unlock_calls == 1)
        edits_before = len(env.edits)
        # 进度消息没改成功时，旧消息上的资源按钮还在：再点一次不能把进度消息改回「确认解锁」页
        await callbacks.process_hdhive_callback(_cb("res:tok-1:quark:0", "cb-2"))
        edits_during = env.edits[edits_before:]
    finally:
        fake.unlock_gate.set()
    await _drain(env)

    assert edits_during == []
    assert [text for cbid, text in env.answers if cbid == "cb-2"] == ["正在处理中，请勿重复点击"]
    assert fake.unlock_calls == 1


async def test_unlock_can_be_retried_after_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Service(QUARK_URL)
    fake.fail_next_unlock = True
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    # 跑完的 Task 还拿着它的协程（任务登记表、日志里的异常都可能留着引用）：判断空闲不能只看协程还在不在。
    finished = list(env.tasks)
    await _drain(env)
    assert "处理失败" in env.edits[-1][1]

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-2"))
    await _drain(env)

    assert all(task.done() for task in finished)
    assert fake.unlock_calls == 2
    assert QUARK_URL in env.edits[-1][1]


async def test_115_link_handoff_is_shown_before_share_recognition(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _install(monkeypatch, _Service(URL_115), pan_type="115", resources=[{"slug": "s1", "unlock_points": 0, "is_unlocked": False}])
    handoffs: list[tuple[str, Any, list[tuple[str, str, Any]], bool]] = []
    heartbeat_stops: list[asyncio.Event] = []
    real_start_heartbeat = callbacks.TgProgressMessage.start_heartbeat

    def recording_start_heartbeat(self: Any, **kwargs: Any) -> tuple[asyncio.Task, asyncio.Event]:
        task, stop = real_start_heartbeat(self, **kwargs)
        heartbeat_stops.append(stop)
        return task, stop

    async def fake_share(_chat_id: int, _user_id: int, url: str, **kwargs: Any) -> None:
        handoffs.append((url, kwargs.get("edit_message_id"), list(env.edits), all(stop.is_set() for stop in heartbeat_stops)))

    monkeypatch.setattr(callbacks.TgProgressMessage, "start_heartbeat", recording_start_heartbeat)
    monkeypatch.setattr("tg_bot.features.share.resolve_no_tmdb.handle_share_without_tmdb", fake_share)

    await callbacks.process_hdhive_callback(_cb("res:tok-1:115:0", "cb-1"))
    await _drain(env)

    assert len(handoffs) == 1
    url, edit_message_id, edits_then, heartbeat_stopped = handoffs[0]
    assert url == URL_115
    assert edit_message_id == 300
    # 交接前那次编辑不能被进度节流吞掉：用户要先看到链接和「已进入分享识别流程」
    assert "已进入分享识别流程" in edits_then[-1][1]
    assert URL_115 in edits_then[-1][1]
    # 分享识别接管这条消息时心跳已经停了：不会再把识别进度改回「仍在处理中」
    assert len(heartbeat_stops) == 1
    assert heartbeat_stopped is True


async def test_two_unlock_taps_arriving_together_unlock_once(monkeypatch: pytest.MonkeyPatch) -> None:
    # 两次点击几乎同时到达：都在登记之前过了入口检查，调度时还要再查一次。
    fake = _Service(QUARK_URL)
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    async def yielding_answer(cbid: str, text: str, *_args: Any) -> None:
        env.answers.append((cbid, text))
        await asyncio.sleep(0)

    monkeypatch.setattr(callbacks, "tg_answer_callback", yielding_answer)

    await asyncio.gather(
        callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1")),
        callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-2")),
    )
    tasks = list(env.tasks)
    await _drain(env)

    assert len(tasks) == 1
    assert fake.unlock_calls == 1
    assert ("cb-2", "正在处理中，请勿重复点击") in env.answers


async def test_resource_tap_while_progress_message_is_being_created_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    # 进度消息还在建（任务还没创建）这段时间，同一个资源也算在处理中。
    fake = _Service(QUARK_URL)
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    entered = asyncio.Event()
    release = asyncio.Event()

    async def slow_clear(_chat_id: int, _message_id: int, text: str) -> bool:
        entered.set()
        await release.wait()
        env.edits.append(("clear", text, None))
        return True

    monkeypatch.setattr("tg_bot.common.progress.tg_edit_message_clear_kb", slow_clear)

    first = asyncio.create_task(callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1")))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        edits_before = len(env.edits)
        await callbacks.process_hdhive_callback(_cb("res:tok-1:quark:0", "cb-2"))
        edits_during = env.edits[edits_before:]
    finally:
        release.set()
        await first
    await _drain(env)

    assert edits_during == []
    assert [text for cbid, text in env.answers if cbid == "cb-2"] == ["正在处理中，请勿重复点击"]
    assert fake.unlock_calls == 1


async def test_failed_scheduling_does_not_leave_resource_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _Service(QUARK_URL)
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    real_ensure = callbacks.TgProgressMessage.ensure
    calls = {"n": 0}

    async def flaky_ensure(**kwargs: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("事件循环正在关闭")
        return await real_ensure(**kwargs)

    monkeypatch.setattr(callbacks.TgProgressMessage, "ensure", staticmethod(flaky_ensure))

    with pytest.raises(RuntimeError):
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-2"))
    await _drain(env)

    assert fake.unlock_calls == 1
    assert QUARK_URL in env.edits[-1][1]


async def test_stale_claim_expires_and_is_swept(monkeypatch: pytest.MonkeyPatch) -> None:
    # 卡死的任务不能永远占着资源：超过 TTL 的登记作废，下次登记时顺手清掉。
    fake = _Service(QUARK_URL)
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    stale_at = time.monotonic() - callbacks._INFLIGHT_TTL_SEC - 1
    stuck_key = ("quark", "s1")
    other_key = ("quark", "s9")
    callbacks._INFLIGHT_JOBS[stuck_key] = (stale_at, None)
    callbacks._INFLIGHT_JOBS[other_key] = (stale_at, None)

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    assert fake.unlock_calls == 1
    assert QUARK_URL in env.edits[-1][1]
    assert other_key not in callbacks._INFLIGHT_JOBS


async def test_empty_link_is_not_written_back(monkeypatch: pytest.MonkeyPatch) -> None:
    # 没拿到链接时不能把资源记成「已解锁」：否则再点会直接显示空链接，不再出「确认解锁」页。
    fake = _Service("")
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    assert env.session.saved == []
    assert "未获取到链接" in env.edits[-1][1]


async def test_empty_link_page_does_not_say_success(monkeypatch: pytest.MonkeyPatch) -> None:
    # 以前空链接页顶上是「✅ 获取成功」、底下是「⚠️ 未获取到链接」，自相矛盾。
    env = _install(monkeypatch, _Service(""), pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    kind, text, markup = env.edits[-1]
    assert kind == "kb"
    assert text.startswith("⚠️ 未获取到链接")
    assert "✅" not in text and text.count("未获取到链接") == 1
    assert markup["inline_keyboard"][0][0]["callback_data"] == "hdhive:pan:tok-1:quark"


async def test_failure_receipt_keeps_back_to_list_button(monkeypatch: pytest.MonkeyPatch) -> None:
    # 以前失败回执清掉键盘，想重试只能重发链接；现在留着「⬅️ 返回资源列表」，返回再点同一个资源就能重试。
    fake = _Service(QUARK_URL)
    fake.fail_next_unlock = True
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    kind, text, markup = env.edits[-1]
    assert kind == "kb"
    assert text.startswith("❌ 处理失败：HDHive 暂时不可用")
    assert markup == {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:tok-1:quark"}]]}


@pytest.mark.parametrize(
    ("retry_checks_first", "hint"),
    [(True, "已经解锁的直接给链接，不会再扣分"), (False, "先到 HDHive 网页上看看这个资源是不是已经解锁")],
    ids=["能先查", "查不了"],
)
async def test_uncertain_unlock_receipt_explains_and_allows_retry(monkeypatch: pytest.MonkeyPatch, retry_checks_first: bool, hint: str) -> None:
    # 解锁请求可能已经到了 HDHive：回执说清楚可能扣了分、没有自动重试，留着「返回资源列表」好重试
    fake = _Service(QUARK_URL)
    fake.uncertain_next_unlock = HDHiveUnlockUncertain(retry_checks_first=retry_checks_first)
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    kind, text, markup = env.edits[-1]
    assert kind == "kb"
    assert text.startswith("⚠️ 解锁结果不确定")
    assert "可能已经扣了积分" in text and hint in text
    assert "处理失败" not in text
    assert markup == {"inline_keyboard": [[{"text": "⬅️ 返回资源列表", "callback_data": "hdhive:pan:tok-1:quark"}]]}
    # 回调层不再自己补查或重发：service 已经用不扣分的接口查过
    assert fake.get_url_calls == 0
    assert env.session.saved == []

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-2"))
    await _drain(env)

    assert fake.unlock_calls == 2
    assert QUARK_URL in env.edits[-1][1]


async def test_same_resource_unlocking_in_another_chat_is_not_unlocked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # 机器人只用一个 HDHive 账号：另一个聊天（别人私聊、群里）同一个资源正在解锁时再点，也只回「正在处理中」，不再扣一次积分。
    fake = _Service(QUARK_URL)
    fake.unlock_gate = threading.Event()
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    other = env.session._menu(301, "quark", [_paid()])
    other.chat_id, other.user_id = 101, 201
    env.session.items["tok-2"] = other
    other_tap = {"data": "hdhive:unlock:tok-2:quark:s1", "id": "cb-2", "message": {"chat": {"id": 101}, "message_id": 301}, "from": {"id": 201}}

    try:
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
        await _wait_until(lambda: fake.unlock_calls == 1)
        await callbacks.process_hdhive_callback(other_tap)
    finally:
        fake.unlock_gate.set()
    tasks = list(env.tasks)
    await _drain(env)

    assert fake.unlock_calls == 1
    assert len(tasks) == 1
    assert [text for cbid, text in env.answers if cbid == "cb-2"] == ["正在处理中，请勿重复点击"]


async def test_second_tap_on_free_resource_while_fetching_does_not_start_another_job(monkeypatch: pytest.MonkeyPatch) -> None:
    # 0 积分资源点进来就会请求解锁：拉取期间再点一次，不能再起一个任务（两个任务会抢着写同一条消息的最终回执）。
    fake = _Service(QUARK_URL)
    fake.unlock_gate = threading.Event()
    env = _install(monkeypatch, fake, pan_type="quark", resources=[{"slug": "s1", "unlock_points": 0, "is_unlocked": False}])

    try:
        await callbacks.process_hdhive_callback(_cb("res:tok-1:quark:0", "cb-1"))
        await _wait_until(lambda: fake.unlock_calls == 1)
        await callbacks.process_hdhive_callback(_cb("res:tok-1:quark:0", "cb-2"))
    finally:
        fake.unlock_gate.set()
    tasks = list(env.tasks)
    await _drain(env)

    assert len(tasks) == 1
    assert fake.unlock_calls == 1
    assert [text for cbid, text in env.answers if cbid == "cb-2"] == ["正在处理中，请勿重复点击"]


class _RecordingBiz:
    """记录 warn_once，其它日志方法照常交给真实 logger。"""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.warn_once_calls: list[tuple[str, dict[str, Any]]] = []

    def warn_once(self, msg: str, *_args: Any, **kwargs: Any) -> None:
        self.warn_once_calls.append((msg, kwargs))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


@pytest.mark.parametrize("failure", ["raises", "returns_false"])
async def test_link_write_back_failure_still_shows_link_and_warns(monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    # 写回会话只是为了下次少请求一次：写不进去也不能把已经拿到（可能已经扣过积分）的链接变成「处理失败」。
    fake = _Service(QUARK_URL)
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    boom = RuntimeError("会话库只读")
    recorder = _RecordingBiz(callbacks.biz)

    def broken_set_data(_scope: str, _token: str, _data: dict) -> bool:
        if failure == "raises":
            raise boom
        return False

    monkeypatch.setattr(env.session, "set_data", broken_set_data)
    monkeypatch.setattr(callbacks, "biz", recorder)

    await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
    await _drain(env)

    kind, text, _markup = env.edits[-1]
    assert kind == "kb"
    assert text.startswith("✅ 获取成功")
    assert QUARK_URL in text
    remember = [kwargs for _msg, kwargs in recorder.warn_once_calls if kwargs.get("key") == "hdhive:remember_url:tok-1:s1"]
    assert len(remember) == 1
    assert remember[0].get("exc_info") is (boom if failure == "raises" else None)


async def test_unlock_from_second_menu_of_same_link_while_unlocking_does_not_unlock_again(monkeypatch: pytest.MonkeyPatch) -> None:
    # 网络慢，用户把同一个 HDHive 链接又发了一次：聊天里有两份菜单（两个 token），两边都点「确认解锁」，只能解锁一次。
    fake = _Service(QUARK_URL)
    fake.unlock_gate = threading.Event()
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    env.session.add_menu("tok-2", 301, "quark", [_paid()])

    try:
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
        await _wait_until(lambda: fake.unlock_calls == 1)
        await callbacks.process_hdhive_callback(_cb("unlock:tok-2:quark:s1", "cb-2", message_id=301))
    finally:
        fake.unlock_gate.set()
    tasks = list(env.tasks)
    await _drain(env)

    assert fake.unlock_calls == 1
    assert len(tasks) == 1
    assert [text for cbid, text in env.answers if cbid == "cb-2"] == ["正在处理中，请勿重复点击"]


async def test_resource_whose_link_is_already_in_session_is_not_rewritten(monkeypatch: pytest.MonkeyPatch) -> None:
    unlocked = {**_paid(), "full_url": QUARK_URL, "is_unlocked": True}
    env = _install(monkeypatch, _Service(QUARK_URL), pan_type="quark", resources=[unlocked])

    await callbacks.process_hdhive_callback(_cb("res:tok-1:quark:0", "cb-1"))
    await _drain(env)

    assert env.session.saved == []
    assert env.service.unlock_calls == 0
    assert env.service.get_url_calls == 0
    assert QUARK_URL in env.edits[-1][1]


async def test_cancelled_job_stops_its_heartbeat(monkeypatch: pytest.MonkeyPatch) -> None:
    # 服务停止时后台任务被取消：取消不走 except Exception，心跳只能靠 finally 停下，否则会一直把消息改回「仍在处理中」。
    fake = _Service(QUARK_URL)
    fake.unlock_gate = threading.Event()
    env = _install(monkeypatch, fake, pan_type="quark", resources=[_paid()])
    heartbeats: list[tuple[asyncio.Task, asyncio.Event]] = []
    real_start_heartbeat = callbacks.TgProgressMessage.start_heartbeat

    def recording_start_heartbeat(self: Any, **kwargs: Any) -> tuple[asyncio.Task, asyncio.Event]:
        task, stop = real_start_heartbeat(self, **kwargs)
        heartbeats.append((task, stop))
        return task, stop

    monkeypatch.setattr(callbacks.TgProgressMessage, "start_heartbeat", recording_start_heartbeat)

    try:
        await callbacks.process_hdhive_callback(_cb("unlock:tok-1:quark:s1", "cb-1"))
        await _wait_until(lambda: fake.unlock_calls == 1)
        assert len(env.tasks) == 1
        env.tasks[0].cancel()
        await asyncio.gather(*env.tasks, return_exceptions=True)
        env.tasks.clear()
    finally:
        fake.unlock_gate.set()

    assert len(heartbeats) == 1
    heartbeat_task, heartbeat_stop = heartbeats[0]
    assert heartbeat_stop.is_set()
    done, _pending = await asyncio.wait({heartbeat_task}, timeout=1.0)
    assert heartbeat_task in done
