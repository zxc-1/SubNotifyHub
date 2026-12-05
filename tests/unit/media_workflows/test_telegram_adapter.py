import asyncio
import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest
from telethon import TelegramClient, errors, functions, types
from telethon.network.connection import ConnectionTcpFull
from telethon.tl.custom import QRLogin

from services.media_workflows.config import TelegramProxy


@pytest.mark.asyncio
async def test_real_telethon_child_logs_do_not_reach_root(caplog):
    from integrations.media_workflows.telegram_adapter import TelegramCredentials, TelethonAdapter

    class LogProbe(TelegramClient):
        async def connect(self):
            self._log["telethon.network.mtprotosender"].error("synthetic SDK request payload")

        async def disconnect(self):
            pass

    adapter = TelethonAdapter(client_factory=LogProbe)
    async with adapter.connect(TelegramCredentials(123, "fixture-hash", TelegramProxy())):
        logging.getLogger(__name__).error("application marker")
    assert "application marker" in caplog.messages
    assert "synthetic SDK request payload" not in caplog.messages


class _ControlledRpc(TelegramClient):
    """Answers the QR login RPCs: first token, then a redirect to DC 4 that needs the two-step password."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.requests = []
        self.handler = None
        self.switched_to = None

    async def connect(self):
        return None

    async def disconnect(self):
        return None

    async def __call__(self, request, *args, **kwargs):
        self.requests.append(request)
        if isinstance(request, functions.auth.ExportLoginTokenRequest):
            if len(self.requests) == 1:
                return types.auth.LoginToken(datetime.now(UTC) + timedelta(seconds=45), b"fixture")
            return types.auth.LoginTokenMigrateTo(4, b"redirect")
        if isinstance(request, functions.auth.ImportLoginTokenRequest):
            assert request.token == b"redirect"
            raise errors.SessionPasswordNeededError(request)
        raise AssertionError("unexpected RPC")

    async def _switch_dc(self, new_dc):
        self.switched_to = new_dc

    def add_event_handler(self, callback, event=None):
        self.handler = callback

    def remove_event_handler(self, callback, event=None):
        self.handler = None


@pytest.mark.asyncio
async def test_real_telethon_qr_consumes_cross_dc_token_and_requests_two_factor_password():
    from integrations.media_workflows.telegram_adapter import TelegramCredentials, TelegramFailure, TelethonAdapter

    sdk = None

    def factory(*args, **kwargs):
        nonlocal sdk
        assert kwargs["receive_updates"]
        assert kwargs["flood_sleep_threshold"] == 0
        sdk = _ControlledRpc(*args, **kwargs)
        return sdk

    adapter = TelethonAdapter(client_factory=factory)
    credentials = TelegramCredentials(123, "fixture-hash", TelegramProxy())
    async with adapter.connect(credentials, updates=True) as user:
        token = await user.start_qr()
        assert token.uri == "tg://login?token=Zml4dHVyZQ"
        assert isinstance(user._qr, QRLogin)
        wait = asyncio.create_task(user.wait_qr(1))
        for _ in range(100):
            if sdk.handler:
                break
            await asyncio.sleep(0)
        assert sdk.handler is not None
        await sdk.handler(types.UpdateLoginToken())
        with pytest.raises(TelegramFailure) as exc:
            await wait
        assert str(exc.value) == "TELEGRAM_PASSWORD_REQUIRED"
        assert sdk.switched_to == 4
        assert sdk.handler is None


@pytest.mark.asyncio
@pytest.mark.parametrize("scheme", ["socks5", "http"])
async def test_real_telethon_connection_negotiates_configured_proxy_on_loopback(scheme):
    from integrations.media_workflows.telegram_adapter import TelegramCredentials, telethon_proxy

    proxy_traffic = asyncio.Future()

    async def proxy(reader, writer):
        try:
            if scheme == "socks5":
                greeting = await reader.readexactly(4)
                writer.write(b"\x05\x02")
                await writer.drain()
                auth = await reader.readexactly(7)
                writer.write(b"\x01\x00")
                await writer.drain()
                request = await reader.readexactly(10)
                writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
                proxy_traffic.set_result((greeting, auth, request))
            else:
                request = await reader.readuntil(b"\r\n\r\n")
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
                proxy_traffic.set_result(request)
            await writer.drain()
            await reader.read()
        except Exception as exc:
            if not proxy_traffic.done():
                proxy_traffic.set_exception(exc)
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(proxy, "127.0.0.1", 0)
    async with server:
        settings = TelegramProxy(enabled=True, scheme=scheme, host="127.0.0.1", port=server.sockets[0].getsockname()[1])
        credentials = TelegramCredentials(123, "fixture-hash", settings, ("aa", "bb"))
        connection = ConnectionTcpFull(
            "192.0.2.44",
            443,
            1,
            loggers=defaultdict(lambda: logging.getLogger(__name__)),
            proxy=telethon_proxy(credentials),
        )
        sock = await connection._proxy_connect(timeout=1)
        try:
            seen = await asyncio.wait_for(proxy_traffic, 1)
        finally:
            sock.close()
    if scheme == "socks5":
        greeting, auth, request = seen
        assert greeting[:2] == b"\x05\x02"
        assert auth == b"\x01\x02aa\x02bb"
        assert request == b"\x05\x01\x00\x01\xc0\x00\x02,\x01\xbb"
    else:
        assert b"CONNECT 192.0.2.44:443 HTTP/1.1" in seen
        assert b"Proxy-Authorization: Basic YWE6YmI=" in seen


@pytest.mark.asyncio
async def test_real_telethon_sign_in_uses_the_stored_code_hash_and_exposes_flood_wait():
    from integrations.media_workflows.telegram_adapter import TelegramCredentials, TelegramFailure, TelethonAdapter

    requests = []

    class ControlledRpc(TelegramClient):
        async def connect(self):
            return None

        async def disconnect(self):
            return None

        async def get_me(self, input_peer=False):
            return None

        async def __call__(self, request, *args, **kwargs):
            requests.append(request)
            if isinstance(request, functions.auth.SendCodeRequest):
                return types.auth.SentCode(type=types.auth.SentCodeTypeApp(length=5), phone_code_hash="fixture-verifier")
            if isinstance(request, functions.auth.SignInRequest):
                raise errors.FloodWaitError(request, capture=31)
            raise AssertionError("unexpected RPC")

    adapter = TelethonAdapter(client_factory=ControlledRpc)
    credentials = TelegramCredentials(123, "fixture-hash", TelegramProxy())
    async with adapter.connect(credentials) as client:
        code_hash = await client.send_code("+10000000000")
        with pytest.raises(TelegramFailure) as exc:
            await client.confirm_code(phone="+10000000000", code="36500", code_hash=code_hash)

    assert [type(r) for r in requests] == [functions.auth.SendCodeRequest, functions.auth.SignInRequest]
    assert requests[0].phone_number == "10000000000"
    assert requests[-1].phone_code_hash == "fixture-verifier"
    assert requests[-1].phone_code == "36500"
    assert (exc.value.code, exc.value.retry_seconds) == ("TELEGRAM_FLOOD_WAIT", 31)


@pytest.mark.asyncio
async def test_real_telethon_search_uses_channel_entities_and_offset_without_joining():
    from types import SimpleNamespace

    from integrations.media_workflows.telegram_adapter import TelegramCredentials, TelegramFailure, TelethonAdapter

    channel = types.Channel(
        id=442,
        title="Example private channel",
        photo=types.ChatPhotoEmpty(),
        date=datetime.now(UTC),
        broadcast=True,
    )
    peer = types.InputPeerChannel(channel_id=442, access_hash=99)
    message = types.Message(
        id=10,
        peer_id=types.PeerChannel(442),
        date=datetime(2026, 1, 1, tzinfo=UTC),
        message="Synthetic title",
        entities=[types.MessageEntityTextUrl(0, 9, "https://example.invalid/file")],
    )
    requests = []

    class ControlledRpc(TelegramClient):
        async def connect(self):
            return None

        async def disconnect(self):
            return None

        async def iter_dialogs(self, *args, **kwargs):
            yield SimpleNamespace(id=-1000000000442, entity=channel, input_entity=peer)

        async def __call__(self, request, *args, **kwargs):
            requests.append(request)
            if isinstance(request, functions.messages.SearchRequest):
                return types.messages.Messages(messages=[message], topics=[], chats=[channel], users=[])
            raise AssertionError("unexpected RPC")

    adapter = TelethonAdapter(client_factory=ControlledRpc)
    credentials = TelegramCredentials(123, "fixture-hash", TelegramProxy())
    async with adapter.connect(credentials) as client:
        assert await client.check_access("-1000000000442") is True
        assert await client.check_access("442") is True
        assert await client.check_access("-442") is True
        for invalid in ("-443", "@"):
            with pytest.raises(TelegramFailure, match="TELEGRAM_CHANNEL_ACCESS_DENIED"):
                await client.check_access(invalid)
        assert [item.channel_id for item in await client.list_channels()] == ["-1000000000442"]
        messages = await client.search_messages("-1000000000442", "Synthetic", 5, before=11)

    assert [type(r) for r in requests] == [functions.messages.SearchRequest]
    assert requests[0].offset_id == 11
    assert requests[0].q == "Synthetic"
    assert requests[0].peer == peer
    assert (messages[0].message_id, messages[0].text) == (10, "Synthetic title")
    assert messages[0].links == ("https://example.invalid/file",)
