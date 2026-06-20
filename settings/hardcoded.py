"""Hardcoded config unification (timeouts / retries / urls / db / caches).

Problem
-------
Historically these values were accessed via ad-hoc `os.environ.get(...)` and
manual parsing. That bypasses pydantic-settings, breaks `.env` semantics, and
creates split-brain precedence.

Solution
--------
Define all keys as Settings fields (mixins). pydantic-settings then becomes
the single source of truth for:
  - ENV + .env loading (scheme A: ENV > .env > DEFAULT)
  - typing + validation

Important behavior preserved:
  - invalid values do **not** crash startup; they log a business warning and
    fall back to defaults.
"""

from __future__ import annotations

import math
import urllib.parse
from typing import Any, cast

from pydantic import Field, field_validator

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


def _model_field_default(cls: type[Any], name: str, fallback: Any) -> Any:
    """Best-effort read of pydantic field defaults for mixin classes.

    These settings mixins are combined into a concrete BaseSettings subclass at
    runtime, so pyright cannot prove the synthetic ``model_fields`` attribute is
    present on the mixin class object. Runtime still provides it via pydantic.
    """

    try:
        model_fields = cast(Any, cls).model_fields
        field_info = model_fields.get(name)
        if field_info is None:
            return fallback
        default = getattr(field_info, "default", fallback)
        return fallback if default is None else default
    except Exception:
        return fallback


def _is_valid_url(url: str) -> bool:
    if not url:
        return False
    try:
        r = urllib.parse.urlparse(url)
        return r.scheme in ("http", "https") and bool(r.netloc)
    except Exception:
        biz.warn_once(
            "⚠️ 已忽略异常并继续执行：_is_valid_url 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。",
            key="ignored:_is_valid_url",
            site="_is_valid_url",
            exc_info=True,
        )
        return False


