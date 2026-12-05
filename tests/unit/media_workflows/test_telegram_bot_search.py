import asyncio
from contextlib import asynccontextmanager
from dataclasses import astuple

import pytest
from telethon import TelegramClient, errors, functions, types

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.telegram_adapter import TelegramCredentials, TelegramFailure, TelethonAdapter
from services.media_workflows.config import TelegramProxy
from tests.unit.media_workflows.test_telegram_sessions import setup as _setup

setup = _setup
pytestmark = pytest.mark.asyncio
_BOT_ID = 22
_BOT_NAME = "public_search_bot"
_PEER = types.PeerUser(_BOT_ID)
_SENT_ID = 100


def _bot(*, inline=None, **kwargs):
    return types.User(_BOT_ID, bot=True, access_hash=456, username=_BOT_NAME, bot_inline_placeholder=inline, **kwargs)


def _resolved(bot, *, peer=_PEER):
    return types.contacts.ResolvedPeer(peer, [], [bot])


def _menu(*commands, user_id=_BOT_ID, blocked=False):
    info = types.BotInfo(user_id=user_id, commands=[types.BotCommand(command, "Published by the bot") for command in commands])
    full = types.UserFull(_BOT_ID, types.PeerSettings(), types.PeerNotifySettings(), 0, bot_info=info, blocked=blocked)
    return types.users.UserFull(full, [], [])


def _url_markup():
    return types.ReplyInlineMarkup(
        [
            types.KeyboardInlineButtonRow(
                [
                    types.KeyboardInlineButton("Open", types.InlineButtonTypeUrl("https://files.example/visible")),
                    types.KeyboardInlineButton("Callback", types.InlineButtonTypeCallback(b"fixture-callback", requires_password=True)),
                    types.KeyboardInlineButton("Open WebApp", types.InlineButtonTypeWebView("https://apps.example/undisclosed")),
                    types.KeyboardInlineButton("Log in", types.InlineButtonTypeUrlAuth("https://auth.example/undisclosed", 3)),
                    types.KeyboardInlineButton("Buy", types.InlineButtonTypeBuy()),
                ]
            ),
        ]
    )


class ControlledRpc(TelegramClient):
    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def get_me(self, input_peer=False):
        return self.fixture.account

    async def __call__(self, request, *args, **kwargs):
        state = self.fixture
        state.requests.append(request)
        if isinstance(request, functions.contacts.ResolveUsernameRequest):
            return state.resolved
        if isinstance(request, functions.messages.GetInlineBotResultsRequest):
            if state.flood:
                raise errors.FloodWaitError(request, capture=17)
            return state.inline
        if isinstance(request, functions.users.GetFullUserRequest):
            return state.menu
        raise AssertionError(f"unexpected RPC type {type(request).__name__}")

    @asynccontextmanager
    async def conversation(self, peer, **kwargs):
        self.fixture.conversations.append((peer, kwargs))
        yield self

    async def send_message(self, message, **kwargs):
        self.fixture.sent.append((message, kwargs))
        return types.Message(_SENT_ID, _PEER, message=message, out=True)

    async def get_response(self, sent):
        assert sent.id == _SENT_ID
        if not self.fixture.replies:
            await asyncio.Event().wait()
        return self.fixture.replies.pop(0)


class Fixture:
    def __init__(self):
        self.account = types.User(11, is_self=True)
        self.resolved = _resolved(_bot())
        self.inline = None
        self.flood = False
        self.menu = _menu("search")
        self.replies = []
        self.requests = []
        self.conversations = []
        self.sent = []

    def _client(self, *args, **kwargs):
        client = ControlledRpc(*args, **kwargs)
        client.fixture = self
        return client

    def connect(self, timeout=1):
        adapter = TelethonAdapter(timeout=timeout, client_factory=self._client)
        return adapter.connect(TelegramCredentials(123, "fixture-hash", TelegramProxy()), updates=True)


