from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from core.logging import get_biz_logger_adapter, get_trace_id
from core.logging.best_effort import best_effort_log
from ports.settings_provider import get_settings

from core.admin_auth import (
    generate_random_password,
    hash_password,
    is_legacy_hash,
    load_admin_credentials,
    load_admin_record,
    save_admin_credentials,
    verify_password,
)

logger = get_biz_logger_adapter("emby_notifier.services.admin_auth")


@dataclass
class AdminLoginResult:
    ok: bool
    must_change_password: bool = False


class AdminAuthUsecase:
    async def login(self, username: str, password: str) -> AdminLoginResult:
        username = (username or "").strip()
        password = (password or "").strip()
        if not username or not password:
            raise ValueError("username and password required")

        settings = get_settings()
        creds = await asyncio.to_thread(load_admin_credentials, settings)
        if not creds:
            raise RuntimeError("admin credentials not initialized")

        _stored_username, stored_hash = creds
        rec = await asyncio.to_thread(load_admin_record, settings=settings) or {}
        must_change_password = bool(rec.get("must_change_password", False))

        if username != settings.ADMIN_USERNAME or not verify_password(password, stored_hash):
            logger.warning("管理员登录失败：用户名=%s trace_id=%s", username, get_trace_id())
            return AdminLoginResult(ok=False)

        # Auto-upgrade legacy hashes on successful login.
        try:
            if is_legacy_hash(stored_hash):
                new_hash = hash_password(password)
                await asyncio.to_thread(
                    save_admin_credentials,
                    settings.ADMIN_USERNAME,
                    new_hash,
                    settings=settings,
                    must_change_password=must_change_password,
                )
        except (OSError, RuntimeError, ValueError):
            best_effort_log(
                logger,
                "admin_auth: legacy hash upgrade failed (ignored)",
                component="admin_auth",
            )

        return AdminLoginResult(ok=True, must_change_password=bool(must_change_password))

    async def reset_password(self) -> str:
        settings = get_settings()
        new_password = generate_random_password(8)
        password_hash = hash_password(new_password)
        await asyncio.to_thread(
            save_admin_credentials,
            settings.ADMIN_USERNAME,
            password_hash,
            settings=settings,
            must_change_password=True,
        )
        logger.warning("管理员请求重置密码 trace_id=%s（新密码不会写入日志）", get_trace_id())
        return new_password

    async def change_password(
        self,
        *,
        new_password: str,
        current_password: str = "",
        allow_skip_current: bool = False,
    ) -> None:
        new_password = (new_password or "").strip()
        current_password = (current_password or "").strip()

        if len(new_password) < 8:
            raise ValueError("NEW_PASSWORD_TOO_SHORT")

        settings = get_settings()
        creds = await asyncio.to_thread(load_admin_credentials, settings)
        if not creds:
            raise RuntimeError("admin credentials not initialized")

        _stored_username, stored_hash = creds

        if (not allow_skip_current) and (not current_password):
            raise ValueError("CURRENT_PASSWORD_REQUIRED")

        if current_password and (not verify_password(current_password, stored_hash)):
            raise PermissionError("CURRENT_PASSWORD_INVALID")

        password_hash = hash_password(new_password)
        await asyncio.to_thread(
            save_admin_credentials,
            settings.ADMIN_USERNAME,
            password_hash,
            settings=settings,
            must_change_password=False,
        )

        # Best-effort: remove init-password marker.
        try:
            from core.runtime_env import get_admin_init_password_path

            p = get_admin_init_password_path()
            if p.exists():
                p.unlink(missing_ok=True)  # py3.11+
        except Exception:
            best_effort_log(logger, "admin_auth: remove init password marker failed", component="admin_auth")

    async def session_probe(self, current_flag: bool) -> bool:
        # prefer persisted record
        try:
            s = get_settings()
            rec = await asyncio.to_thread(load_admin_record, settings=s) or {}
            return bool(rec.get("must_change_password", False))
        except Exception:
            best_effort_log(logger, "admin_auth: load admin record failed (ignored)", component="admin_auth")
            return bool(current_flag)


def get_admin_auth_usecase() -> AdminAuthUsecase:
    return AdminAuthUsecase()
