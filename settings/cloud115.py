from __future__ import annotations

import json
from typing import Optional

from pydantic import Field, field_validator

from core.exceptions.base import ValidationError


class Cloud115Settings:
    """115 share/offline related settings."""

    SHARE115_USE_SHARED_HTTP_CLIENT: bool = True
    SHARE115_DEFAULT_HOST: str = "115.com"
    # Plan-3: keep 115 API stable under load. Recommended 2~4.
    SHARE115_GLOBAL_MAX_CONCURRENCY: int = Field(default=4, ge=1, le=32)
    SHARE115_MIN_INTERVAL_MS: int = Field(default=0, ge=0, le=2000)
    SHARE115_BFS_BATCH_SIZE: int = Field(default=4, ge=1, le=10)
    SHARE115_LOG_SAMPLES: bool = False
    SHARE115_RESOLVE_PERSIST_TTL_SEC: int = Field(default=86400, ge=0, le=604800)
    SHARE115_EPISODE_EARLY_STOP_MIN_VIDEOS: int = Field(default=8, ge=0, le=50)
    CLOUD115_COOKIE: Optional[str] = None
    CLOUD115_OPEN_ACCESS_TOKEN: Optional[str] = None
    CLOUD115_OPEN_REFRESH_TOKEN: Optional[str] = None
    CLOUD115_QR_APP: str = "alipaymini"
    CLOUD115_HEALTHCHECK_ENABLED: bool = True
    CLOUD115_HEALTHCHECK_INTERVAL_SEC: int = Field(default=21600, ge=60, le=86400)
    CLOUD115_HEALTHCHECK_TIMEOUT_SEC: float = Field(default=6.0, ge=1.0, le=30.0)
    CLOUD115_HEALTHCHECK_FAIL_THRESHOLD: int = Field(default=2, ge=1, le=10)
    CLOUD115_HEALTHCHECK_NOTIFY_COOLDOWN_SEC: int = Field(default=7200, ge=0, le=86400)
    CLOUD115_API_TIMEOUT_SEC: float = Field(default=30.0, ge=1.0, le=120.0)
    CLOUD115_OFFLINE_FLOW_TIMEOUT: float = Field(default=30.0, ge=1.0, le=600.0)
    CLOUD115_DIR_MODE: str = "default"
    CLOUD115_TARGET_WP_PATH_ID: Optional[str] = None
    CLOUD115_TARGET_WP_PATH_NAME: Optional[str] = None
    CLOUD115_DIR_CID: Optional[str] = None
    CLOUD115_DUP_MODE: str = ""
    CLOUD115_DUP_WINDOW_MINUTES: int = Field(default=10, ge=0)
    CLOUD115_DUP_PERSISTENT: bool = False
    CLOUD115_POLL_ON_SUBMIT: bool = True
    NETDISK_RAPID_ENABLED: bool = True
    NETDISK_RAPID_OPENLIST_BASE_URL: Optional[str] = None
    NETDISK_RAPID_OPENLIST_TOKEN: Optional[str] = None
    NETDISK_RAPID_ALLOW_HYBRID_HASH: bool = False
    NETDISK_RAPID_HYBRID_MAX_BYTES: int = Field(default=0, ge=0)
    NETDISK_RAPID_UPLOAD_FALLBACK_ENABLED: bool = False
    NETDISK_RAPID_UPLOAD_FALLBACK_MAX_BYTES: int = Field(default=0, ge=0)
    NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS: list[str] = Field(default_factory=list)
    NETDISK_RAPID_BATCH_MAX_CONCURRENCY: int = Field(default=2, ge=1, le=8)
    NETDISK_RAPID_TEMP_RESOURCE_TTL_SECONDS: int = Field(default=3600, ge=60)
    NETDISK_RAPID_CLEANUP_INTERVAL_SECONDS: int = Field(default=300, ge=1, le=86400)
    NETDISK_RAPID_CLEANUP_BATCH_SIZE: int = Field(default=20, ge=1, le=500)

    @field_validator("CLOUD115_DIR_MODE")
    @classmethod
    def _validate_cloud115_dir_mode(cls, v: str) -> str:
        raw = (v or "").strip().lower()
        if raw in ("default", "auto"):
            return "default"
        if raw in ("custom", "manual"):
            return "custom"
        raise ValidationError("CLOUD115_DIR_MODE 仅支持 default/custom")

    @field_validator("NETDISK_RAPID_OPENLIST_BASE_URL", mode="before")
    @classmethod
    def _normalize_netdisk_rapid_openlist_base_url(cls, value: Optional[str]) -> Optional[str]:
        text = str(value or "").strip().rstrip("/")
        if not text:
            return None
        if not (text.startswith("http://") or text.startswith("https://")):
            raise ValidationError("NETDISK_RAPID_OPENLIST_BASE_URL 必须是 http(s) URL")
        return text

    @field_validator("NETDISK_RAPID_OPENLIST_TOKEN", mode="before")
    @classmethod
    def _normalize_netdisk_rapid_openlist_token(cls, value: Optional[str]) -> Optional[str]:
        text = str(value or "").strip()
        return text or None

    @field_validator("CLOUD115_OPEN_ACCESS_TOKEN", "CLOUD115_OPEN_REFRESH_TOKEN", mode="before")
    @classmethod
    def _normalize_cloud115_open_tokens(cls, value: Optional[str]) -> Optional[str]:
        text = str(value or "").strip()
        return text or None

    @field_validator("NETDISK_RAPID_DYNAMIC_OPENLIST_PROVIDERS", mode="before")
    @classmethod
    def _normalize_netdisk_rapid_dynamic_providers(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                try:
                    parsed = json.loads(text)
                    raw_items = parsed if isinstance(parsed, list) else [parsed]
                except json.JSONDecodeError:
                    raw_items = text.replace("\n", ",").replace(";", ",").split(",")
            else:
                raw_items = text.replace("\n", ",").replace(";", ",").split(",")
        elif isinstance(value, (list, tuple, set)):
            raw_items = list(value)
        else:
            raw_items = [value]
        providers: list[str] = []
        for item in raw_items:
            provider = str(item or "").strip()
            if provider and provider not in providers:
                providers.append(provider)
        return providers


__all__ = ["Cloud115Settings"]
