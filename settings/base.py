from __future__ import annotations

from core.exceptions.base import ValidationError

import json
import logging
from core.logging import get_biz_logger
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, get_origin

from pydantic import AnyHttpUrl, AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from core.storage import load_env_file
from core.runtime_env import get_env_path
from core.version import get_version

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
    EMBY_WAIT_FOR_IMAGE_ENABLED: bool = True
    EMBY_WAIT_FOR_IMAGE_MAX_WAIT: int = 15      # 最多等待秒数
    EMBY_WAIT_FOR_IMAGE_INTERVAL: int = 3       # 每次回查之间的间隔（秒）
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
    FORWARD_BRIDGE_ENABLED: bool = True
    ENABLE_SEASON_FILTER: bool = False
    FORWARD_BRIDGE_TOKEN: Optional[str] = None
    FORWARD_BRIDGE_ALLOW_NO_TOKEN: Optional[str] = None
    FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY: bool = False
    FORWARD_BRIDGE_TOKEN_TTL: int = 29 * 86400       # 默认 29 天（MediaHelp token 通常 30 天）
    FORWARD_BRIDGE_SUB_CACHE_TTL: int = 600        # 订阅缓存 TTL（秒）
    FORWARD_BRIDGE_DEBUG: bool = False

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        """Customise settings sources.

        Scheme A:
          ENV > .env (optional) > DEFAULT

        We deliberately avoid writing dotenv values back to os.environ.
        To keep backward compatibility, list-typed fields accept:
          - JSON arrays: ["a","b"]
          - comma-separated: a,b
        from both ENV and .env.
        """

        list_keys = set()
        for name, field in getattr(settings_cls, 'model_fields', {}).items():
            try:
                if get_origin(field.annotation) in (list, List):
                    list_keys.add(name)
            except Exception:
                biz.detail("解析字段类型失败", field=name, exc_info=True)
                continue


        safe_int_keys = {"ADMIN_PBKDF2_ITERATIONS"}

        def _iter_env_keys(field_name: str, field) -> list[str]:
            """Return possible env/.env keys for a field (supports pydantic validation_alias)."""
            keys: list[str] = [field_name]
            va = getattr(field, "validation_alias", None)
            try:
                if isinstance(va, AliasChoices):
                    for c in (getattr(va, "choices", []) or []):
                        if isinstance(c, str) and c not in keys:
                            keys.append(c)
                elif isinstance(va, str):
                    if va and va not in keys:
                        keys.append(va)
            except Exception:
                biz.detail("解析字段别名失败", field=field_name, exc_info=True)
                pass
            return keys


        def _parse_list_value(raw: str):
            s = (raw or '').strip()
            if not s:
                return []
            if s.startswith('[') or s.startswith('{'):
                try:
                    v = json.loads(s)
                    if isinstance(v, list):
                        return v
                except Exception:
                    biz.detail("解析 JSON 列表失败", raw=s[:50], exc_info=True)
                    pass
            return [x.strip() for x in s.split(',') if x.strip()]

        def _env_source():
            data = {}
            fields = getattr(settings_cls, 'model_fields', {}) or {}
            for field_name, field in fields.items():
                used_key = None
                raw_v = None
                for key in _iter_env_keys(field_name, field):
                    if key in os.environ:
                        used_key = key
                        raw_v = os.environ.get(key)
                        break
                if used_key is None:
                    continue

                v = raw_v
                if field_name in list_keys and isinstance(v, str):
                    data[field_name] = _parse_list_value(v)
                elif field_name in safe_int_keys and isinstance(v, str):
                    try:
                        data[field_name] = int(v.strip())
                    except Exception:
                        biz.detail("解析整数配置失败", field=field_name, exc_info=True)
                        continue
                else:
                    data[field_name] = v
            return data

        def _dotenv_source():
            env_path = str(get_env_path())
            base = load_env_file(Path(env_path)) or {}
            out = {}
            fields = getattr(settings_cls, 'model_fields', {}) or {}
            for field_name, field in fields.items():
                used_key = None
                raw_v = None
                for key in _iter_env_keys(field_name, field):
                    if key in base:
                        used_key = key
                        raw_v = base.get(key)
                        break
                if used_key is None:
                    continue

                v = raw_v
                if field_name in list_keys and isinstance(v, str):
                    out[field_name] = _parse_list_value(v)
                elif field_name in safe_int_keys and isinstance(v, str):
                    try:
                        out[field_name] = int(v.strip())
                    except Exception:
                        biz.detail("解析 .env 整数配置失败", field=field_name, exc_info=True)
                        continue
                else:
                    out[field_name] = v
            return out

        # Precedence: init > ENV > .env > secrets > defaults
        return (init_settings, _env_source, _dotenv_source, file_secret_settings)
    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="forbid",
        # Ensure runtime hot-reload via setattr() is validated.
        validate_assignment=True,
    )


    

    @field_validator("ADMIN_PBKDF2_ITERATIONS")
    @classmethod
    def _clamp_admin_iters(cls, v: int) -> int:
        try:
            iv = int(v)
        except Exception:
            biz.detail("解析 ADMIN_PBKDF2_ITERATIONS 失败", exc_info=True)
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


    @field_validator("WEBHOOK_ALLOWED_IPS", mode="before")
    @classmethod
    def _split_ips(cls, v):
        if not v:
            return []
        if isinstance(v, str):
            return [x.strip() for x in v.split(",") if x.strip()]
        return v




    @property
    def is_telegram_configured(self) -> bool:
        return bool(self.TG_BOT_TOKEN and self.TG_CHAT_ID)


    def validate_required(self) -> None:
        """Validate required settings at runtime.

        This runs after pydantic parsing. Keep it side-effect free and fail-fast.
        """
        errors: list[str] = []

        tg_token = str(getattr(self, "TG_BOT_TOKEN", "") or "").strip()
        tg_chat = str(getattr(self, "TG_CHAT_ID", "") or "").strip()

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
                biz.warning(
                    "⚠️ Telegram 机器人功能已启用但未配置 TG_BOT_TOKEN：入站/任务相关功能将被跳过",
                    TG_JOB_ENABLED=tg_job_enabled,
                    TG_BOT_INBOUND_ENABLED=tg_inbound_enabled,
                )
            except Exception:
                biz.detail("记录 TG 配置警告失败", exc_info=True)
                pass

        # Webhook mode requires explicit URL + secret
        try:
            mode = str(getattr(self, "TG_BOT_MODE", "polling") or "polling").strip().lower()
        except Exception:
            biz.detail("获取 TG_BOT_MODE 失败", exc_info=True)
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
            TG_BOT_DB_PATH=self.TG_BOT_DB_PATH,
        )


__all__ = ["BaseSettingsCore", "StorageSettingsView"]
