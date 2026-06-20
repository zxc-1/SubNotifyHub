from __future__ import annotations

from typing import Any, Optional

from pydantic import field_validator

from core.data_paths import resolve_file_with_data_fallback
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


class AdminSettings:
    """Admin/session/password settings."""

    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD_FILE: str = "/data/emby_notifier_admin.json"
    ADMIN_SESSION_SECRET: Optional[str] = None
    ADMIN_SESSION_COOKIE_NAME: str = "emby_admin_session"
    ADMIN_SESSION_MAX_AGE_SEC: int = 7 * 24 * 3600
    ADMIN_SESSION_HTTPS_ONLY: bool = False
    ADMIN_SESSION_SAMESITE: str = "lax"
    ADMIN_PBKDF2_ITERATIONS: int = 210000

    @field_validator("ADMIN_PASSWORD_FILE", mode="before")
    @classmethod
    def _normalize_admin_password_file(cls, v: str) -> str:
        configured = str(v or "/data/emby_notifier_admin.json").strip() or "/data/emby_notifier_admin.json"
        resolved, _used_fallback = resolve_file_with_data_fallback(configured, fallback_name="emby_notifier_admin.json")
        return str(resolved)

    @field_validator("ADMIN_PBKDF2_ITERATIONS", mode="before")
    @classmethod
    def _clamp_admin_iters(cls, v: Any) -> int:
        try:
            iv = int(v)
        except Exception as e:
            biz.warn_once("解析 ADMIN_PBKDF2_ITERATIONS 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            iv = 210000
        iv = max(100_000, iv)
        iv = min(2_000_000, iv)
        return iv

    @field_validator("ADMIN_SESSION_SAMESITE")
    @classmethod
    def _validate_admin_samesite(cls, v: str) -> str:
        raw = str(v or "lax").strip().lower()
        if raw in ("lax", "strict", "none"):
            return raw
        return "lax"


__all__ = ["AdminSettings"]
