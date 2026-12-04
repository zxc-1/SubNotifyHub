"""Telegram user sessions isolated from the notification bot."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.logging import get_biz_logger
from domain.media_workflows.errors import MediaWorkflowError

if TYPE_CHECKING:
    from services.media_workflows.config import TelegramProxy


# Telethon builds its child loggers through the logging registry. Its raw RPC
# diagnostics can include verification data and private message contents.
_SDK_LOG = logging.getLogger("media.telegram.sdk")
_SDK_LOG.propagate = False
_SDK_LOG.addHandler(logging.NullHandler())
biz = get_biz_logger(__name__)


class TelegramFailure(Exception):
    def __init__(self, code: str, *, retry_seconds: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retry_seconds = retry_seconds


@dataclass(frozen=True, slots=True)
class TelegramCredentials:
    api_id: int
    api_hash: str = field(repr=False)
    proxy: TelegramProxy = field(repr=False)
    proxy_auth: tuple[str, str] | None = field(default=None, repr=False)


@dataclass(frozen=True, slots=True)
class QrToken:
    uri: str = field(repr=False)
    expires_at_ms: int


@dataclass(frozen=True, slots=True)
class TelegramChannel:
    channel_id: str
    name: str
    username: str | None


@dataclass(frozen=True, slots=True)
class TelegramMessage:
    message_id: int
    text: str = field(repr=False)
    links: tuple[str, ...] = field(repr=False)
    published_at_ms: int | None
    resource_lines: tuple[tuple[str, tuple[str, ...]], ...] | None = field(default=None, repr=False)
    message_type: str = "text"
    outgoing: bool = False


@dataclass(frozen=True, slots=True)
class TelegramBotResult:
    result_id: str = field(repr=False)
    text: str = field(repr=False)
    links: tuple[str, ...] = field(repr=False)


def _bot_result(result_id: str, message, *headings: str | None) -> TelegramBotResult:
    from telethon.tl import types

    text = "\n".join(part for part in (*headings, getattr(message, "message", None)) if part)
    links = [entity.url for entity in getattr(message, "entities", None) or () if isinstance(entity, types.MessageEntityTextUrl)]
    markup = getattr(message, "reply_markup", None)
    if isinstance(markup, types.ReplyInlineMarkup):
        links.extend(button.type.url for row in markup.rows for button in row.buttons if isinstance(button.type, types.InlineButtonTypeUrl))
    return TelegramBotResult(result_id, text, tuple(dict.fromkeys(links)))


def telethon_proxy(credentials: TelegramCredentials) -> tuple | None:
    proxy = credentials.proxy
    if not proxy.enabled:
        return None
    username, password = credentials.proxy_auth or (None, None)
    return proxy.scheme, proxy.host, proxy.port, proxy.rdns, username, password


def _safe_failure(exc: Exception, *, proxied: bool) -> TelegramFailure:
    from telethon import errors

    try:
        from python_socks import ProxyError
    except ImportError:
        ProxyError = OSError

    if isinstance(exc, errors.FloodError):
        return TelegramFailure("TELEGRAM_FLOOD_WAIT", retry_seconds=max(1, getattr(exc, "seconds", 60)))
    code_groups = {
        "TELEGRAM_PASSWORD_REQUIRED": (errors.SessionPasswordNeededError,),
        "TELEGRAM_PASSWORD_INVALID": (errors.PasswordHashInvalidError,),
        "TELEGRAM_CODE_INVALID": (errors.PhoneCodeEmptyError, errors.PhoneCodeInvalidError),
        "TELEGRAM_CHALLENGE_EXPIRED": (
            errors.PhoneCodeExpiredError,
            errors.AuthTokenExpiredError,
            errors.AuthTokenInvalidError,
        ),
        "TELEGRAM_CHANNEL_ACCESS_DENIED": (
            errors.ChannelPrivateError,
            errors.ChannelInvalidError,
            errors.UserNotParticipantError,
            errors.UsernameInvalidError,
            errors.UsernameNotOccupiedError,
            errors.PeerIdInvalidError,
        ),
        "TELEGRAM_SESSION_REVOKED": (errors.UnauthorizedError, errors.AuthKeyError),
        "TELEGRAM_PHONE_INVALID": (errors.PhoneNumberInvalidError,),
        "TELEGRAM_API_CREDENTIAL_INVALID": (errors.ApiIdInvalidError,),
    }
    for code, types in code_groups.items():
        if isinstance(exc, types):
            return TelegramFailure(code)
    if isinstance(exc, (OSError, ProxyError)):
        return TelegramFailure("TELEGRAM_PROXY_UNAVAILABLE" if proxied else "TELEGRAM_NETWORK_UNAVAILABLE")
    return TelegramFailure("TELEGRAM_UPSTREAM_ERROR")


class TelethonAdapter:
    def __init__(self, *, timeout: float = 30.0, client_factory=None) -> None:
        self.timeout = timeout
        self._client_factory = client_factory

    @asynccontextmanager
    async def connect(
        self,
        credentials: TelegramCredentials,
        session: str = "",
        *,
        updates: bool = False,
    ) -> AsyncIterator[TelethonUser]:
        # Import only when the dedicated user account is configured.
        try:
            from telethon import TelegramClient
            from telethon.sessions import StringSession
        except ImportError:
            raise TelegramFailure("TELEGRAM_SDK_UNAVAILABLE") from None

        proxy = telethon_proxy(credentials)
        client = None
        try:
            if proxy is not None:
                try:
                    from python_socks.async_.asyncio import Proxy  # noqa: F401
                except ImportError:
                    raise TelegramFailure("TELEGRAM_PROXY_UNAVAILABLE") from None

            factory = self._client_factory or TelegramClient
            client = factory(
                StringSession(session),
                credentials.api_id,
                credentials.api_hash,
                proxy=proxy,
                timeout=self.timeout,
                request_retries=0,
                connection_retries=0,
                auto_reconnect=False,
                flood_sleep_threshold=0,
                receive_updates=updates,
                base_logger=_SDK_LOG,
            )
            async with asyncio.timeout(self.timeout):
                await client.connect()
            yield TelethonUser(client, self.timeout, proxied=proxy is not None)
        except (TelegramFailure, MediaWorkflowError):
            raise
        except Exception as exc:
            raise _safe_failure(exc, proxied=proxy is not None) from None
        finally:
            if client is not None:
                try:
                    async with asyncio.timeout(5):
                        await client.disconnect()
                except Exception:
                    # Connection cleanup errors contain no actionable account state.
                    biz.warn("⚠️ Telegram 用户会话断开未完成：这次连接已丢弃，下次使用时将自动重新连接。")


class TelethonUser:
    def __init__(self, client, timeout: float, *, proxied: bool) -> None:
        self._client = client
        self._timeout = timeout
        self._proxied = proxied
        self._qr = None
        self._dialogs = None

    async def start_qr(self) -> QrToken:
        async with asyncio.timeout(self._timeout):
            self._qr = await self._client.qr_login()
        return QrToken(self._qr.url, int(self._qr.expires.timestamp() * 1000))

    async def wait_qr(self, timeout: float) -> None:
        try:
            async with asyncio.timeout(timeout):
                await self._qr.wait(timeout=timeout)
        except TimeoutError:
            raise TelegramFailure("TELEGRAM_CHALLENGE_EXPIRED") from None
        except Exception as exc:
            raise _safe_failure(exc, proxied=self._proxied) from None

    async def send_code(self, phone: str) -> str:
        from telethon import utils
        from telethon.tl.functions.auth import SendCodeRequest
        from telethon.tl.types import CodeSettings

        # The high-level helper automatically sends extra requests in some
        # error cases. Each local start is allowed one explicit send.
        normalized_phone = utils.parse_phone(phone)
        if normalized_phone is None:
            raise TelegramFailure("TELEGRAM_PHONE_INVALID")
        async with asyncio.timeout(self._timeout):
            sent = await self._client(SendCodeRequest(normalized_phone, self._client.api_id, self._client.api_hash, CodeSettings()))
        code_hash = getattr(sent, "phone_code_hash", None)
        if not code_hash:
            raise TelegramFailure("TELEGRAM_UPSTREAM_ERROR")
        return code_hash

    async def confirm_code(self, *, phone: str, code: str, code_hash: str) -> None:
        try:
            async with asyncio.timeout(self._timeout):
                await self._client.sign_in(phone=phone, code=code, phone_code_hash=code_hash)
        except Exception as exc:
            raise _safe_failure(exc, proxied=self._proxied) from None

    async def confirm_password(self, password: str) -> None:
        try:
            async with asyncio.timeout(self._timeout):
                await self._client.sign_in(password=password)
        except Exception as exc:
            raise _safe_failure(exc, proxied=self._proxied) from None

    def session(self) -> str:
        return self._client.session.save()

    async def identity(self) -> str:
        async with asyncio.timeout(self._timeout):
            who = await self._client.get_me()
        if who is None or who.bot:
            raise TelegramFailure("TELEGRAM_SESSION_REVOKED")
        digits = "".join(filter(str.isdigit, who.phone or ""))
        return "••••" + (digits[-4:] if len(digits) > 4 else str(who.id)[-4:])

    async def logout(self) -> bool:
        async with asyncio.timeout(self._timeout):
            return await self._client.log_out()

    async def list_channels(self) -> tuple[TelegramChannel, ...]:
        return tuple(channel for channel, _ in await self._accessible_dialogs())

    async def _accessible_dialogs(self) -> tuple:
        from telethon.tl.types import Channel

        if self._dialogs is None:
            dialogs = []
            async with asyncio.timeout(self._timeout):
                async for dialog in self._client.iter_dialogs():
                    peer = dialog.entity
                    if isinstance(peer, Channel) and not peer.left:
                        dialogs.append(
                            (
                                TelegramChannel(str(dialog.id), peer.title, peer.username),
                                dialog.input_entity,
                            )
                        )
            self._dialogs = tuple(dialogs)
        return self._dialogs

    async def _resolve_channel(self, channel_id: str):
        from telethon.tl.functions.channels import GetParticipantRequest
        from telethon.tl.types import InputPeerChannel
        from telethon.utils import resolve_id

        name = channel_id.removeprefix("@").casefold()
        if not name:
            raise TelegramFailure("TELEGRAM_CHANNEL_ACCESS_DENIED")
        numeric_id = resolve_id(int(name))[0] if re.fullmatch(r"-?[0-9]{1,19}", name) else None
        for channel, peer in await self._accessible_dialogs():
            if numeric_id == peer.channel_id or name == (channel.username or "").casefold():
                return peer
        if name.isnumeric() or name.startswith("-"):
            raise TelegramFailure("TELEGRAM_CHANNEL_ACCESS_DENIED")
        async with asyncio.timeout(self._timeout):
            try:
                peer = await self._client.get_input_entity(name)
            except ValueError:
                raise TelegramFailure("TELEGRAM_CHANNEL_ACCESS_DENIED") from None
            if not isinstance(peer, InputPeerChannel):
                raise TelegramFailure("TELEGRAM_CHANNEL_ACCESS_DENIED")
            await self._client(GetParticipantRequest(peer, "me"))
        return peer

    async def check_access(self, channel_id: str) -> bool:
        await self._resolve_channel(channel_id)
        return True

    async def search_messages(self, channel_id: str, keyword: str, limit: int, before: int = 0) -> tuple[TelegramMessage, ...]:
        from telethon.tl.types import MessageEntityTextUrl

        from integrations.media_workflows.tg_message_parser import telegram_entity_lines

        peer = await self._resolve_channel(channel_id)
        messages = []
        async with asyncio.timeout(self._timeout):
            async for item in self._client.iter_messages(peer, search=keyword, limit=limit, offset_id=before):
                entities = [(entity.offset, entity.length, entity.url) for entity in item.entities or () if isinstance(entity, MessageEntityTextUrl)]
                text = item.raw_text or ""
                messages.append(
                    TelegramMessage(
                        item.id,
                        text,
                        tuple(url for _, _, url in entities),
                        int(item.date.timestamp() * 1000) if item.date else None,
                        telegram_entity_lines(text, entities),
                    )
                )
        return tuple(messages)

    async def search_bot(self, bot_username: str, term: str, limit: int) -> tuple[TelegramBotResult, ...]:
        from telethon import errors
        from telethon.tl import functions, types

        if limit <= 0:
            return ()
        username = bot_username.strip().removeprefix("@")
        term = " ".join(term.split())
        if not term or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,31}", username):
            raise TelegramFailure("TELEGRAM_BOT_SEARCH_UNAVAILABLE")
        try:
            async with asyncio.timeout(self._timeout):
                account = await self._client.get_me()
                if not isinstance(account, types.User) or account.bot or account.deleted:
                    raise TelegramFailure("TELEGRAM_SESSION_REVOKED")
                bot = await self._resolve_search_bot(username.lower())
                input_user = types.InputUser(bot.id, bot.access_hash)
                if bot.bot_inline_placeholder is not None:
                    response = await self._client(functions.messages.GetInlineBotResultsRequest(input_user, types.InputPeerEmpty(), term, ""))
                    if not isinstance(response, types.messages.BotResults):
                        raise TelegramFailure("TELEGRAM_BOT_SEARCH_UNAVAILABLE")
                    if not response.results and (response.switch_pm is not None or response.switch_webview is not None):
                        raise TelegramFailure("TELEGRAM_BOT_INTERACTION_REQUIRED")
                    return tuple(_bot_result(row.id, row.send_message, row.title, row.description) for row in response.results[:limit])
                return (await self._search_bot_dialog(input_user, term),)
        except TimeoutError:
            raise TelegramFailure("TELEGRAM_BOT_SEARCH_TIMEOUT") from None
        except (errors.UsernameInvalidError, errors.UsernameNotOccupiedError, errors.PeerIdInvalidError, errors.BotInlineDisabledError, errors.BotInvalidError):
            raise TelegramFailure("TELEGRAM_BOT_SEARCH_UNAVAILABLE") from None
        except TelegramFailure:
            raise
        except Exception as exc:
            raise _safe_failure(exc, proxied=self._proxied) from None

    async def execute_bot_command(self, username: str, command: str, timeout: int, before_send: Callable[[], Awaitable[None]]) -> dict:
        from telethon.tl import functions, types

        async with asyncio.timeout(self._timeout):
            bot = await self._resolve_search_bot(username.removeprefix("@").lower())
            full = await self._client(functions.users.GetFullUserRequest(types.InputUser(bot.id, bot.access_hash)))
        if not isinstance(full, types.users.UserFull):
            raise TelegramFailure("TELEGRAM_BOT_COMMAND_UNAVAILABLE")
        profile = full.full_user
        if profile.id != bot.id or profile.blocked or profile.contact_require_premium or profile.send_paid_messages_stars:
            raise TelegramFailure("TELEGRAM_BOT_COMMAND_UNAVAILABLE")
        peer = types.PeerUser(bot.id)
        input_peer = types.InputPeerUser(bot.id, bot.access_hash)
        async with self._client.conversation(input_peer, timeout=timeout, exclusive=True) as conversation:
            await before_send()
            async with asyncio.timeout(self._timeout):
                sent = await conversation.send_message(command, parse_mode=None, link_preview=False)
            if not isinstance(sent, types.Message) or not sent.out or sent.peer_id != peer or sent.id <= 0:
                raise TelegramFailure("TELEGRAM_UPSTREAM_ERROR")
            try:
                async with asyncio.timeout(timeout):
                    while True:
                        reply = await conversation.get_response(sent)
                        if not isinstance(reply, types.Message) or reply.out or reply.peer_id != peer or reply.id <= sent.id:
                            continue
                        if reply.from_id not in (None, peer):
                            continue
                        header = reply.reply_to
                        if header is not None and (
                            not isinstance(header, types.MessageReplyHeader) or header.reply_to_msg_id != sent.id or header.reply_to_peer_id not in (None, peer)
                        ):
                            continue
                        return {"outcome": "success", "sent_message_id": sent.id, "response_received": (reply.message or "")[:4096]}
            except TimeoutError:
                return {"outcome": "timeout", "sent_message_id": sent.id, "response_received": None}

    async def _resolve_search_bot(self, username: str):
        from telethon.tl import functions, types

        resolved = await self._client(functions.contacts.ResolveUsernameRequest(username))
        if isinstance(resolved, types.contacts.ResolvedPeer) and isinstance(resolved.peer, types.PeerUser):
            for user in resolved.users:
                if not isinstance(user, types.User) or user.id != resolved.peer.user_id or not user.bot or user.deleted or user.min:
                    continue
                names = {(user.username or "").lower(), *(alias.username.lower() for alias in user.usernames or () if alias.active and not alias.expired)}
                if username in names and type(user.access_hash) is int:
                    return user
        raise TelegramFailure("TELEGRAM_BOT_SEARCH_UNAVAILABLE")

    async def _search_bot_dialog(self, bot, term: str) -> TelegramBotResult:
        from telethon.tl import functions, types

        full = await self._client(functions.users.GetFullUserRequest(bot))
        if not isinstance(full, types.users.UserFull):
            raise TelegramFailure("TELEGRAM_BOT_SEARCH_UNAVAILABLE")
        profile = full.full_user
        info = profile.bot_info
        if (
            profile.id != bot.user_id
            or profile.blocked
            or profile.contact_require_premium
            or profile.send_paid_messages_stars
            or not isinstance(info, types.BotInfo)
            or info.user_id not in {None, bot.user_id}
            or not any(command.command == "search" for command in info.commands or ())
        ):
            raise TelegramFailure("TELEGRAM_BOT_SEARCH_UNAVAILABLE")

        peer = types.PeerUser(bot.user_id)
        input_peer = types.InputPeerUser(bot.user_id, bot.access_hash)
        async with self._client.conversation(input_peer, timeout=self._timeout, total_timeout=self._timeout, exclusive=True) as conversation:
            sent = await conversation.send_message(f"/search {term}", parse_mode=None, link_preview=False)
            if not isinstance(sent, types.Message) or not sent.out or sent.peer_id != peer or sent.id <= 0:
                raise TelegramFailure("TELEGRAM_UPSTREAM_ERROR")
            while True:
                reply = await conversation.get_response(sent)
                if not isinstance(reply, types.Message) or reply.out or reply.peer_id != peer or reply.id <= sent.id:
                    continue
                if reply.from_id is not None and reply.from_id != peer:
                    continue
                header = reply.reply_to
                if (
                    isinstance(header, types.MessageReplyHeader)
                    and header.reply_to_msg_id == sent.id
                    and (header.reply_to_peer_id is None or header.reply_to_peer_id == peer)
                ):
                    return _bot_result(str(reply.id), reply)
