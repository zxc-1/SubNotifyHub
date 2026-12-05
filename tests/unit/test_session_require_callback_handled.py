"""SESSION_MANAGER.require_callback 分清三种「拿不到会话」：已处理、已过期、别人点的。

- 已处理（会话被 pop 删掉，30 分钟内）：只回「已处理过，无需再点」，不清键盘、不改消息。
  以前按过期处理：清掉回执上新换的按钮（比如「复制链接」），调用方再把回执改成「已过期」；
  原消息已删时改消息会改发一条新的「会话已过期」。
- 已过期 / 从没建过：回过期提示、清键盘，调用方传进来的 on_expired 只在这时执行。
- 别人点的：只弹「无权限」。以前调用方把它当过期，把发起人的消息改成「已过期」。

会话管理器用真实实现（不落 SQLite），只替换 Telegram 接口和时钟。
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from tg_bot.common.session_manager import SessionManager
from tg_bot.features.cloud115 import dir_browser, qr_login

pytestmark = pytest.mark.asyncio

CHAT, USER, MID = 100, 200, 300
HANDLED = "已处理过，无需再点"


class _Tg:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    async def answer(self, qid: str, text: Any, show_alert: bool = False) -> None:
        self.calls.append(("answer", qid, str(text), show_alert))

    async def clear(self, chat_id: int, message_id: int) -> None:
        self.calls.append(("clear", chat_id, message_id))

    async def edit_clear(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        self.calls.append(("edit_clear", chat_id, message_id, str(text)))
        return True

    async def edit(self, chat_id: int, message_id: int, text: Any, reply_markup: Any = None) -> Optional[bool]:
        self.calls.append(("edit", chat_id, message_id, str(text)))
        return True

    async def send(self, chat_id: int, text: Any, reply_markup: Any = None) -> None:
        self.calls.append(("send", chat_id, str(text)))

    def kinds(self) -> list[str]:
        return [c[0] for c in self.calls]


class _Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


def _manager(monkeypatch: pytest.MonkeyPatch) -> tuple[SessionManager, _Clock]:
    sm = SessionManager()
    clock = _Clock()
    monkeypatch.setattr(sm, "_use_sqlite", lambda: False)
    monkeypatch.setattr(sm, "_now", clock)
    return sm, clock


async def _require(sm: SessionManager, tg: _Tg, token: str, *, user_id: int = USER, on_expired: Any = None) -> Any:
    return await sm.require_callback(
        "demo",
        token,
        chat_id=CHAT,
        user_id=user_id,
        message_id=MID,
        qid="q",
        answer_cb=tg.answer,
        clear_keyboard=tg.clear,
        expire_text="已过期",
        forbid_text="无权限",
        clear_on_expire=True,
        touch=True,
        on_expired=on_expired,
    )


def _expired_marker(tg: _Tg) -> Any:
    async def _on_expired() -> None:
        tg.calls.append(("on_expired",))

    return _on_expired


async def test_popped_session_answers_handled_and_leaves_message_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, data={"k": 1})
    assert sm.pop("demo", token) is not None

    result = await _require(sm, tg, token, on_expired=_expired_marker(tg))

    assert result is None
    assert tg.calls == [("answer", "q", HANDLED, False)]


async def test_handled_tap_from_someone_else_also_answers_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID)
    sm.pop("demo", token)

    await _require(sm, tg, token, user_id=999, on_expired=_expired_marker(tg))

    assert tg.calls == [("answer", "q", HANDLED, False)]


async def test_unknown_token_is_expired_and_runs_on_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()

    result = await _require(sm, tg, "never-issued", on_expired=_expired_marker(tg))

    assert result is None
    assert tg.calls == [("answer", "q", "已过期", False), ("clear", CHAT, MID), ("on_expired",)]


async def test_popping_an_unknown_token_does_not_mark_it_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    assert sm.pop("demo", "never-issued") is None

    await _require(sm, tg, "never-issued", on_expired=_expired_marker(tg))

    assert tg.kinds() == ["answer", "clear", "on_expired"]


async def test_ttl_expired_session_is_expired_not_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, clock = _manager(monkeypatch)
    tg = _Tg()
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, ttl_sec=60)
    clock.now += 61

    await _require(sm, tg, token, on_expired=_expired_marker(tg))

    assert tg.calls == [("answer", "q", "已过期", False), ("clear", CHAT, MID), ("on_expired",)]


async def test_someone_elses_tap_only_alerts(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, data={"k": 1})

    result = await _require(sm, tg, token, user_id=999, on_expired=_expired_marker(tg))

    assert result is None
    assert tg.calls == [("answer", "q", "无权限", True)]
    owner = await _require(sm, tg, token, on_expired=_expired_marker(tg))
    assert owner is not None and owner.get("k") == 1


async def test_on_expired_is_optional(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()

    assert await _require(sm, tg, "never-issued") is None
    assert tg.calls == [("answer", "q", "已过期", False), ("clear", CHAT, MID)]


async def test_handled_mark_lasts_thirty_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, clock = _manager(monkeypatch)
    tg = _Tg()
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID)
    sm.pop("demo", token)

    clock.now += 1800
    await _require(sm, tg, token)
    clock.now += 1
    await _require(sm, tg, token)

    assert [c[2] for c in tg.calls if c[0] == "answer"] == [HANDLED, "已过期"]


async def test_recreated_token_is_not_handled_any_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """有的功能按聊天 / 用户生成固定 token：删掉后又用同一个 token 新建，之后过期要按过期提示。"""
    sm, clock = _manager(monkeypatch)
    tg = _Tg()
    sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, token="fixed")
    sm.pop("demo", "fixed")
    sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, token="fixed", ttl_sec=60)
    clock.now += 61

    await _require(sm, tg, "fixed")

    assert [c[2] for c in tg.calls if c[0] == "answer"] == ["已过期"]


async def test_handled_marks_are_pruned(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, clock = _manager(monkeypatch)
    for token in ("a", "b"):
        sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, token=token)
    sm.pop("demo", "a")
    clock.now += 1801
    sm.pop("demo", "b")

    assert sm.was_handled("demo", "b") is True
    assert sm.was_handled("demo", "a") is False
    assert len(sm._handled) == 1


# —— 调用方 ——


def _ports(monkeypatch: pytest.MonkeyPatch, tg: _Tg) -> None:
    monkeypatch.setattr("ports.tg_bot_api.tg_answer_callback", tg.answer)
    monkeypatch.setattr("ports.tg_bot_api.tg_clear_keyboard", tg.clear)
    monkeypatch.setattr("ports.tg_bot_api.tg_edit_message_clear_kb", tg.edit_clear)
    monkeypatch.setattr("ports.tg_bot_api.tg_edit_message_kb", tg.edit)
    monkeypatch.setattr("ports.tg_bot_api.tg_send_message", tg.send)


def _cb(data: str, *, user_id: int = USER) -> dict[str, Any]:
    return {"id": "q", "data": data, "from": {"id": user_id}, "message": {"message_id": MID, "chat": {"id": CHAT}}}


async def test_dir_browser_someone_elses_tap_keeps_owner_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    _ports(monkeypatch, tg)
    monkeypatch.setattr(dir_browser, "SESSION_MANAGER", sm)
    token = sm.create(dir_browser.DIR_SCOPE, chat_id=CHAT, user_id=USER, message_id=MID, data={"stack": [{"cid": 0, "name": "根目录"}]})
    rendered: list[str] = []

    async def _render(chat_id: int, user_id: int, message_id: int, tok: str) -> None:
        rendered.append(tok)

    monkeypatch.setattr(dir_browser, "_render_dir_browser", _render)
    prefix = dir_browser._dir_cb_prefix()

    await dir_browser._process_115dir_callback(_cb(f"{prefix}up:{token}", user_id=999))
    assert tg.calls == [("answer", "q", "无权限", True)]

    await dir_browser._process_115dir_callback(_cb(f"{prefix}up:{token}"))
    assert rendered == [token]


async def test_dir_browser_expired_session_still_says_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    _ports(monkeypatch, tg)
    monkeypatch.setattr(dir_browser, "SESSION_MANAGER", sm)
    prefix = dir_browser._dir_cb_prefix()

    await dir_browser._process_115dir_callback(_cb(f"{prefix}up:gone"))

    assert tg.calls == [
        ("answer", "q", "目录会话已过期，请重新打开", False),
        ("clear", CHAT, MID),
        ("edit_clear", CHAT, MID, "⏱️ 目录会话已过期，请重新打开目录选择"),
    ]


async def test_qr_tap_after_login_finished_does_not_post_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    """登录成功后会话被删、二维码消息被删；排在后面的那下「查询」以前会改发一条「会话已过期，请重新发送 /115login」。"""
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    _ports(monkeypatch, tg)
    monkeypatch.setattr(qr_login, "SESSION_MANAGER", sm)
    sm.create(qr_login.QR_META_SCOPE, chat_id=CHAT, user_id=USER, message_id=MID, token="uid-1")
    sm.pop(qr_login.QR_META_SCOPE, "uid-1")  # 登录成功的收尾
    prefix = qr_login._qr_cb_prefix()

    await qr_login._process_115qr_callback_impl(_cb(f"{prefix}poll:uid-1"))

    assert tg.calls == [("answer", "q", HANDLED, False)]


@pytest.mark.parametrize(("user_id", "expected"), [(999, [("answer", "q", "无权限", True)])], ids=["someone-else"])
async def test_qr_someone_elses_tap_keeps_qr_message(monkeypatch: pytest.MonkeyPatch, user_id: int, expected: list) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    _ports(monkeypatch, tg)
    monkeypatch.setattr(qr_login, "SESSION_MANAGER", sm)
    sm.create(qr_login.QR_META_SCOPE, chat_id=CHAT, user_id=USER, message_id=MID, token="uid-1")
    prefix = qr_login._qr_cb_prefix()

    await qr_login._process_115qr_callback_impl(_cb(f"{prefix}poll:uid-1", user_id=user_id))

    assert tg.calls == expected
    assert sm.get_item(qr_login.QR_META_SCOPE, "uid-1", touch=False) is not None


async def test_qr_expired_session_still_says_expired(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    _ports(monkeypatch, tg)
    monkeypatch.setattr(qr_login, "SESSION_MANAGER", sm)
    prefix = qr_login._qr_cb_prefix()

    await qr_login._process_115qr_callback_impl(_cb(f"{prefix}poll:gone"))

    assert tg.calls == [
        ("answer", "q", "会话已过期", False),
        ("clear", CHAT, MID),
        ("edit_clear", CHAT, MID, "⏱️ 会话已过期，请重新发送 /115login 获取二维码"),
    ]


@pytest.mark.parametrize(
    ("setup", "user_id", "expected"),
    [
        ("picked", USER, [("answer", "q", HANDLED, False)]),
        ("live", 999, [("answer", "q", "无权限", True)]),
        (
            "gone",
            USER,
            [("answer", "q", "会话已过期", False), ("clear", CHAT, MID), ("edit_clear", CHAT, MID, "⏱️ 会话已过期，请重新发送 /115login")],
        ),
    ],
    ids=["after-pick", "someone-else", "expired"],
)
async def test_qrsel_taps(monkeypatch: pytest.MonkeyPatch, setup: str, user_id: int, expected: list) -> None:
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    _ports(monkeypatch, tg)
    monkeypatch.setattr(qr_login, "SESSION_MANAGER", sm)
    if setup != "gone":
        sm.create(qr_login.QRSEL_META_SCOPE, chat_id=CHAT, user_id=USER, message_id=MID, token="sel-1")
    if setup == "picked":
        sm.pop(qr_login.QRSEL_META_SCOPE, "sel-1")  # 选好登录方式后就删
    prefix = qr_login._qrsel_cb_prefix()

    await qr_login._process_115qrsel_callback_impl(_cb(f"{prefix}pick:sel-1:android", user_id=user_id))

    assert tg.calls == expected


async def test_handled_marks_survive_pruning_until_thirty_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    sm, clock = _manager(monkeypatch)
    for token in ("a", "b"):
        sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, token=token)
    sm.pop("demo", "a")
    clock.now += 1800
    sm.pop("demo", "b")

    assert set(sm._handled) == {"demo|a", "demo|b"}


async def test_session_popped_between_checks_answers_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    """第一次取会话（不续期）时还在，续期那次取时已经被删：同样按已处理回复。"""
    sm, _clock = _manager(monkeypatch)
    tg = _Tg()
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID)
    original = sm.get_item

    def _get_item(scope: str, tok: str, touch: bool = True) -> Any:
        if touch:
            sm.pop(scope, tok)
        return original(scope, tok, touch=touch)

    monkeypatch.setattr(sm, "get_item", _get_item)

    assert await _require(sm, tg, token, on_expired=_expired_marker(tg)) is None
    assert tg.calls == [("answer", "q", HANDLED, False)]
