from __future__ import annotations

import asyncio
import hmac
from dataclasses import dataclass

from core.admin_auth import (
    admin_session_version_from_record,
    dummy_hash_like,
    generate_random_password,
    hash_password,
    is_legacy_hash,
    is_supported_hash,
    load_admin_credentials,
    load_admin_record,
    save_admin_credentials,
    verify_password,
)
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger_adapter, get_trace_id
from core.logging.best_effort import best_effort_log
from ports.settings_provider import get_settings

logger = get_biz_logger_adapter("emby_notifier.services.admin_auth")


@dataclass
class AdminLoginResult:
    ok: bool
    must_change_password: bool = False
    session_version: str = ""


@dataclass
class AdminPasswordResetResult:
    new_password: str
    session_version: str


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
        if not is_supported_hash(stored_hash):
            # 认不出的哈希永远校验不过：是凭据文件坏了，不能当成密码错（否则会锁住来源 IP）
            raise ConfigurationError(f"admin credentials file has an unrecognized password_hash: {settings.ADMIN_PASSWORD_FILE}")
        rec = await asyncio.to_thread(load_admin_record, settings=settings) or {}
        must_change_password = bool(rec.get("must_change_password", False))

        # 用户名错也对同样代价的假哈希跑一遍校验：耗时区分不出「用户名错」和「密码错」
        username_ok = hmac.compare_digest(username.encode("utf-8"), str(settings.ADMIN_USERNAME or "").encode("utf-8"))
        password_ok = verify_password(password, stored_hash if username_ok else dummy_hash_like(stored_hash))
        if not (username_ok and password_ok):
            logger.warn("⚠️ 管理员登录失败：用户名或密码不正确，已拒绝登录。建议确认账号信息后重试。", 用户名=username, trace_id=get_trace_id())
            return AdminLoginResult(ok=False)

        session_version = admin_session_version_from_record(rec)

        # Auto-upgrade legacy hashes on successful login; also backfill
        # session_version for credential records created by older builds.
        try:
            if is_legacy_hash(stored_hash) or not session_version:
                password_hash = hash_password(password) if is_legacy_hash(stored_hash) else stored_hash
                session_version = await asyncio.to_thread(
                    save_admin_credentials,
                    settings.ADMIN_USERNAME,
                    password_hash,
                    settings=settings,
                    must_change_password=must_change_password,
                )
        except (OSError, RuntimeError, ValueError) as e:
            best_effort_log(
                logger,
                "⚠️ 管理员密码哈希升级已跳过：写入新哈希失败，但本次登录不受影响。建议检查凭据文件写权限。",
                component="admin_auth",
            )
            if not session_version:
                raise RuntimeError("admin session version backfill failed") from e

        if not session_version:
            raise RuntimeError("admin session version unavailable")

        logger.ok("✅ 管理员登录成功：身份验证通过，已建立会话。无需操作。", 用户名=username, trace_id=get_trace_id())
        return AdminLoginResult(
            ok=True,
            must_change_password=bool(must_change_password),
            session_version=session_version,
        )

    async def reset_password(self) -> AdminPasswordResetResult:
        settings = get_settings()
        new_password = generate_random_password(8)
        password_hash = hash_password(new_password)
        session_version = await asyncio.to_thread(
            save_admin_credentials,
            settings.ADMIN_USERNAME,
            password_hash,
            settings=settings,
            must_change_password=True,
        )
        logger.warn("⚠️ 管理员已触发重置密码：将生成新密码（不会写入日志）。建议立即复制新密码并尽快修改为自定义密码。", trace_id=get_trace_id())
        return AdminPasswordResetResult(new_password=new_password, session_version=session_version)

    async def change_password(
        self,
        *,
        new_password: str,
        current_password: str = "",
        allow_skip_current: bool = False,
    ) -> str:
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
        session_version = await asyncio.to_thread(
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
            best_effort_log(logger, "⚠️ 清理初始化密码标记失败：不会影响登录，但可能导致页面仍提示初始化状态。建议检查文件权限后重试。", component="admin_auth")
        return session_version

    async def session_probe(self, current_flag: bool) -> bool:
        # prefer persisted record
        try:
            s = get_settings()
            rec = await asyncio.to_thread(load_admin_record, settings=s) or {}
            return bool(rec.get("must_change_password", False))
        except Exception:
            best_effort_log(logger, "⚠️ 读取管理员状态失败：将回退使用当前会话标志（不影响使用）。建议检查配置存储可读性。", component="admin_auth")
            return bool(current_flag)


def get_admin_auth_usecase() -> AdminAuthUsecase:
    return AdminAuthUsecase()