class TimeoutSettings:
    # Default values (matching original hardcoded values in codebase)
    TIMEOUT_HTTP_DEFAULT: float = Field(default=10.0, gt=0)
    TIMEOUT_HTTP_SHORT: float = Field(default=5.0, gt=0)
    TIMEOUT_HTTP_LONG: float = Field(default=30.0, gt=0)
    TIMEOUT_DB_CONNECT: float = Field(default=30.0, gt=0)
    TIMEOUT_DB_BUSY: float = Field(default=5.0, gt=0)
    TIMEOUT_TASK_DEFAULT: float = Field(default=30.0, gt=0)
    TIMEOUT_TASK_LONG: float = Field(default=120.0, gt=0)
    TIMEOUT_TASK_SHORT: float = Field(default=10.0, gt=0)
    TIMEOUT_TG_API: float = Field(default=12.0, gt=0)
    TIMEOUT_TMDB_API: float = Field(default=8.0, gt=0)
    TIMEOUT_CLOUD115_API: float = Field(default=15.0, gt=0)
    TIMEOUT_MH_API: float = Field(default=15.0, gt=0)

    @field_validator(
        "TIMEOUT_HTTP_DEFAULT",
        "TIMEOUT_HTTP_SHORT",
        "TIMEOUT_HTTP_LONG",
        "TIMEOUT_DB_CONNECT",
        "TIMEOUT_DB_BUSY",
        "TIMEOUT_TASK_DEFAULT",
        "TIMEOUT_TASK_LONG",
        "TIMEOUT_TASK_SHORT",
        "TIMEOUT_TG_API",
        "TIMEOUT_TMDB_API",
        "TIMEOUT_CLOUD115_API",
        "TIMEOUT_MH_API",
        mode="before",
    )
    @classmethod
    def _parse_timeout(cls, v: Any, info):
        name = str(getattr(info, "field_name", "") or "")
        default = float(_model_field_default(cls, name, 10.0))

        if v is None:
            return default
        if isinstance(v, (int, float)):
            fv = float(v)
            if fv > 0 and math.isfinite(fv):
                return fv
            biz.warn(
                "⚠️ 超时配置无效（必须为正有限数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=str(v),
            )
            return default
        raw = str(v).strip()
        if not raw:
            return default
        try:
            fv = float(raw)
            if fv > 0 and math.isfinite(fv):
                return fv
            biz.warn(
                "⚠️ 超时配置无效（必须为正有限数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default
        except ValueError:
            biz.warn(
                "⚠️ 超时配置无效（非数字），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 环境变量=name, 无效值=raw
            )
            return default


class CacheSettings:
    # TTL
    CACHE_TTL_SHORT: int = Field(default=60, gt=0)
    CACHE_TTL_MEDIUM: int = Field(default=600, gt=0)
    CACHE_TTL_LONG: int = Field(default=3600, gt=0)
    CACHE_TTL_PERSISTENT: int = Field(default=86400, gt=0)

    # Size
    CACHE_SIZE_SMALL: int = Field(default=200, gt=0)
    CACHE_SIZE_MEDIUM: int = Field(default=1000, gt=0)
    CACHE_SIZE_LARGE: int = Field(default=5000, gt=0)

    @field_validator(
        "CACHE_TTL_SHORT",
        "CACHE_TTL_MEDIUM",
        "CACHE_TTL_LONG",
        "CACHE_TTL_PERSISTENT",
        "CACHE_SIZE_SMALL",
        "CACHE_SIZE_MEDIUM",
        "CACHE_SIZE_LARGE",
        mode="before",
    )
    @classmethod
    def _parse_positive_int(cls, v: Any, info):
        name = str(getattr(info, "field_name", "") or "")
        default = int(_model_field_default(cls, name, 1))

        if v is None:
            return default
        if isinstance(v, bool):
            # bool is int subclass; avoid treating True/False as 1/0
            return default
        if isinstance(v, int):
            if v > 0:
                return int(v)
            biz.warn(
                "⚠️ 缓存配置无效（必须为正数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=str(v),
            )
            return default
        raw = str(v).strip()
        if not raw:
            return default
        try:
            iv = int(raw)
            if iv > 0:
                return iv
            biz.warn(
                "⚠️ 缓存配置无效（必须为正数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default
        except ValueError:
            biz.warn(
                "⚠️ 缓存配置无效（非整数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 环境变量=name, 无效值=raw
            )
            return default


class RetrySettings:
    # HTTP default
    RETRY_HTTP_DEFAULT_MAX: int = Field(default=3, ge=0)
    RETRY_HTTP_DEFAULT_BACKOFF_BASE: float = Field(default=1.0, ge=0)
    RETRY_HTTP_DEFAULT_BACKOFF_MAX: float = Field(default=30.0, ge=0)

    # HTTP critical
    RETRY_HTTP_CRITICAL_MAX: int = Field(default=5, ge=0)
    RETRY_HTTP_CRITICAL_BACKOFF_BASE: float = Field(default=1.0, ge=0)
    RETRY_HTTP_CRITICAL_BACKOFF_MAX: float = Field(default=60.0, ge=0)

    # DB
    RETRY_DB_DEFAULT_MAX: int = Field(default=3, ge=0)
    RETRY_DB_DEFAULT_BACKOFF_BASE: float = Field(default=0.1, ge=0)
    RETRY_DB_DEFAULT_BACKOFF_MAX: float = Field(default=5.0, ge=0)

    # TG
    RETRY_TG_API_MAX: int = Field(default=3, ge=0)
    RETRY_TG_API_BACKOFF_BASE: float = Field(default=0.6, ge=0)
    RETRY_TG_API_BACKOFF_MAX: float = Field(default=10.0, ge=0)

    # External
    RETRY_EXTERNAL_MAX: int = Field(default=3, ge=0)
    RETRY_EXTERNAL_BACKOFF_BASE: float = Field(default=1.0, ge=0)
    RETRY_EXTERNAL_BACKOFF_MAX: float = Field(default=30.0, ge=0)

    @field_validator(
        "RETRY_HTTP_DEFAULT_MAX",
        "RETRY_HTTP_CRITICAL_MAX",
        "RETRY_DB_DEFAULT_MAX",
        "RETRY_TG_API_MAX",
        "RETRY_EXTERNAL_MAX",
        mode="before",
    )
    @classmethod
    def _parse_nonneg_int(cls, v: Any, info):
        name = str(getattr(info, "field_name", "") or "")
        default = int(_model_field_default(cls, name, 0))

        if v is None:
            return default
        if isinstance(v, bool):
            return default
        if isinstance(v, int):
            if v >= 0:
                return int(v)
            biz.warn(
                "⚠️ 重试次数配置无效（必须非负），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=str(v),
            )
            return default
        raw = str(v).strip()
        if not raw:
            return default
        try:
            iv = int(raw)
            if iv >= 0:
                return iv
            biz.warn(
                "⚠️ 重试次数配置无效（必须非负），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default
        except ValueError:
            biz.warn(
                "⚠️ 重试次数配置无效（非整数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default

    @field_validator(
        "RETRY_HTTP_DEFAULT_BACKOFF_BASE",
        "RETRY_HTTP_DEFAULT_BACKOFF_MAX",
        "RETRY_HTTP_CRITICAL_BACKOFF_BASE",
        "RETRY_HTTP_CRITICAL_BACKOFF_MAX",
        "RETRY_DB_DEFAULT_BACKOFF_BASE",
        "RETRY_DB_DEFAULT_BACKOFF_MAX",
        "RETRY_TG_API_BACKOFF_BASE",
        "RETRY_TG_API_BACKOFF_MAX",
        "RETRY_EXTERNAL_BACKOFF_BASE",
        "RETRY_EXTERNAL_BACKOFF_MAX",
        mode="before",
    )
    @classmethod
    def _parse_nonneg_float(cls, v: Any, info):
        name = str(getattr(info, "field_name", "") or "")
        default = float(_model_field_default(cls, name, 0.0))

        if v is None:
            return default
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            fv = float(v)
            if fv >= 0 and math.isfinite(fv):
                return fv
            biz.warn(
                "⚠️ 退避配置无效（必须非负有限数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=str(v),
            )
            return default
        raw = str(v).strip()
        if not raw:
            return default
        try:
            fv = float(raw)
            if fv >= 0 and math.isfinite(fv):
                return fv
            biz.warn(
                "⚠️ 退避配置无效（必须非负有限数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default
        except ValueError:
            biz.warn(
                "⚠️ 退避配置无效（非数字），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 环境变量=name, 无效值=raw
            )
            return default


class UrlSettings:
    URL_TELEGRAM_API: str = "https://api.telegram.org"
    URL_TMDB_API: str = "https://api.themoviedb.org/3"
    URL_TMDB_IMAGE: str = "https://image.tmdb.org/t/p"
    URL_TMDB_WEB: str = "https://www.themoviedb.org"
    URL_CLOUD115_WEB: str = "https://115.com"
    URL_CLOUD115_WEBAPI: str = "https://webapi.115.com"
    URL_CLOUD115_QRCODE: str = "https://qrcodeapi.115.com"
    URL_CLOUD115_PASSPORT: str = "https://passportapi.115.com"
    URL_CLOUD115_LIXIAN: str = "https://lixian.115.com"
    URL_CLOUD115_SHARE: str = "https://115.com/s"
    URL_CLOUD115_REFERER: str = "https://115.com/"
    URL_DOUBAN_SEARCH: str = "https://www.douban.com/search"
    URL_IMDB_TITLE: str = "https://www.imdb.com/title"

    @field_validator(
        "URL_TELEGRAM_API",
        "URL_TMDB_API",
        "URL_TMDB_IMAGE",
        "URL_TMDB_WEB",
        "URL_CLOUD115_WEB",
        "URL_CLOUD115_WEBAPI",
        "URL_CLOUD115_QRCODE",
        "URL_CLOUD115_PASSPORT",
        "URL_CLOUD115_LIXIAN",
        "URL_CLOUD115_SHARE",
        "URL_CLOUD115_REFERER",
        "URL_DOUBAN_SEARCH",
        "URL_IMDB_TITLE",
        mode="before",
    )
    @classmethod
    def _parse_url(cls, v: Any, info):
        name = str(getattr(info, "field_name", "") or "")
        default = str(_model_field_default(cls, name, "") or "")

        if v is None:
            return default.rstrip("/")
        raw = str(v).strip()
        if not raw:
            return default.rstrip("/")
        if _is_valid_url(raw):
            return raw.rstrip("/")
        biz.warn("⚠️ URL 配置无效，使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 环境变量=name, 无效值=raw)
        return default.rstrip("/")


class DatabaseSettings:
    DB_CONNECT_TIMEOUT: int = Field(default=30, ge=0)
    DB_BUSY_TIMEOUT: int = Field(default=5000, ge=0)
    DB_RETRY_COUNT: int = Field(default=3, ge=0)
    DB_WAL_MODE: bool = True
    DB_CHECK_SAME_THREAD: bool = False

    @field_validator("DB_CONNECT_TIMEOUT", "DB_BUSY_TIMEOUT", "DB_RETRY_COUNT", mode="before")
    @classmethod
    def _parse_nonneg_db_int(cls, v: Any, info):
        name = str(getattr(info, "field_name", "") or "")
        default = int(_model_field_default(cls, name, 0))

        if v is None:
            return default
        if isinstance(v, bool):
            return default
        if isinstance(v, int):
            if v >= 0:
                return int(v)
            biz.warn(
                "⚠️ 数据库配置无效（必须非负），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=str(v),
            )
            return default
        raw = str(v).strip()
        if not raw:
            return default
        try:
            iv = int(raw)
            if iv >= 0:
                return iv
            biz.warn(
                "⚠️ 数据库配置无效（必须非负），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default
        except ValueError:
            biz.warn(
                "⚠️ 数据库配置无效（非整数），使用默认值：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                环境变量=name,
                无效值=raw,
            )
            return default

    @field_validator("DB_WAL_MODE", "DB_CHECK_SAME_THREAD", mode="before")
    @classmethod
    def _parse_db_bool(cls, v: Any, info):
        # Preserve legacy semantics: only a small set of truthy values map to True.
        if isinstance(v, bool):
            return v
        if v is None:
            field_name = str(getattr(info, "field_name", "") or "")
            return bool(_model_field_default(cls, field_name, False))
        raw = str(v).strip().lower()
        return raw in ("1", "true", "yes", "on")
