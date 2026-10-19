from __future__ import annotations

import hashlib
import hmac
import math
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from core.storage.blob_store import AsyncKVStore, AsyncMemoryKVStore, AsyncSQLiteKVStore
from forward_bridge.auth_state import get_mediahelp_state
from forward_bridge.config import get_mediahelp_base
from ports.stores import get_kv_store_async
from settings.runtime import get_settings


@dataclass(frozen=True)
class RexBinding:
    username: str
    base: str
    password: str = field(default="", repr=False)


def current_binding() -> RexBinding:
    username = str(getattr(get_settings(), "MEDIAHELP_LOGIN_USERNAME", "") or "").strip()
    raw = get_mediahelp_base()
    try:
        parts = urlsplit(raw)
        valid = parts.scheme.lower() in {"http", "https"} and bool(parts.hostname)
        valid = valid and parts.username is None and parts.password is None and not (parts.query or parts.fragment)
        _ = parts.port
    except ValueError as exc:
        raise HTTPException(503, "Rex upstream binding is not configured") from exc
    if not username or not valid:
        raise HTTPException(503, "Rex requires MEDIAHELP_LOGIN_USERNAME and MEDIAHELP_BASE")
    base = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))
    password = str(getattr(get_settings(), "MEDIAHELP_LOGIN_PASSWORD", "") or "").strip()
    return RexBinding(username, base, password=password)


def active_username() -> str:
    return str(get_mediahelp_state().login_username or "").strip()


def session_ttl() -> int:
    days = getattr(get_settings(), "REX_SESSION_TTL_DAYS", 30)
    if type(days) is not int or not 1 <= days <= 365:
        raise HTTPException(503, "Rex session TTL must be between 1 and 365 days")
    return days * 86400


def session_auto_renew() -> bool:
    enabled = getattr(get_settings(), "REX_SESSION_AUTO_RENEW", True)
    if type(enabled) is not bool:
        raise HTTPException(503, "Rex session renewal policy must be a boolean")
    return enabled


def default_store() -> AsyncKVStore:
    store = get_kv_store_async()
    backend = str(getattr(get_settings(), "KV_STORE_BACKEND", "") or "sqlite").strip().lower()
    if isinstance(store, AsyncMemoryKVStore) and backend != "memory":
        raise HTTPException(503, "Rex session store unavailable")
    if isinstance(store, AsyncSQLiteKVStore):
        return AsyncSQLiteKVStore(strict=True)
    return store


class RexSessions:
    def __init__(self, store_provider: Callable[[], AsyncKVStore] = default_store, *, now: Callable[[], float] = time.time):
        self.store_provider = store_provider
        self.now = now

    @staticmethod
    def _key(token: str) -> str:
        return "rex:session:v1:" + hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def _credential_tag(token: str, binding: RexBinding) -> str:
        # A stored record alone must not expose a guessable password hash.
        return hmac.new(token.encode(), binding.password.encode(), hashlib.sha256).hexdigest()

    async def issue(self, binding: RexBinding, *, ttl_sec: int) -> str:
        if type(ttl_sec) is not int or not 0 < ttl_sec <= 365 * 86400:
            raise HTTPException(503, "invalid Rex session TTL")
        token = secrets.token_urlsafe(32)
        record = {
            "version": 2,
            "username": binding.username,
            "base": binding.base,
            "expires_at": self.now() + ttl_sec,
            "credential_tag": self._credential_tag(token, binding),
        }
        try:
            await self.store_provider().set_json(self._key(token), record, ttl_sec=ttl_sec)
        except Exception as exc:
            raise HTTPException(503, "Rex session store unavailable") from exc
        return token

    async def authenticate(self, token: str, binding: RexBinding, *, renew_ttl_sec: int | None = None) -> RexBinding:
        if renew_ttl_sec is not None and (type(renew_ttl_sec) is not int or not 0 < renew_ttl_sec <= 365 * 86400):
            raise HTTPException(503, "invalid Rex session renewal TTL")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise HTTPException(401, "invalid or expired Rex session", headers={"WWW-Authenticate": "Bearer"})
        key = self._key(token)
        try:
            store = self.store_provider()
            record = await store.get_json(key)
        except Exception as exc:
            raise HTTPException(503, "Rex session store unavailable") from exc
        now = self.now()
        valid = isinstance(record, dict)
        if valid:
            expires = record.get("expires_at")
            valid = type(record.get("version")) is int and record["version"] == 2
            valid = valid and record.get("username") == binding.username and record.get("base") == binding.base
            credential_tag = record.get("credential_tag")
            valid = valid and isinstance(credential_tag, str) and bool(re.fullmatch(r"[0-9a-f]{64}", credential_tag))
            valid = valid and hmac.compare_digest(credential_tag, self._credential_tag(token, binding))
            try:
                valid = valid and type(expires) in (int, float) and math.isfinite(expires) and expires > now
            except OverflowError:
                valid = False
        if not valid:
            raise HTTPException(401, "invalid or expired Rex session", headers={"WWW-Authenticate": "Bearer"})
        if renew_ttl_sec is not None and expires - now <= renew_ttl_sec / 2:
            renewed = {**record, "expires_at": now + renew_ttl_sec}
            try:
                await store.set_json(key, renewed, ttl_sec=renew_ttl_sec)
            except Exception as exc:
                raise HTTPException(503, "Rex session store unavailable") from exc
        return binding
