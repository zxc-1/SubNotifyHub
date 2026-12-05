"""Validate local administrator credentials for native bridge clients.

Failed attempts share the limiter of the Forward / Rex test logins that go to MediaHelp (forward_bridge.login_guard):
one window per source IP, honouring trusted proxies, and each attempt is recorded before the password is checked.
"""

import asyncio
from collections.abc import Callable

from fastapi import HTTPException

from application.usecases.subscription_entrypoints import get_native_subscription_backend
from core.admin_auth import admin_session_version_from_record, load_admin_record
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.login_rate_limit import MAX_FAILURES, WINDOW_SEC
from domain.media_workflows.errors import MediaWorkflowError
from ports.settings_provider import get_settings
from services.admin_auth import get_admin_auth_usecase

from .login_guard import get_login_guard

biz = get_biz_logger(__name__)


class NativeBridgeAuth:
    def __init__(
        self,
        *,
        usecase_provider: Callable = get_admin_auth_usecase,
        settings_provider: Callable = get_settings,
        load_record: Callable = load_admin_record,
        backend_provider: Callable = get_native_subscription_backend,
    ) -> None:
        self._usecase = usecase_provider
        self._settings = settings_provider
        self._load_record = load_record
        self._backend = backend_provider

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

    async def login(self, username: str, password: str, *, source_ip: str = "unknown", client_name: str = "转发桥") -> dict:
        """source_ip is the limiter key: forward_bridge.login_guard.client_key(request), trusted-proxy aware."""
        username = username.strip()
        if not username or not password.strip() or len(username) > 256 or len(password) > 1024:
            raise HTTPException(422, "username and password are required")
        guard = get_login_guard()
        if retry := guard.retry_after(source_ip):
            raise HTTPException(429, "too many failed login attempts", headers={"Retry-After": str(retry)})
        # 先记一次失败再校验：检查和占位之间没有 await，同一来源并发的请求最多 MAX_FAILURES 个真的去校验密码
        stamp = guard.record_failure(source_ip)
        try:
            result = await self._usecase().login(username, password)
        except (ConfigurationError, OSError, ValueError, RuntimeError):
            guard.release(source_ip, stamp)
            raise HTTPException(503, "native bridge credentials unavailable") from None
        if not result.ok:
            _warn_if_locked(source_ip, client_name)
            raise HTTPException(401, "invalid credentials")
        # 密码对了：这次不算失败；后面因为要改初始密码、凭据刚好变了被拒，也不怪提交的人
        guard.release(source_ip, stamp)
        if result.must_change_password:
            raise HTTPException(403, "change the initial administrator password before bridge login")
        binding = await asyncio.to_thread(self.current_binding)
        if binding["username"] != username or binding["session_version"] != result.session_version:
            raise HTTPException(401, "administrator credentials changed")
        guard.reset(source_ip)
        return binding


def _warn_if_locked(key: str, client_name: str) -> None:
    retry = get_login_guard().retry_after(key)
    if not retry:
        return
    biz.warn(
        f"⚠️ {client_name} 原生登录已暂停：同一来源 IP {int(WINDOW_SEC // 60)} 分钟内管理员密码错了 {MAX_FAILURES} 次，"
        f"之后 {retry} 秒内的登录都会返回 429，不再校验密码。建议：确认是否有人在猜管理员密码；服务在反向代理后面时，"
        "在配置页 Webhook 面板打开「部署在反向代理后面」并填写「可信代理 IP」（WEBHOOK_TRUSTED_PROXY_IPS），否则所有请求都按代理的 IP 计数。",
        来源IP=key,
        retry_after=retry,
    )


native_bridge_auth = NativeBridgeAuth()
