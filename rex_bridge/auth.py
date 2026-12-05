from __future__ import annotations

import asyncio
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

from application.usecases.subscription_entrypoints import native_selected
from core.loop_local import loop_local
from core.storage.blob_store import AsyncKVStore, AsyncMemoryKVStore, AsyncSQLiteKVStore
from forward_bridge.auth_state import get_mediahelp_state
from forward_bridge.config import get_mediahelp_base
from ports.stores import get_kv_store_async
from settings.runtime import get_settings

_BACKEND_KEY = "rex:session-backend:v1"


@dataclass(frozen=True)
class RexBinding:
    username: str
    base: str
    password: str = field(default="", repr=False)
    backend: str = "mediahelp"
    session_version: str = field(default="", repr=False)


def current_binding() -> RexBinding:
    if native_selected():
        from forward_bridge.native_auth import native_bridge_auth

        record = native_bridge_auth.current_binding()
        return RexBinding(record["username"], record["backend_instance_id"], backend="native", session_version=record["session_version"])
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
        self._selection: tuple[str, int] | None = None

    async def _backend_record(self, store: AsyncKVStore) -> tuple[str, int] | None:
        record = await store.get_json(_BACKEND_KEY)
        if record is None:
            if self._selection is not None and self._selection[1] > 0:
                raise ValueError("Missing Rex session generation")
            return None
        if not isinstance(record, dict) or record.get("backend") not in ("mediahelp", "native"):
            raise ValueError("Invalid Rex session backend")
        generation = record.get("generation")
        if type(generation) is not int or generation < 1:
            raise ValueError("Invalid Rex session generation")
        return record["backend"], generation

    async def select_backend(self, backend: str) -> None:
        """Only a trusted process selection can advance the persistent generation."""
        async with loop_local("rex:select_session_backend", asyncio.Lock):
            if self._selection is not None and self._selection[0] == backend:
                return
            try:
                store = self.store_provider()
                # Existing MediaHelp v2 sessions keep their original keys until the first cutover.
                selected, generation = await self._backend_record(store) or ("mediahelp", 0)
                if selected != backend:
                    generation += 1
                    await store.set_json(_BACKEND_KEY, {"backend": backend, "generation": generation})
            except Exception as exc:
                raise HTTPException(503, "Rex session store unavailable") from exc
            self._selection = (backend, generation)

    async def _key(self, store: AsyncKVStore, token: str, backend: str) -> str | None:
        namespace = "rex:session:native:v1:" if backend == "native" else "rex:session:v1:"
        selection = await self._backend_record(store)
        if selection is not None:
            if selection[0] != backend:
                return None
            namespace += f"{selection[1]}:"
        return namespace + hashlib.sha256(token.encode()).hexdigest()

    @staticmethod
    def _credential_tag(token: str, binding: RexBinding) -> str:
        # A stored record alone must not expose a guessable password hash.
        credential = binding.session_version if binding.backend == "native" else binding.password
        return hmac.new(token.encode(), credential.encode(), hashlib.sha256).hexdigest()

    async def issue(self, binding: RexBinding, *, ttl_sec: int) -> str:
        if type(ttl_sec) is not int or not 0 < ttl_sec <= 365 * 86400:
            raise HTTPException(503, "invalid Rex session TTL")
        token = secrets.token_urlsafe(32)
        record = {
            "version": 1 if binding.backend == "native" else 2,
            "username": binding.username,
            "base": binding.base,
            "expires_at": self.now() + ttl_sec,
            "credential_tag": self._credential_tag(token, binding),
        }
        try:
            store = self.store_provider()
            key = await self._key(store, token, binding.backend)
            if key is None:
                raise ValueError("Rex backend changed during login")
            await store.set_json(key, record, ttl_sec=ttl_sec)
        except Exception as exc:
            raise HTTPException(503, "Rex session store unavailable") from exc
        return token

    async def authenticate(self, token: str, binding: RexBinding, *, renew_ttl_sec: int | None = None) -> RexBinding:
        if renew_ttl_sec is not None and (type(renew_ttl_sec) is not int or not 0 < renew_ttl_sec <= 365 * 86400):
            raise HTTPException(503, "invalid Rex session renewal TTL")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise HTTPException(401, "invalid or expired Rex session", headers={"WWW-Authenticate": "Bearer"})
        try:
            store = self.store_provider()
            key = await self._key(store, token, binding.backend)
            record = await store.get_json(key) if key is not None else None
        except Exception as exc:
            raise HTTPException(503, "Rex session store unavailable") from exc
        now = self.now()
        valid = isinstance(record, dict)
        if valid:
            expires = record.get("expires_at")
            version = 1 if binding.backend == "native" else 2
            valid = type(record.get("version")) is int and record["version"] == version
            valid = valid and record.get("username") == binding.username and record.get("base") == binding.base
            credential_tag = record.get("credential_tag")
            valid = valid and isinstance(credential_tag, str) and bool(re.fullmatch(r"[0-9a-f]{64}", credential_tag))
            valid = valid and hmac.compare_digest(credential_tag, self._credential_tag(token, binding))
            try:
                valid = valid and type(expires) in (int, float) and math.isfinite(expires) and expires > now
            except OverflowError:
                valid = False
        if key is None or not valid:
            raise HTTPException(401, "invalid or expired Rex session", headers={"WWW-Authenticate": "Bearer"})
        if renew_ttl_sec is not None and expires - now <= renew_ttl_sec / 2:
            renewed = {**record, "expires_at": now + renew_ttl_sec}
            try:
                await store.set_json(key, renewed, ttl_sec=renew_ttl_sec)
            except Exception as exc:
                raise HTTPException(503, "Rex session store unavailable") from exc
        return binding