async def test_inline_search_reads_only_displayed_text_and_explicit_url_links():
    state = Fixture()
    state.resolved = _resolved(_bot(inline="Search"))
    state.inline = types.messages.BotResults(
        123,
        [
            types.BotInlineResult(
                "first",
                "article",
                types.BotInlineMessageText(
                    "Body",
                    entities=[types.MessageEntityTextUrl(0, 4, "https://files.example/entity")],
                    reply_markup=_url_markup(),
                ),
                title="Title",
                description="Description",
                url="https://metadata.example/ignored",
            ),
            types.BotInlineMediaResult("second", "photo", types.BotInlineMessageMediaAuto("Another body")),
        ],
        1,
        [],
        switch_pm=types.InlineBotSwitchPM("Sign in", "private-start"),
    )

    async with state.connect() as client:
        (row,) = await client.search_bot("@PUBLIC_SEARCH_BOT", "Film 2025", 1)

    assert astuple(row) == ("first", "Title\nDescription\nBody", ("https://files.example/entity", "https://files.example/visible"))
    assert [type(request) for request in state.requests] == [functions.contacts.ResolveUsernameRequest, functions.messages.GetInlineBotResultsRequest]
    resolve, search = state.requests
    assert resolve.username.casefold() == _BOT_NAME
    assert search.bot == types.InputUser(_BOT_ID, 456) and isinstance(search.peer, types.InputPeerEmpty)
    assert (search.query, search.offset, search.geo_point) == ("Film 2025", "", None)
    assert state.sent == state.conversations == []
    assert "files.example" not in repr(row)


@pytest.mark.parametrize("reason", ("bot-account", "logged-out", "nonbot-peer", "wrong-peer", "wrong-username", "missing-hash"))
async def test_search_requires_a_regular_account_and_an_exact_bot_peer(reason):
    state = Fixture()
    if reason == "bot-account":
        state.account = types.User(11, bot=True)
    elif reason == "logged-out":
        state.account = None
    elif reason == "nonbot-peer":
        state.resolved = _resolved(types.User(_BOT_ID, username=_BOT_NAME, access_hash=456))
    elif reason == "wrong-peer":
        state.resolved = _resolved(_bot(inline="Search"), peer=types.PeerUser(99))
    elif reason == "wrong-username":
        state.resolved = _resolved(types.User(_BOT_ID, bot=True, username="another_search_bot", access_hash=456, bot_inline_placeholder="Search"))
    else:
        state.resolved = _resolved(types.User(_BOT_ID, bot=True, username=_BOT_NAME, bot_inline_placeholder="Search"))

    async with state.connect() as client:
        with pytest.raises(TelegramFailure) as caught:
            await client.search_bot(_BOT_NAME, "Film", 5)
    revoked = reason in {"bot-account", "logged-out"}
    assert caught.value.code == ("TELEGRAM_SESSION_REVOKED" if revoked else "TELEGRAM_BOT_SEARCH_UNAVAILABLE")
    assert [type(request) for request in state.requests] == ([] if revoked else [functions.contacts.ResolveUsernameRequest])
    assert state.sent == state.conversations == []


@pytest.mark.parametrize("menu", [_menu("start", "help"), _menu("search", user_id=99), _menu("search", blocked=True)])
async def test_only_the_exact_bot_published_search_command_authorizes_one_message(menu):
    state = Fixture()
    state.menu = menu
    async with state.connect() as client:
        with pytest.raises(TelegramFailure) as caught:
            await client.search_bot(_BOT_NAME, "Film", 5)
    assert caught.value.code == "TELEGRAM_BOT_SEARCH_UNAVAILABLE"
    assert [type(request) for request in state.requests] == [functions.contacts.ResolveUsernameRequest, functions.users.GetFullUserRequest]
    assert state.sent == state.conversations == []


def _reply(message_id, *, peer=_PEER, sender=None, target=_SENT_ID, reply_peer=None, text="Ignored"):
    reply_to = types.MessageReplyHeader(reply_to_msg_id=target, reply_to_peer_id=reply_peer) if target is not None else None
    return types.Message(message_id, peer, message=text, from_id=sender, reply_to=reply_to, reply_markup=_url_markup())


