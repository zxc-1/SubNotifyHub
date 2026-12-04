from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from pydantic import AnyHttpUrl, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.data_paths import resolve_file_with_data_fallback
from core.env_secrets import open_env_values
from core.exceptions.base import ValidationError
from core.logging import get_biz_logger
from core.version import get_version

biz = get_biz_logger(__name__)


@dataclass(frozen=True)
class StorageSettingsView:
    KV_STORE_BACKEND: str
    BLOB_STORE_DIR: str
    TG_BOT_DB_PATH: str


class BaseSettingsCore(BaseSettings):
    """Core / cross-domain settings."""

    APP_NAME: str = "SubNotifyHub"
    APP_VERSION: str = Field(default_factory=get_version)
    LOG_LEVEL: str = "INFO"
    KV_STORE_BACKEND: str = "sqlite"
    BLOB_STORE_DIR: str = "/data/blob_store"
    CRAWLER_IMPORT_TMP_DIR: str = ""
    NSFW_IMPORT_MAX_BYTES: int = Field(default=1024 * 1024 * 1024, ge=1)
    APP_ROLE: str = "all"
    CONFIG_STRICT: bool = True
    CONFIG_SCHEMA_VERSION: int = 1
    PLUGINS: str = "notifier.plugins.builtin_notifiers"
    PLUGINS_STRICT: bool | None = None
    TEMPLATE_RENDERER: str = "zh_cn"
    KV_CACHE_MAX_BYTES: int = Field(default=256 * 1024, ge=8 * 1024, le=2 * 1024 * 1024)
    KV_CACHE_VACUUM: bool = False
    DEADLETTER_RETENTION_DAYS: int = Field(default=14, ge=-1, le=3650)
    DEADLETTER_MAX_FILES: int = Field(default=200, ge=-1, le=50000)
    EMBY_BASE_URL: Optional[AnyHttpUrl] = None
    EMBY_API_KEY: Optional[str] = None
    EMBY_COVER_PROBE_IMAGES_ENABLED: bool = True
    COVERS_FAST_PROBE_ENABLED: bool = True
    COVERS_FAST_PROBE_BUDGET_MS: int = 350
    EMBY_WAIT_FOR_IMAGE_ENABLED: bool = True
    EMBY_WAIT_FOR_IMAGE_MAX_WAIT: int = 15
    EMBY_WAIT_FOR_IMAGE_INTERVAL: int = 3
    MEDIAINFO_WAIT_ENABLED: bool = True
    MEDIAINFO_TIMEOUT: int = 30
    MEDIAINFO_INTERVAL: float = 1.0
    DEDUP_TTL_SECONDS: int = 600
    DEDUP_MAX_SIZE: int = 5000
    DEDUP_PERSISTENT: bool = False
    MEDIAHELP_BASE: Optional[AnyHttpUrl] = None
    MEDIAHELP_TOKEN: Optional[str] = None
    MEDIAHELP_LOGIN_USERNAME: Optional[str] = None
    MEDIAHELP_LOGIN_PASSWORD: Optional[str] = None

    HDHIVE_USERNAME: Optional[str] = None
    HDHIVE_PASSWORD: Optional[str] = None
    HDHIVE_ACCOUNTS: Optional[str] = None
    HDHIVE_TOKEN_COOKIE_NAME: str = "token"
    HDHIVE_LOGIN_DISCOVERY_ENABLED: bool = True
    HDHIVE_LOGIN_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_LOGIN_DISCOVERY_TTL_SEC: int = 30 * 86400
    HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED: bool = True
    HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_RESOURCE_UNLOCK_DISCOVERY_TTL_SEC: int = 30 * 86400
    HDHIVE_RESOURCE_URL_DISCOVERY_ENABLED: bool = True
    HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_RESOURCE_URL_DISCOVERY_TTL_SEC: int = 30 * 86400
    HDHIVE_ENCRYPT_DISCOVERY_ENABLED: bool = True
    HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_ENCRYPT_DISCOVERY_TTL_SEC: int = 30 * 86400
    HDHIVE_DECRYPT_DISCOVERY_ENABLED: bool = True
    HDHIVE_DECRYPT_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_DECRYPT_DISCOVERY_TTL_SEC: int = 30 * 86400
    HDHIVE_CHECKIN_ENABLED: bool = False
    HDHIVE_CHECKIN_SCHEDULE_MODE: str = "random"
    HDHIVE_CHECKIN_RANDOM_WINDOW_START: str = "08:00"
    HDHIVE_CHECKIN_RANDOM_WINDOW_END: str = "22:00"
    HDHIVE_CHECKIN_CRON: str = "5 9 * * *"
    HDHIVE_CHECKIN_ARGS_JSON: Optional[str] = None
    HDHIVE_CHECKIN_DISCOVERY_ENABLED: bool = True
    HDHIVE_CHECKIN_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_CHECKIN_DISCOVERY_TTL_SEC: int = 30 * 86400
    FORWARD_BRIDGE_ENABLED: bool = True
    ENABLE_SEASON_FILTER: bool = False
    # WebSocket 实时推送总开关：关闭后不注册 /ws 端点、不启动分发服务、不 emit 事件，
    # 前端自动降级到轮询。作为零 DB 变更的一键回滚开关。
    WEBSOCKET_ENABLED: bool = True
    FORWARD_BRIDGE_TOKEN: Optional[str] = None
    FORWARD_BRIDGE_ALLOW_NO_TOKEN: Optional[str] = None
    FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY: bool = False
    FORWARD_BRIDGE_TOKEN_TTL: int = 29 * 86400
    FORWARD_BRIDGE_SUB_CACHE_TTL: int = 600
    FORWARD_BRIDGE_DEBUG: bool = False
    REX_SESSION_TTL_DAYS: int = Field(default=30, ge=1, le=365)
    REX_SESSION_AUTO_RENEW: bool = True

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        validate_assignment=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _open_sealed_env_values(cls, data: Any) -> Any:
        """.env 里加密的账号密码解成明文；解不开的去掉，回到默认值（按没配置处理）。"""
        if not isinstance(data, dict):
            return data
        return open_env_values(data, keep_unreadable=False)

    @field_validator("REX_SESSION_TTL_DAYS", mode="before")
    @classmethod
    def _validate_rex_session_ttl_days(cls, value):
        if type(value) is int or isinstance(value, str) and value.strip().isascii() and value.strip().isdigit():
            return value
        raise ValueError("REX_SESSION_TTL_DAYS must be an integer between 1 and 365")

    @field_validator("BLOB_STORE_DIR", mode="before")
    @classmethod
    def _normalize_blob_store_dir(cls, v: str) -> str:
        configured = str(v or "/data/blob_store").strip() or "/data/blob_store"
        resolved, _used_fallback = resolve_file_with_data_fallback(configured, fallback_name="blob_store", managed_prefix="/data", is_dir=True)
        return str(resolved)

    @field_validator("LOG_LEVEL")
    @classmethod
    def _normalize_log_level(cls, v: str) -> str:
        return str(v or "").strip().upper()

    @field_validator("EMBY_BASE_URL", "MEDIAHELP_BASE", mode="before")
    @classmethod
    def _normalize_http_urls(cls, v):
        if v is None:
            return None
        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return None
            if "://" not in raw:
                raw = "http://" + raw
            return raw
        return v

    @property
    def is_telegram_configured(self) -> bool:
        tg_token = str(getattr(self, "TG_BOT_TOKEN", "") or "").strip()
        tg_chat_id = str(getattr(self, "TG_CHAT_ID", "") or "").strip()
        return bool(tg_token and tg_chat_id)

    def validate_required(self) -> None:
        """Validate required settings at runtime."""
        errors: list[str] = []

        tg_token = str(getattr(self, "TG_BOT_TOKEN", "") or "").strip()
        str(getattr(self, "TG_CHAT_ID", "") or "").strip()

        tg_job_enabled = bool(getattr(self, "TG_JOB_ENABLED", False))
        tg_inbound_enabled = bool(getattr(self, "TG_BOT_INBOUND_ENABLED", False))
        notifier_dry = bool(getattr(self, "NOTIFIER_DRY_RUN", False))

        if (not notifier_dry) and (tg_job_enabled or tg_inbound_enabled) and not tg_token:
            try:
                biz.warn(
                    "⚠️ Telegram 机器人功能已启用但未配置 Token：相关功能将在运行时跳过，请设置 TG_BOT_TOKEN。",
                    TG_JOB_ENABLED=tg_job_enabled,
                    TG_BOT_INBOUND_ENABLED=tg_inbound_enabled,
                )
            except Exception as e:
                biz.warn_once("记录 TG 配置警告失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

        try:
            mode = str(getattr(self, "TG_BOT_MODE", "polling") or "polling").strip().lower()
        except Exception as e:
            biz.warn_once("获取 TG_BOT_MODE 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            mode = "polling"
        if tg_inbound_enabled and mode == "webhook" and tg_token:
            url = str(getattr(self, "TG_BOT_WEBHOOK_URL", "") or "").strip()
            secret = str(getattr(self, "TG_BOT_WEBHOOK_SECRET", "") or "").strip()
            if not url:
                errors.append("TG_BOT_WEBHOOK_URL is required when TG_BOT_MODE=webhook and TG_BOT_INBOUND_ENABLED=1")
            if not secret:
                errors.append("TG_BOT_WEBHOOK_SECRET is required when TG_BOT_MODE=webhook and TG_BOT_INBOUND_ENABLED=1")

        if errors:
            raise ValidationError("Config validation failed:\n- " + "\n- ".join(errors))

    def storage_view(self) -> "StorageSettingsView":
        """Convenience grouped access for storage/backends."""

        return StorageSettingsView(
            KV_STORE_BACKEND=self.KV_STORE_BACKEND,
            BLOB_STORE_DIR=self.BLOB_STORE_DIR,
            TG_BOT_DB_PATH=str(getattr(self, "TG_BOT_DB_PATH", "") or ""),
        )


__all__ = ["BaseSettingsCore", "StorageSettingsView"]
