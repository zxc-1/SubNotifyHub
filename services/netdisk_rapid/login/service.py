from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from core.logging import get_biz_logger_adapter
from integrations.netdisk_connections.crypto import CredentialDecryptError, CredentialEncryptError, CredentialKeyringError
from services.netdisk_rapid.credentials import SOURCE_FIELDS
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.login.base import LoginAdapter, LoginChallenge, LoginPollResult, LoginStatus
from services.netdisk_rapid.login.qr import png_data_uri, qr_svg_data_uri
from services.netdisk_rapid.sanitization import redact_sensitive_text

biz = get_biz_logger_adapter(__name__)

_TERMINAL: frozenset[str] = frozenset({"authorized", "expired", "failed", "cancelled"})
_MIN_POLL_SECONDS = 1.5
_MAX_POLL_ERRORS = 3
_TERMINAL_RETENTION = timedelta(minutes=5)
_BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def default_login_client() -> httpx.AsyncClient:
    # 每个登录会话独立 client：独立 Cookie jar，不污染进程共享 client，结束即关闭。
    return httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=10.0), headers={"User-Agent": _BROWSER_UA}, follow_redirects=False)


@dataclass
class _Session:
    session_id: str
    adapter: LoginAdapter
    client: httpx.AsyncClient
    state: dict[str, Any]
    created_at: datetime
    expires_at: datetime
    status: LoginStatus = "pending"
    message: str | None = None
    ended_at: datetime | None = None
    last_poll: datetime | None = None
    errors: int = 0
    configured: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class SourceLoginService:
    """In-process QR login sessions (single-container deployment).

    Adapter state, cookies and tokens never leave the server; on success the
    credential is written through RapidCredentialStore.configure_source.
    """

    def __init__(
        self,
        credentials: Any,
        *,
        adapters: Iterable[LoginAdapter],
        clock: Callable[[], datetime] | None = None,
        client_factory: Callable[[], httpx.AsyncClient] = default_login_client,
        max_sessions: int = 16,
    ) -> None:
        self.credentials = credentials
        self._adapters: dict[tuple[str, str], LoginAdapter] = {}
        for adapter in adapters:
            allowed = set(SOURCE_FIELDS.get(adapter.provider_id, ()))
            if not adapter.owned_fields or not set(adapter.owned_fields) <= allowed:
                raise ValueError(f"login adapter {adapter.provider_id}/{adapter.method} owns unknown credential fields")
            self._adapters[(adapter.provider_id, adapter.method)] = adapter
        self._clock = clock or (lambda: datetime.now(UTC))
        self._client_factory = client_factory
        self._max_sessions = max_sessions
        self._sessions: dict[str, _Session] = {}

    def methods(self, provider_id: str) -> list[dict[str, str]]:
        return [{"method": method, "label": adapter.label} for (pid, method), adapter in self._adapters.items() if pid == provider_id]

    async def start(self, provider_id: str, method: str) -> dict[str, Any]:
        adapter = self._adapters.get((provider_id, method))
        if adapter is None:
            raise NetdiskRapidError("LOGIN_METHOD_UNSUPPORTED", "this source does not support the requested login method")
        await self._sweep()
        client = self._client_factory()
        started = False
        try:
            challenge = await adapter.start(client)
            image = _challenge_image(challenge)
            started = True
        finally:
            if not started:
                await client.aclose()
        now = self._clock()
        session = _Session(secrets.token_urlsafe(24), adapter, client, dict(challenge.state), now, now + timedelta(seconds=challenge.ttl_seconds))
        self._sessions[session.session_id] = session
        await self._evict_over_capacity()
        return {**self._view(session), "qr_image": image}

    async def poll(self, session_id: str) -> dict[str, Any]:
        await self._sweep()
        session = self._sessions.get(session_id)
        if session is None:
            raise NetdiskRapidError("LOGIN_SESSION_NOT_FOUND", "login session is not found or has ended")
        async with session.lock:
            if session.status not in _TERMINAL:
                await self._advance(session)
        if session.status in _TERMINAL:
            # 轮询期间被取消/过期时，_finish 把关闭推迟到这里，避免关掉在途请求的 client。
            await _close_client(session)
        return self._view(session)

    async def cancel(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is not None and session.status not in _TERMINAL:
            await self._finish(session, "cancelled", None)

    async def close(self) -> None:
        sessions, self._sessions = list(self._sessions.values()), {}
        for session in sessions:
            if session.status not in _TERMINAL:
                await self._finish(session, "cancelled", None)

    async def _advance(self, session: _Session) -> None:
        now = self._clock()
        if session.last_poll is not None and (now - session.last_poll).total_seconds() < _MIN_POLL_SECONDS:
            return
        session.last_poll = now
        try:
            result = await session.adapter.poll(session.client, session.state)
        except (NetdiskRapidError, httpx.HTTPError) as exc:
            if session.status not in _TERMINAL:
                await self._record_poll_error(session, exc)
            return
        if session.status in _TERMINAL:
            # 等待上游期间会话已被取消/过期：迟到的结果（包括授权）一律丢弃，不写凭据。
            return
        session.errors = 0
        await self._apply(session, result)

    async def _apply(self, session: _Session, result: LoginPollResult) -> None:
        if result.status == "authorized":
            await self._authorize(session, result.values)
            return
        if result.status == "failed":
            # 适配器返回的 message 是本地固定文案，不含上游响应，可直接记录。
            biz.warn(
                "网盘扫码登录已停止：网盘拒绝登录或凭据交换未完成。请重新扫码，或改用手动填写凭据。",
                provider=session.adapter.provider_id,
                reason=result.message,
            )
        if result.status in _TERMINAL:
            await self._finish(session, result.status, result.message)
        else:
            session.status, session.message = result.status, result.message

    async def _record_poll_error(self, session: _Session, exc: Exception) -> None:
        session.errors += 1
        if session.errors >= _MAX_POLL_ERRORS:
            biz.warn(
                "网盘扫码登录轮询连续失败：已停止本次登录。请检查网络后重新获取二维码，或稍后重试。",
                provider=session.adapter.provider_id,
                error=redact_sensitive_text(exc),
            )
            await self._finish(session, "failed", "网盘登录服务暂时不可用，请重新获取二维码")

    async def _authorize(self, session: _Session, values: dict[str, str]) -> None:
        owned = session.adapter.owned_fields
        payload = {name: str(values.get(name) or "").strip() for name in owned}
        if not any(payload.values()):
            await self._finish(session, "failed", "登录已确认，但没有拿到可用凭据，请重试")
            return
        try:
            result = await self.credentials.configure_source(session.adapter.provider_id, payload)
        except (NetdiskRapidError, CredentialKeyringError, CredentialDecryptError, CredentialEncryptError) as exc:
            biz.warn(
                "网盘扫码登录已确认，但凭据写入失败：凭据未保存，请检查 Rapid 凭据密钥后重试。",
                provider=session.adapter.provider_id,
                error=redact_sensitive_text(exc),
            )
            await self._finish(session, "failed", "登录成功但凭据保存失败，请重试")
            return
        session.configured = bool(result.get("configured"))
        await self._finish(session, "authorized", None)

    async def _finish(self, session: _Session, status: LoginStatus, message: str | None) -> None:
        session.status, session.message = status, message
        session.ended_at = self._clock()
        session.state.clear()
        if not session.lock.locked():
            await _close_client(session)

    async def _sweep(self) -> None:
        now = self._clock()
        for session in list(self._sessions.values()):
            if session.status not in _TERMINAL and now >= session.expires_at:
                await self._finish(session, "expired", "二维码已过期，请重新获取")
            elif session.ended_at is not None and now - session.ended_at > _TERMINAL_RETENTION:
                self._sessions.pop(session.session_id, None)

    async def _evict_over_capacity(self) -> None:
        # 先淘汰已结束的会话，再按创建时间淘汰最旧的进行中会话。
        ordered = sorted(self._sessions.values(), key=lambda s: (s.status not in _TERMINAL, s.created_at))
        while len(self._sessions) > self._max_sessions and ordered:
            victim = ordered.pop(0)
            self._sessions.pop(victim.session_id, None)
            if victim.status not in _TERMINAL:
                await self._finish(victim, "cancelled", None)

    def _view(self, session: _Session) -> dict[str, Any]:
        return {
            "session_id": session.session_id,
            "provider_id": session.adapter.provider_id,
            "method": session.adapter.method,
            "status": session.status,
            "message": session.message,
            "expires_at": session.expires_at.isoformat(),
            "configured": session.configured,
        }


async def _close_client(session: _Session) -> None:
    if not session.client.is_closed:
        await session.client.aclose()


def _challenge_image(challenge: LoginChallenge) -> str:
    if challenge.qr_png:
        return png_data_uri(challenge.qr_png)
    if challenge.qr_content:
        return qr_svg_data_uri(challenge.qr_content)
    raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", "login provider returned no QR code")


__all__ = ["SourceLoginService", "default_login_client"]
