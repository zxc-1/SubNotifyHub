from __future__ import annotations

from typing import Any, List, Optional

from pydantic import AnyHttpUrl, Field, field_validator

from .parsers import parse_env_str_list


class WebhookSettings:
    """Webhook security and adult-detail settings."""

    WEBHOOK_SECRET: Optional[str] = None
    # /metrics* 的 Bearer token；不设置时这些接口一律 403。
    METRICS_TOKEN: Optional[str] = None
    WEBHOOK_ALLOWED_IPS: List[str] = Field(default_factory=list)
    WEBHOOK_TRUST_PROXY_HEADERS: bool = False
    WEBHOOK_TRUSTED_PROXY_IPS: List[str] = Field(default_factory=list)
    ADULT_FORCE_LIBRARIES: List[str] = Field(default_factory=list)
    ADULT_IGNORE_LIBRARIES: List[str] = Field(default_factory=list)
    ADULT_FORCE_PATH_PREFIXES: List[str] = Field(default_factory=list)
    ADULT_IGNORE_PATH_PREFIXES: List[str] = Field(default_factory=list)
    ADULT_DETAIL_BASE_URL: Optional[AnyHttpUrl] = None

    @field_validator("ADULT_DETAIL_BASE_URL", mode="before")
    @classmethod
    def _normalize_adult_detail_url(cls, v):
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
    def _parse_webhook_list_str_fields(cls, v: Any, info):
        return parse_env_str_list(v, field=str(getattr(info, "field_name", "") or ""))


__all__ = ["WebhookSettings"]