async def test_public_search_dialog_accepts_only_a_current_reply_to_its_own_message():
    state = Fixture()
    state.replies = [
        _reply(101, peer=types.PeerUser(99)),
        _reply(102, sender=types.PeerUser(99)),
        _reply(99),
        _reply(103, target=79),
        _reply(104, target=None),
        _reply(105, reply_peer=types.PeerUser(99)),
        _reply(106, text="Verified Bot response"),
    ]
    async with state.connect() as client:
        (row,) = await client.search_bot(_BOT_NAME, "Film\n2025", 10)
    assert astuple(row) == ("106", "Verified Bot response", ("https://files.example/visible",))
    assert state.sent == [("/search Film 2025", {"parse_mode": None, "link_preview": False})]
    ((peer, settings),) = state.conversations
    assert peer == types.InputPeerUser(_BOT_ID, 456)
    assert settings["exclusive"] and settings["total_timeout"] == 1
    assert [type(request) for request in state.requests] == [functions.contacts.ResolveUsernameRequest, functions.users.GetFullUserRequest]


async def test_public_search_does_not_restart_when_the_bot_never_replies_to_the_request():
    state = Fixture()
    state.replies = [_reply(101, target=None)]
    async with state.connect(timeout=0.05) as client:
        with pytest.raises(TelegramFailure) as caught:
            await client.search_bot(_BOT_NAME, "Film", 5)
    assert caught.value.code == "TELEGRAM_BOT_SEARCH_TIMEOUT"
    assert len(state.sent) == 1


async def test_inline_flood_wait_preserves_retry_without_sending_search_command():
    state = Fixture()
    state.resolved = _resolved(_bot(inline="Search"))
    state.flood = True
    async with state.connect() as client:
        with pytest.raises(TelegramFailure) as caught:
            await client.search_bot(_BOT_NAME, "Film", 5)
    assert (caught.value.code, caught.value.retry_seconds) == ("TELEGRAM_FLOOD_WAIT", 17)
    assert state.sent == []


@pytest.mark.parametrize("prompt", ("switch_pm", "switch_webview"))
async def test_empty_inline_results_with_a_switch_report_manual_interaction(prompt):
    state = Fixture()
    state.resolved = _resolved(_bot(inline="Search"))
    button = (
        types.InlineBotSwitchPM("Sign in", "fixture-private") if prompt == "switch_pm" else types.InlineBotWebView("Open site", "https://example.test/private")
    )
    state.inline = types.messages.BotResults(123, [], 1, [], **{prompt: button})
    async with state.connect() as client:
        with pytest.raises(TelegramFailure) as caught:
            await client.search_bot(_BOT_NAME, "Film", 5)
    assert str(caught.value) == "TELEGRAM_BOT_INTERACTION_REQUIRED"
    assert [type(request) for request in state.requests] == [functions.contacts.ResolveUsernameRequest, functions.messages.GetInlineBotResultsRequest]
    assert state.sent == state.conversations == []


async def test_service_bot_search_uses_generation_updates_and_cancels_on_logout(setup, monkeypatch):
    sessions, _, adapter, _, _ = setup
    started = await sessions.start_phone("admin:a", "login", 1, "+10000000000")
    cid = started["challenge_id"]
    waiting = await sessions.confirm_code("admin:a", "code", cid, started["revision"], "12345")
    await sessions.confirm_password("admin:a", "password", cid, waiting["revision"], "synthetic-password")
    generation = await sessions.generation()
    connect = adapter.connect
    called = []

    @asynccontextmanager
    async def track(credentials, session="", *, updates=False):
        called.append(updates)
        async with connect(credentials, session, updates=updates) as client:
            yield client

    async def search(bot, term, limit):
        assert (bot, term, limit) == (_BOT_NAME, "Film", 3)
        adapter.slow_search_started.set()
        await adapter.end_search.wait()
        return ()

    monkeypatch.setattr(adapter, "connect", track)
    monkeypatch.setattr(adapter, "search_bot", search, raising=False)
    with pytest.raises(MediaWorkflowError) as stale:
        await sessions.search_bot(generation + 1, _BOT_NAME, "Film", 3)
    assert stale.value.code == "SESSION_IDENTITY_CHANGED" and called == []

    search_task = asyncio.create_task(sessions.search_bot(generation, _BOT_NAME, "Film", 3))
    try:
        await asyncio.wait_for(adapter.slow_search_started.wait(), 1)
        assert called == [True]
        await sessions.logout("admin:a", "logout", 2)
        with pytest.raises(MediaWorkflowError) as invalidated:
            await asyncio.wait_for(search_task, 1)
        assert invalidated.value.code == "SESSION_IDENTITY_CHANGED"
    finally:
        if not search_task.done():
            search_task.cancel()
        await asyncio.gather(search_task, return_exceptions=True)
