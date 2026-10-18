from __future__ import annotations

import hashlib
import math
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from core.storage.blob_store import AsyncKVStore, AsyncMemoryKVStore, AsyncSQLiteKVStore
from forward_bridge.auth_state import get_mediahelp_state
from forward_bridge.config import get_mediahelp_base, get_mediahelp_token_ttl
from ports.stores import get_kv_store_async
from settings.runtime import get_settings


@dataclass(frozen=True)
class RexBinding:
    username: str
    base: str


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
    return RexBinding(username, base)


def active_username() -> str:
    return str(get_mediahelp_state().login_username or "").strip()


def session_ttl() -> int:
    ttl = get_mediahelp_token_ttl()
    if ttl <= 0:
        raise HTTPException(503, "Rex session TTL must be positive")
    return min(86400, ttl)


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

    async def issue(self, binding: RexBinding, *, ttl_sec: int) -> str:
        if type(ttl_sec) is not int or not 0 < ttl_sec <= 86400:
            raise HTTPException(503, "invalid Rex session TTL")
        token = secrets.token_urlsafe(32)
        record = {"version": 1, "username": binding.username, "base": binding.base, "expires_at": self.now() + ttl_sec}
        try:
            await self.store_provider().set_json(self._key(token), record, ttl_sec=ttl_sec)
        except Exception as exc:
            raise HTTPException(503, "Rex session store unavailable") from exc
        return token

    async def authenticate(self, token: str, binding: RexBinding) -> RexBinding:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise HTTPException(401, "invalid or expired Rex session", headers={"WWW-Authenticate": "Bearer"})
        try:
            record = await self.store_provider().get_json(self._key(token))
        except Exception as exc:
            raise HTTPException(503, "Rex session store unavailable") from exc
        valid = isinstance(record, dict)
        if valid:
            expires = record.get("expires_at")
            valid = type(record.get("version")) is int and record["version"] == 1
            valid = valid and record.get("username") == binding.username and record.get("base") == binding.base
            try:
                valid = valid and type(expires) in (int, float) and math.isfinite(expires) and expires > self.now()
            except OverflowError:
                valid = False
        if not valid:
            raise HTTPException(401, "invalid or expired Rex session", headers={"WWW-Authenticate": "Bearer"})
        return binding
