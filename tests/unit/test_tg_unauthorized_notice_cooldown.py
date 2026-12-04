"""未授权私聊提示限频：同一个 user_id 一小时内只回一次，最多记 1024 个用户。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import tg_bot.app.dispatch_message as message_module
from tg_bot.app import unauthorized_notice

_SETTINGS = SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77")


class _Clock:
    def __init__(self) -> None:
        self.now = 5000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> _Clock:
    fake = _Clock()
    unauthorized_notice.reset_unauthorized_notice(clock=fake)
    return fake


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str]]:
    replies: list[tuple[int, str]] = []

    async def _fake_send_message(chat_id: int, text: str) -> None:
        replies.append((chat_id, text))

    monkeypatch.setattr(message_module, "tg_send_message", _fake_send_message)
    return replies


async def _authorize(user_id: int, *, chat_id: int = 10) -> bool:
    return await message_module.authorize_message_user(chat_id=chat_id, user_id=user_id, chat_type="private", settings=_SETTINGS)


@pytest.mark.asyncio
async def test_same_user_is_told_once_per_hour(clock: _Clock, sent: list[tuple[int, str]]) -> None:
    assert await _authorize(88) is False
    clock.now += 3599
    assert await _authorize(88) is False
    assert len(sent) == 1

    clock.now += 1
    assert await _authorize(88) is False
    assert len(sent) == 2


@pytest.mark.asyncio
async def test_each_user_gets_their_own_notice(clock: _Clock, sent: list[tuple[int, str]]) -> None:
    for user_id in (88, 89, 90):
        assert await _authorize(user_id, chat_id=user_id) is False

    assert [chat_id for chat_id, _ in sent] == [88, 89, 90]


@pytest.mark.asyncio
async def test_tracking_is_capped_and_drops_the_oldest_first(monkeypatch: pytest.MonkeyPatch, clock: _Clock, sent: list[tuple[int, str]]) -> None:
    monkeypatch.setattr(unauthorized_notice, "MAX_TRACKED_USERS", 2)
    for user_id in (1, 2, 3):
        await _authorize(user_id)
        clock.now += 1

    await _authorize(1)
    await _authorize(3)

    assert [text.split("user_id：")[1].split("\n")[0] for _, text in sent] == ["1", "2", "3", "1"]


@pytest.mark.asyncio
async def test_allowed_user_is_never_throttled(clock: _Clock, sent: list[tuple[int, str]]) -> None:
    assert await _authorize(88) is False
    allowed = SimpleNamespace(TG_BOT_INBOUND_ENABLED=True, TG_BOT_ALLOWED_USER_IDS="77,88")

    for _ in range(3):
        assert await message_module.authorize_message_user(chat_id=10, user_id=88, chat_type="private", settings=allowed) is True
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_notice_says_repeats_will_not_be_answered(clock: _Clock, sent: list[tuple[int, str]]) -> None:
    await _authorize(88)

    assert "1 小时内不再重复提示" in sent[0][1]
