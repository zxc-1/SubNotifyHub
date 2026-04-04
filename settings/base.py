from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional

from pydantic import AnyHttpUrl, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.exceptions.base import ValidationError
from core.logging import get_biz_logger
from core.version import get_version

from .parsers import parse_env_str_list

biz = get_biz_logger(__name__)


@dataclass(frozen=True)
class StorageSettingsView:
    KV_STORE_BACKEND: str
    BLOB_STORE_DIR: str
    TG_BOT_DB_PATH: str


class BaseSettingsCore(BaseSettings):
    """Core / cross-domain settings.

    Parsing rules (env + .env + secrets) live here.
    Domain-specific settings live in dedicated mixins.
    """

    APP_NAME: str = "SubNotifyHub"
    APP_VERSION: str = Field(default_factory=get_version)
    LOG_LEVEL: str = "INFO"
    KV_STORE_BACKEND: str = "sqlite"
    BLOB_STORE_DIR: str = "/data/blob_store"
    APP_ROLE: str = "all"
    CONFIG_STRICT: bool = True
    CONFIG_SCHEMA_VERSION: int = 1
    PLUGINS: str = "notifier.plugins.builtin_notifiers"
    PLUGINS_STRICT: bool | None = None
    # P2: template renderer key (registry-based). Built-in: zh_cn
    TEMPLATE_RENDERER: str = "zh_cn"
    KV_CACHE_MAX_BYTES: int = Field(default=256 * 1024, ge=8 * 1024, le=2 * 1024 * 1024)
    KV_CACHE_VACUUM: bool = False
    DEADLETTER_RETENTION_DAYS: int = Field(default=14, ge=-1, le=3650)
    DEADLETTER_MAX_FILES: int = Field(default=200, ge=-1, le=50000)
    EMBY_BASE_URL: Optional[AnyHttpUrl] = None
    EMBY_API_KEY: Optional[str] = None
    # When Emby webhook payload misses BackdropImageTags, probe the "Images" list API
    # to discover Backdrop tag/index quickly (before entering the wait window).
    EMBY_COVER_PROBE_IMAGES_ENABLED: bool = True
    # Cover fast-probe (horizontal-first) settings: keep the notify pipeline fast while
    # still preferring fanart when it can be discovered quickly.
    COVERS_FAST_PROBE_ENABLED: bool = True
    COVERS_FAST_PROBE_BUDGET_MS: int = 350
    EMBY_WAIT_FOR_IMAGE_ENABLED: bool = True
    EMBY_WAIT_FOR_IMAGE_MAX_WAIT: int = 15  # 最多等待秒数
    EMBY_WAIT_FOR_IMAGE_INTERVAL: int = 3  # 每次回查之间的间隔（秒）
    MEDIAINFO_WAIT_ENABLED: bool = True  # 是否轮询等待 mediainfo JSON（默认等待；若路径不存在会跳过，避免无意义超时）
    MEDIAINFO_TIMEOUT: int = 30
    MEDIAINFO_INTERVAL: float = 1.0
    WEBHOOK_SECRET: Optional[str] = None
    WEBHOOK_ALLOWED_IPS: List[str] = Field(default_factory=list)
    WEBHOOK_TRUST_PROXY_HEADERS: bool = False
    WEBHOOK_TRUSTED_PROXY_IPS: List[str] = Field(default_factory=list)
    ADULT_FORCE_LIBRARIES: List[str] = Field(default_factory=list)
    ADULT_IGNORE_LIBRARIES: List[str] = Field(default_factory=list)
    ADULT_FORCE_PATH_PREFIXES: List[str] = Field(default_factory=list)
    ADULT_IGNORE_PATH_PREFIXES: List[str] = Field(default_factory=list)
    ADULT_DETAIL_BASE_URL: Optional[AnyHttpUrl] = None
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD_FILE: str = "/data/emby_notifier_admin.json"
    ADMIN_SESSION_SECRET: Optional[str] = None
    ADMIN_SESSION_COOKIE_NAME: str = "emby_admin_session"
    ADMIN_SESSION_MAX_AGE_SEC: int = 7 * 24 * 3600
    # Default OFF: many deployments access the admin UI via plain HTTP (LAN / IP).
    # If you are exposing the service publicly, strongly recommended to enable HTTPS
    # and set ADMIN_SESSION_HTTPS_ONLY=true.
    ADMIN_SESSION_HTTPS_ONLY: bool = False
    ADMIN_SESSION_SAMESITE: str = "lax"  # lax / strict / none
    ADMIN_PBKDF2_ITERATIONS: int = 210000
    DEDUP_TTL_SECONDS: int = 600
    DEDUP_MAX_SIZE: int = 5000
    DEDUP_PERSISTENT: bool = False  # persist dedup keys into sqlite kv_cache (multi-process safe)
    MEDIAHELP_BASE: Optional[AnyHttpUrl] = None
    MEDIAHELP_TOKEN: Optional[str] = None
    MEDIAHELP_LOGIN_USERNAME: Optional[str] = None
    MEDIAHELP_LOGIN_PASSWORD: Optional[str] = None

    # HDHive
    HDHIVE_USERNAME: Optional[str] = None
    HDHIVE_PASSWORD: Optional[str] = None
    # Multi-account: JSON list, e.g. [{"username":"a","password":"b"}, ...]
    HDHIVE_ACCOUNTS: Optional[str] = None

    # Login server-action discovery (recommended ON to survive HDHive deploys)
    HDHIVE_LOGIN_DISCOVERY_ENABLED: bool = True
    # Force a specific login actionId (40-hex) if discovery has issues
    HDHIVE_LOGIN_ACTION_ID_OVERRIDE: Optional[str] = None
    # Cache TTL for discovered login actionId (seconds)
    HDHIVE_LOGIN_DISCOVERY_TTL_SEC: int = 30 * 86400

    # Resource page unlock (Server Action) discovery (recommended ON to survive HDHive deploys)
    HDHIVE_RESOURCE_UNLOCK_DISCOVERY_ENABLED: bool = True
    # Force a specific resource unlock actionId if discovery has issues
    HDHIVE_RESOURCE_UNLOCK_ACTION_ID_OVERRIDE: Optional[str] = None
    # Cache TTL for discovered resource unlock actionId (seconds)
    HDHIVE_RESOURCE_UNLOCK_DISCOVERY_TTL_SEC: int = 30 * 86400

    # Resource page "get url" (Server Action) discovery for free/already-unlocked resources.
    # This flow is used by get_resource_url(do_unlock=False) and SHOULD NOT deduct points.
    HDHIVE_RESOURCE_URL_DISCOVERY_ENABLED: bool = True
    HDHIVE_RESOURCE_URL_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_RESOURCE_URL_DISCOVERY_TTL_SEC: int = 30 * 86400

    # Legacy Go API encrypt/decrypt server-action discovery (recommended ON)
    HDHIVE_ENCRYPT_DISCOVERY_ENABLED: bool = True
    HDHIVE_ENCRYPT_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_ENCRYPT_DISCOVERY_TTL_SEC: int = 30 * 86400
    HDHIVE_DECRYPT_DISCOVERY_ENABLED: bool = True
    HDHIVE_DECRYPT_ACTION_ID_OVERRIDE: Optional[str] = None
    HDHIVE_DECRYPT_DISCOVERY_TTL_SEC: int = 30 * 86400

    # Daily check-in (worker service)
    HDHIVE_CHECKIN_ENABLED: bool = False

    # Check-in schedule mode: random / cron
    # - random: pick a random time within a daily window
    # - cron: fixed schedule via 5-field cron expression
    HDHIVE_CHECKIN_SCHEDULE_MODE: str = "random"

    # Random schedule window (HH:MM, local time). Only used when mode=random.
    HDHIVE_CHECKIN_RANDOM_WINDOW_START: str = "08:00"
    HDHIVE_CHECKIN_RANDOM_WINDOW_END: str = "22:00"

    # 5-field cron (minute hour dom month dow). Only used when mode=cron.
    # Default: 09:05 every day.
    HDHIVE_CHECKIN_CRON: str = "5 9 * * *"
    # Optional override for server-action args JSON (抓包默认是 [false])
    HDHIVE_CHECKIN_ARGS_JSON: Optional[str] = None
    # Best-effort discovery of check-in actionId (recommended ON)
    HDHIVE_CHECKIN_DISCOVERY_ENABLED: bool = True
    # Force a specific actionId (40-hex) if discovery has issues
    HDHIVE_CHECKIN_ACTION_ID_OVERRIDE: Optional[str] = None
    # Cache TTL for discovered actionId (seconds)
    HDHIVE_CHECKIN_DISCOVERY_TTL_SEC: int = 30 * 86400
    FORWARD_BRIDGE_ENABLED: bool = True
    ENABLE_SEASON_FILTER: bool = False
    FORWARD_BRIDGE_TOKEN: Optional[str] = None
    FORWARD_BRIDGE_ALLOW_NO_TOKEN: Optional[str] = None
    FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY: bool = False
    FORWARD_BRIDGE_TOKEN_TTL: int = 29 * 86400  # 默认 29 天（MediaHelp token 通常 30 天）
    FORWARD_BRIDGE_SUB_CACHE_TTL: int = 600  # 订阅缓存 TTL（秒）
    FORWARD_BRIDGE_DEBUG: bool = False

    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        # Ensure runtime hot-reload via setattr() is validated.
        validate_assignment=True,
    )

    @field_validator("ADMIN_PBKDF2_ITERATIONS")
    @classmethod
    def _clamp_admin_iters(cls, v: int) -> int:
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

    @field_validator("LOG_LEVEL")
    @classmethod
    def _normalize_log_level(cls, v: str) -> str:
        return v.upper()

    @field_validator("EMBY_BASE_URL", "MEDIAHELP_BASE", "ADULT_DETAIL_BASE_URL", mode="before")
    @classmethod
    def _normalize_http_urls(cls, v):
        """兼容用户在 UI/.env 里填写 `ip:port` / `host:port` 不带协议的情况。

        例如：154.12.28.250:8096  -> http://154.12.28.250:8096

        这样可以避免 pydantic AnyHttpUrl 因缺少 scheme 而直接抛错导致 500。
        """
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

    @field_validator(
        "WEBHOOK_ALLOWED_IPS",
        "WEBHOOK_TRUSTED_PROXY_IPS",
        "ADULT_FORCE_LIBRARIES",
        "ADULT_IGNORE_LIBRARIES",
        "ADULT_FORCE_PATH_PREFIXES",
        "ADULT_IGNORE_PATH_PREFIXES",
        mode="before",
    )
    @classmethod
    def _parse_list_str_fields(cls, v: Any, info):
        # Canonical: JSON array (e.g. ["a","b"]).
        # UI/API should normalize user input; settings layer is strict.
        return parse_env_str_list(v, field=str(getattr(info, "field_name", "") or ""))

    @property
    def is_telegram_configured(self) -> bool:
        tg_token = str(getattr(self, "TG_BOT_TOKEN", "") or "").strip()
        tg_chat_id = str(getattr(self, "TG_CHAT_ID", "") or "").strip()
        return bool(tg_token and tg_chat_id)

    def validate_required(self) -> None:
        """Validate required settings at runtime.

        This runs after pydantic parsing. Keep it side-effect free and fail-fast.
        """
        errors: list[str] = []

        tg_token = str(getattr(self, "TG_BOT_TOKEN", "") or "").strip()
        str(getattr(self, "TG_CHAT_ID", "") or "").strip()

        tg_job_enabled = bool(getattr(self, "TG_JOB_ENABLED", False))
        tg_inbound_enabled = bool(getattr(self, "TG_BOT_INBOUND_ENABLED", False))
        notifier_dry = bool(getattr(self, "NOTIFIER_DRY_RUN", False))

        # NOTE:
        # Do NOT fail-fast on missing TG_BOT_TOKEN / TG_CHAT_ID.
        # Telegram notifier already degrades gracefully (logs and returns), and
        # many users run the Web UI or other notifier channels without Telegram.
        #
        # If TG bot features are enabled but token is missing, we log a warning
        # and let the app start. Code paths that actually require TG will handle
        # missing token at execution time.
        if (not notifier_dry) and (tg_job_enabled or tg_inbound_enabled) and not tg_token:
            try:
                biz.warn(
                    "⚠️ Telegram 机器人功能已启用但未配置 Token：相关功能将在运行时跳过，请设置 TG_BOT_TOKEN。",
                    TG_JOB_ENABLED=tg_job_enabled,
                    TG_BOT_INBOUND_ENABLED=tg_inbound_enabled,
                )
            except Exception as e:
                biz.warn_once("记录 TG 配置警告失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
                pass

        # Webhook mode requires explicit URL + secret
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
