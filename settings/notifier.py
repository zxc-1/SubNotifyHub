from __future__ import annotations

from typing import Optional

from pydantic import Field, field_validator

from core.data_paths import resolve_file_with_data_fallback
from core.exceptions.base import ValidationError


class NotifierSettings:
    """Notifier / pipeline / enqueue settings."""

    NOTIFIER_MAX_QUEUE_SIZE: int = Field(default=800, ge=10)
    NOTIFIER_WORKER_CONCURRENCY: int = Field(default=3, ge=1)
    NOTIFIER_DRY_RUN: bool = False
    NOTIFIER_TYPES: str = ""
    NOTIFIER_SEND_PARALLEL: bool = False
    NOTIFIER_SEND_REQUIRE_ALL: bool = True
    NOTIFIER_CHANNEL_TIMEOUT_SEC: float = Field(default=15.0, ge=0.0, le=120.0)
    NOTIFIER_STRICT: Optional[bool] = None
    NOTIFIER_AGGREGATE_WINDOW: float = 30
    NOTIFIER_AGGREGATE_MAX_ITEMS: int = Field(default=20, ge=2)
    NOTIFIER_MAX_RETRY: int = Field(default=3, ge=0)
    NOTIFIER_RETRY_BACKOFF_BASE: float = Field(default=2.0, ge=0)
    NOTIFIER_RETRY_BACKOFF_MAX_SEC: float = Field(default=60.0, ge=0.0, le=3600.0)
    NOTIFIER_RETRY_JITTER_RATIO: float = Field(default=0.10, ge=0.0, le=0.5)
    NOTIFIER_ENQUEUE_TIMEOUT: float = Field(default=2.0, ge=0)
    NOTIFIER_DEADLETTER_DIR: str = "/data/deadletter"
    EPISODE_DEDUP_STRATEGY: str = "series"
    PIPELINE_STEPS: str = "extract,enrich,render,covers,content"
    # Optional per-source override. Format: "emby=extract,enrich,render,covers,content; jellyfin=extract_jf,..."
    PIPELINE_STEPS_BY_SOURCE: str = ""
    # P2: per-source step chain override, format: "emby=...; jellyfin=..."
    PIPELINE_STEPS_BY_SOURCE: str = ""
    PIPELINE_STRICT: Optional[bool] = None
    ENQUEUE_DEDUP_PERSISTENT: Optional[bool] = None
    ENQUEUE_DEDUP_KEY_PREFIX: str = "dedup:enqueue:"
    # Shadow outbox (Day2): write webhook ingress result to SQLite for baseline
    # and gradual queue migration. This is best-effort and must not block ingress.
    WEBHOOK_OUTBOX_SHADOW_ENABLED: bool = True
    WEBHOOK_OUTBOX_DB_PATH: str = ""
    WEBHOOK_OUTBOX_MAX_PAYLOAD_BYTES: int = Field(default=128 * 1024, ge=1024, le=2 * 1024 * 1024)
    DEBUG_ENABLE_DEBUG_API: bool = False
    DEBUG_NOTIFICATION_HISTORY_SIZE: int = 100

    @field_validator("NOTIFIER_DEADLETTER_DIR", mode="before")
    @classmethod
    def _normalize_deadletter_dir(cls, v: str) -> str:
        configured = str(v or "/data/deadletter").strip() or "/data/deadletter"
        resolved, _used_fallback = resolve_file_with_data_fallback(configured, fallback_name="deadletter", managed_prefix="/data")
        return str(resolved)

    @field_validator("EPISODE_DEDUP_STRATEGY")
    @classmethod
    def _normalize_episode_dedup_strategy(cls, v: str) -> str:
        raw = (v or "series").strip().lower()
        if raw not in {"series", "path"}:
            raise ValidationError("EPISODE_DEDUP_STRATEGY 仅支持 series / path")
        return raw

    @field_validator("NOTIFIER_MAX_QUEUE_SIZE")
    @classmethod
    def _min_queue_size(cls, v: int) -> int:
        return max(v, 10)

    @field_validator("NOTIFIER_WORKER_CONCURRENCY")
    @classmethod
    def _min_concurrency(cls, v: int) -> int:
        return max(v, 1)


__all__ = ["NotifierSettings"]
