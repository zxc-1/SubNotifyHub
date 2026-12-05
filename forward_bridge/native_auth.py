"""Validate local administrator credentials for native bridge clients."""

import asyncio
import math
from collections import deque
from collections.abc import Callable
from time import monotonic

from fastapi import HTTPException

from application.usecases.subscription_entrypoints import get_native_subscription_backend
from core.admin_auth import admin_session_version_from_record, load_admin_record
from core.exceptions.base import ConfigurationError
from domain.media_workflows.errors import MediaWorkflowError
from ports.settings_provider import get_settings
from services.admin_auth import get_admin_auth_usecase

_WINDOW_SECONDS = 300
_MAX_FAILURES = 10
_MAX_KEYS = 2048


class NativeBridgeAuth:
    def __init__(
        self,
        *,
        usecase_provider: Callable = get_admin_auth_usecase,
        settings_provider: Callable = get_settings,
        load_record: Callable = load_admin_record,
        backend_provider: Callable = get_native_subscription_backend,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        self._usecase = usecase_provider
        self._settings = settings_provider
        self._load_record = load_record
        self._backend = backend_provider
        self._clock = clock
        self._lock = asyncio.Lock()
        self._failed: dict[tuple[str, str], deque[float]] = {}

    def current_binding(self) -> dict:
        try:
            backend_id = self._backend().backend_instance_id
            settings = self._settings()
            credentials = self._load_record(settings=settings)
        except (ConfigurationError, MediaWorkflowError, OSError, RuntimeError, ValueError):
            raise HTTPException(503, "native bridge credentials unavailable") from None
        username = getattr(settings, "ADMIN_USERNAME", "")
        version = admin_session_version_from_record(credentials)
        if not credentials or not username or credentials.get("username") != username or not version:
            raise HTTPException(503, "native bridge credentials unavailable")
        if credentials.get("must_change_password"):
            raise HTTPException(403, "change the initial administrator password before bridge login")
        return {"username": username, "session_version": version, "backend_instance_id": backend_id}

    def _attempts(self, key: tuple[str, str], now: float) -> deque[float]:
        for pair, observed in list(self._failed.items()):
            while observed and observed[0] + _WINDOW_SECONDS <= now:
                observed.popleft()
            if not observed:
                del self._failed[pair]
        attempts = self._failed.get(key)
        if attempts is None:
            if len(self._failed) >= _MAX_KEYS:
                raise HTTPException(429, "bridge login rate limited", headers={"Retry-After": str(_WINDOW_SECONDS)})
            return deque()
        if len(attempts) >= _MAX_FAILURES:
            retry_after = max(1, math.ceil(attempts[0] + _WINDOW_SECONDS - now))
            raise HTTPException(429, "bridge login rate limited", headers={"Retry-After": str(retry_after)})
        return attempts

    async def login(self, username: str, password: str, *, source_ip: str = "unknown") -> dict:
        username = username.strip()
        if not username or not password.strip() or len(username) > 256 or len(password) > 1024:
            raise HTTPException(422, "username and password are required")
        key = source_ip, username.casefold()
        async with self._lock:
            attempts = self._attempts(key, self._clock())
            try:
                result = await self._usecase().login(username, password)
            except (ConfigurationError, OSError, ValueError, RuntimeError):
                raise HTTPException(503, "native bridge credentials unavailable") from None
            if not result.ok:
                attempts.append(self._clock())
                self._failed[key] = attempts
                raise HTTPException(401, "invalid credentials")
            if result.must_change_password:
                raise HTTPException(403, "change the initial administrator password before bridge login")
            binding = await asyncio.to_thread(self.current_binding)
            if binding["username"] != username or binding["session_version"] != result.session_version:
                raise HTTPException(401, "administrator credentials changed")
            self._failed.pop(key, None)
            return binding


native_bridge_auth = NativeBridgeAuth()
