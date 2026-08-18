# -*- coding: utf-8 -*-
"""Dedup 配置提供器。

集中承载运行时配置读取，避免 API / factory / bootstrap 直接揉 settings 细节。
"""

from __future__ import annotations

import hashlib
import os
from typing import Optional

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)


class DedupConfigProvider:
    """集中读取 Dedup 运行时配置。"""

    def get_cloud115_cookie(self) -> Optional[str]:
        """读取 115 Cookie。"""
        try:
            from settings.runtime import get_settings

            settings = get_settings()
            cookie = str(getattr(settings, "CLOUD115_COOKIE", "") or "").strip()
            return cookie if cookie else None
        except Exception as exc:
            logger.warn(
                "⚠️ 读取 115 Cookie 失败：无法从运行时配置获取 CLOUD115_COOKIE，将跳过 115 客户端初始化。建议检查配置加载与 settings/runtime。",
                错误=type(exc).__name__,
            )
            return None

    def get_cloud115_account_identity(self) -> str:
        """Return a non-secret identity bound to the active 115 credential.

        The cookie itself must never enter catalog rows or logs.  A short hash
        lets scanner and resolver agree on the credential snapshot while still
        invalidating ownership evidence after an account switch.
        """

        explicit = str(
            os.getenv("DEDUP_ACCOUNT_IDENTITY") or os.getenv("DEDUP_CLOUD115_ACCOUNT_IDENTITY") or os.getenv("CLOUD115_ACCOUNT_IDENTITY") or ""
        ).strip()
        if explicit:
            return explicit
        cookie = self.get_cloud115_cookie()
        if not cookie:
            return ""
        digest = hashlib.sha256(cookie.encode("utf-8")).hexdigest()[:20]
        return f"cookie:{digest}"

    def get_emby_config(self) -> tuple[str, str]:
        """读取 Emby 配置。"""
        try:
            from settings.runtime import get_settings

            settings = get_settings()
            base_url = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip()
            api_key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
            return base_url, api_key
        except Exception as exc:
            logger.warn(
                "⚠️ 读取 Emby 配置失败：无法从运行时配置获取 EMBY_BASE_URL/EMBY_API_KEY，将跳过 Emby 相关功能。建议检查配置加载与权限。",
                错误=type(exc).__name__,
            )
            return "", ""


_DEFAULT_PROVIDER = DedupConfigProvider()


def get_config_provider() -> DedupConfigProvider:
    """返回默认配置提供器。"""
    return _DEFAULT_PROVIDER
