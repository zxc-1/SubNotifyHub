import pytest
from telethon import types

from integrations.media_workflows.telegram_adapter import TelegramFailure, TelethonUser
from tests.unit.media_workflows.test_telegram_bot_search import Fixture


def test_command_notification_contains_reply_and_failure_reason():
    from domain.media_workflows.delivery import DeliveryEvent
    from services.media_workflows.delivery_format import format_media_delivery

    event = DeliveryEvent(
        "event",
        1,
        "notify",
        "library:default",
        "job",
        None,
        {"kind": "media.telegram_command.finished", "title": "Daily fixture", "state": "succeeded", "response_received": "Fixture reply"},
    )
    content = format_media_delivery(event)
    assert "TG 指令" in content.title and "Daily fixture" in content.title
    assert "Fixture reply" in content.text


@pytest.mark.asyncio
async def test_command_records_dispatch_before_sending_and_reads_the_bot_reply():
    assert hasattr(TelethonUser, "execute_bot_command"), "missing Telegram command execution"
    state = Fixture()
    bot_peer = types.PeerUser(22)
    state.replies.extend(
        [
            types.Message(101, bot_peer, message="not the requested command", reply_to=types.MessageReplyHeader(reply_to_msg_id=88)),
            types.Message(102, types.PeerUser(77), message="other peer"),
            types.Message(103, bot_peer, out=True, message="outgoing"),
            types.Message(104, bot_peer, message="completed"),
        ]
    )
    dispatched = []

    async def record_dispatch():
        assert not state.sent
        dispatched.append(True)

    async with state.connect() as user:
        response = await user.execute_bot_command("@public_search_bot", "/checkin", 10, record_dispatch)
    assert dispatched == [True]
    assert state.sent == [("/checkin", {"parse_mode": None, "link_preview": False})]
    assert response == {"outcome": "success", "sent_message_id": 100, "response_received": "completed"}


@pytest.mark.asyncio
async def test_command_does_not_dispatch_to_a_non_bot():
    assert hasattr(TelethonUser, "execute_bot_command"), "missing Telegram command execution"
    state = Fixture()
    state.resolved.users[0].bot = False

    async def unexpected_dispatch():
        pytest.fail("invalid peer must be rejected before dispatch")

    async with state.connect() as user:
        with pytest.raises(TelegramFailure):
            await user.execute_bot_command("@public_search_bot", "/checkin", 10, unexpected_dispatch)
    assert not state.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("restriction", ["blocked", "contact_require_premium", "send_paid_messages_stars"])
async def test_command_checks_known_contact_restrictions_before_dispatch(restriction):
    state = Fixture()
    setattr(state.menu.full_user, restriction, 5 if restriction == "send_paid_messages_stars" else True)
    state.replies.append(types.Message(101, types.PeerUser(22), message="reply"))
    dispatched = []

    async def before_send():
        dispatched.append(True)

    async with state.connect() as user:
        with pytest.raises(TelegramFailure):
            await user.execute_bot_command("public_search_bot", "/checkin", 10, before_send)
    assert not dispatched and not state.sent
