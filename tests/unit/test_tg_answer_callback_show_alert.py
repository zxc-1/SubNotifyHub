"""回调应答（answerCallbackQuery）的第三个参数 show_alert 一路传到 Telegram。

SESSION_MANAGER.require_callback 应答「无效 / 已过期 / 无权限」时按 (qid, text, show_alert) 三个位置参数调用 answer_cb，
所有调用方传的都是 ports.tg_bot_api.tg_answer_callback；HDHive 的无权限提示也传了第三个参数。
以前端口函数只收两个参数，每次都抛 TypeError、被吞成一条 detail 日志，用户点了按钮只看到转圈、没有任何提示。
这里用真实的端口函数，只把端口背后的实现换成记录调用的替身，免得替身收 *args 把参数不匹配藏起来。
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest

import ports.tg_bot_api as port
from tg_bot.common.session_manager import SessionManager
from tg_bot.features.hdhive import callbacks as hdhive_callbacks
from tg_bot.infra import telegram_send_ops
from tg_bot.infra.telegram_api_adapter import TelegramBotApiAdapter

CHAT, USER, MID = 100, 200, 300


class _Api:
    """TgBotApiPort 替身：只实现回调应答和清键盘，签名和真实实现一致。"""

    def __init__(self) -> None:
        self.answers: list[tuple[str, str, bool]] = []
        self.cleared: list[tuple[int, int]] = []

    async def answer_callback(self, callback_query_id: str, text: Any, show_alert: bool = False) -> None:
        self.answers.append((callback_query_id, str(text), show_alert))

    async def clear_keyboard(self, chat_id: int, message_id: int) -> None:
        self.cleared.append((chat_id, message_id))


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> _Api:
    fake = _Api()
    monkeypatch.setattr(port, "_API", fake)
    return fake


def _manager(monkeypatch: pytest.MonkeyPatch) -> tuple[SessionManager, str]:
    sm = SessionManager()
    monkeypatch.setattr(sm, "_use_sqlite", lambda: False)
    token = sm.create("demo", chat_id=CHAT, user_id=USER, message_id=MID, data={"k": 1})
    return sm, token


async def _require(sm: SessionManager, token: str, *, user_id: int = USER, **kwargs: Any) -> Any:
    return await sm.require_callback(
        "demo",
        token,
        chat_id=CHAT,
        user_id=user_id,
        message_id=MID,
        qid="q",
        answer_cb=port.tg_answer_callback,
        clear_keyboard=port.tg_clear_keyboard,
        **kwargs,
    )


@pytest.mark.parametrize(
    ("token_kind", "user_id", "kwargs", "answer", "cleared"),
    [
        ("missing", USER, {}, ("q", "无效", False), []),
        ("unknown", USER, {"expire_text": "目录会话已过期，请重新打开"}, ("q", "目录会话已过期，请重新打开", False), [(CHAT, MID)]),
        ("unknown", USER, {"expire_text": "已过期", "show_alert": True}, ("q", "已过期", True), [(CHAT, MID)]),
        ("valid", 999, {"forbid_text": "无权限：只允许原发送者操作"}, ("q", "无权限：只允许原发送者操作", True), []),
    ],
    ids=["no-token", "expired", "expired-alert", "forbidden"],
)
@pytest.mark.asyncio
async def test_require_callback_answers_through_the_real_port(
    monkeypatch: pytest.MonkeyPatch, api: _Api, token_kind: str, user_id: int, kwargs: dict[str, Any], answer: tuple[str, str, bool], cleared: list
) -> None:
    sm, token = _manager(monkeypatch)
    token = {"missing": "", "unknown": "never-issued", "valid": token}[token_kind]

    result = await _require(sm, token, user_id=user_id, **kwargs)

    assert result is None
    assert api.answers == [answer]
    assert api.cleared == cleared


@pytest.mark.asyncio
async def test_require_callback_owner_gets_session_without_answer(monkeypatch: pytest.MonkeyPatch, api: _Api) -> None:
    sm, token = _manager(monkeypatch)

    result = await _require(sm, token)

    assert result is not None and result.get("k") == 1
    assert api.answers == []


@pytest.mark.asyncio
async def test_port_keeps_two_argument_call_when_no_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    """不弹窗时仍按原来的两个参数调用端口实现：只实现了两个参数的旧实现不受影响。"""
    seen: list[tuple[Any, ...]] = []

    class _OldApi:
        async def answer_callback(self, callback_query_id: str, text: Any) -> None:
            seen.append((callback_query_id, text))

    monkeypatch.setattr(port, "_API", _OldApi())

    await port.tg_answer_callback("q", "已收到")

    assert seen == [("q", "已收到")]


@pytest.mark.asyncio
async def test_hdhive_forbidden_tap_alerts_through_the_real_port(monkeypatch: pytest.MonkeyPatch, api: _Api) -> None:
    edits: list[Any] = []

    class _Sessions:
        def get_item(self, scope: str, token: str, *, touch: bool = True) -> Any:
            return type("Item", (), {"chat_id": CHAT, "user_id": USER, "data": {}, "message_id": MID})()

    async def _edit(*args: Any, **kwargs: Any) -> bool:
        edits.append(args)
        return True

    monkeypatch.setattr(hdhive_callbacks, "SESSION_MANAGER", _Sessions())
    monkeypatch.setattr(hdhive_callbacks, "tg_edit_message_kb", _edit)
    prefix = hdhive_callbacks._hdhive_cb_prefix()

    await hdhive_callbacks.process_hdhive_callback(
        {"data": f"{prefix}back:tok-1", "id": "cb-1", "message": {"chat": {"id": CHAT}, "message_id": MID}, "from": {"id": 999}}
    )

    assert api.answers == [("cb-1", "无权限：该按钮只允许原发送者操作", True)]
    assert edits == []


@pytest.mark.parametrize(("kwargs", "expected"), [({}, False), ({"show_alert": True}, True)], ids=["toast", "alert"])
@pytest.mark.asyncio
async def test_send_ops_puts_show_alert_into_the_request(monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any], expected: bool) -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    async def _call(method: str, payload: dict[str, Any]) -> None:
        calls.append((method, payload))

    monkeypatch.setattr(telegram_send_ops.core_api, "_tg_call", _call)

    await telegram_send_ops.tg_answer_callback("cb-1", "提示", **kwargs)

    assert calls == [("answerCallbackQuery", {"callback_query_id": "cb-1", "text": "提示", "show_alert": expected})]


@pytest.mark.parametrize(("kwargs", "forwarded"), [({}, {}), ({"show_alert": True}, {"show_alert": True})], ids=["toast", "alert"])
@pytest.mark.asyncio
async def test_adapter_forwards_show_alert(monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any], forwarded: dict[str, Any]) -> None:
    seen: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def _answer(*args: Any, **kw: Any) -> None:
        seen.append((args, kw))

    monkeypatch.setattr("tg_bot.infra.telegram_api_adapter.tg_answer_callback", _answer)

    await TelegramBotApiAdapter().answer_callback("cb-1", "提示", **kwargs)

    assert seen == [(("cb-1", "提示"), forwarded)]


def test_port_signature_accepts_what_require_callback_passes() -> None:
    """require_callback 按三个位置参数调用 answer_cb；端口函数必须收得下，否则每次都抛 TypeError 被吞掉。"""
    inspect.signature(port.tg_answer_callback).bind("q", "已过期", True)


@pytest.mark.asyncio
@pytest.mark.parametrize(("kwargs", "forwarded"), [({}, {}), ({"show_alert": True}, {"show_alert": True})], ids=["toast", "alert"])
async def test_infra_wrapper_forwards_show_alert(monkeypatch: pytest.MonkeyPatch, kwargs: dict[str, Any], forwarded: dict[str, Any]) -> None:
    """适配器经 tg_bot.infra.telegram_api 的包装层转到 telegram_send_ops，包装层也要把弹窗标记带下去。"""
    from tg_bot.infra import telegram_api

    seen: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    async def _answer(*args: Any, **kw: Any) -> None:
        seen.append((args, kw))

    monkeypatch.setattr(telegram_send_ops, "tg_answer_callback", _answer)

    await telegram_api.tg_answer_callback("cb-1", "提示", **kwargs)

    assert seen == [(("cb-1", "提示"), forwarded)]
