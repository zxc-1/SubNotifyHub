from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional

from pydantic import AliasChoices, Field, field_validator

from core.data_paths import resolve_file_with_data_fallback
from core.exceptions.base import ValidationError
from core.logging import get_biz_logger

from .parsers import parse_env_int_list, parse_env_str_list

biz = get_biz_logger(__name__)


def _configured_list_value(v: Any) -> bool:
    if v is None:
        return False
    if isinstance(v, str):
        raw = v.strip()
        return bool(raw) and raw != "[]"
    if isinstance(v, (list, tuple, set)):
        return any(str(item).strip() for item in v if item is not None)
    return True


@dataclass(frozen=True)
class TelegramSettingsView:
    BOT_TOKEN: Optional[str]
    CHAT_ID: Optional[str]
    PARSE_MODE: str
    RATE_LIMIT_MS: int
    OUTBOX_ENABLED: bool
    OUTBOX_MAX_PER_CHAT: int
    BOT_MODE: str
    WEBHOOK_URL: Optional[str]
    WEBHOOK_BASE_URL: Optional[str]


class TgSettings:
    """Telegram / TG bot settings."""

    TG_BOT_TOKEN: Optional[str] = None
    TG_CHAT_ID: Optional[str] = None
    TG_PARSE_MODE: str = "Markdown"
    TG_RATE_LIMIT_MS: int = Field(default=80, ge=0, le=5000)
    TELEGRAM_RESOLVE_CONCURRENCY: int = Field(
        default=4,
        ge=1,
        le=32,
        validation_alias=AliasChoices("TELEGRAM_RESOLVE_CONCURRENCY", "TELEGRA_RESOLVE_CONCURRENCY"),
    )
    TG_OUTBOX_ENABLED: bool = True
    TG_OUTBOX_MAX_PER_CHAT: int = Field(default=200, ge=10, le=2000)
    TG_CALLBACK_MAX_LEN: int = Field(default=60, ge=16, le=64)
    TG_CALLBACK_TOKEN_TTL_SEC: int = Field(default=3600, ge=60, le=86400)
    TG_SESSION_STORE: str = "memory"
    # Default OFF: avoid forcing users to configure TG when they only want Web UI / other notifiers.
    TG_JOB_ENABLED: bool = False
    TG_BOT_DB_PATH: str = "/data/tg_bot.db"
    TG_BOT_WEBHOOK_URL: Optional[str] = None
    TG_BOT_WEBHOOK_BASE_URL: Optional[str] = None
    TG_BOT_WEBHOOK_DROP_PENDING_UPDATES: bool = False
    TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR: bool = True  # return 200 on handler errors (avoid retry storms)
    # Keep backward compatibility with <=1.5.x where bot commands worked
    # as long as TG_BOT_TOKEN was configured.
    TG_BOT_INBOUND_ENABLED: bool = True
    TG_BOT_WEBHOOK_SECRET: Optional[str] = None
    TG_BOT_ALLOWED_USER_IDS: List[int] = Field(default_factory=list)
    TG_BOT_ALLOWED_CHAT_IDS: List[int] = Field(default_factory=list)
    TG_BOT_MODE: str = "polling"
    TG_BOT_POLL_TIMEOUT: int = Field(default=25, ge=5, le=60)
    TG_BOT_POLL_OFFSET_PATH: str = "/data/tg_bot_offset.json"
    TG_BOT_POLL_DROP_PENDING_UPDATES: bool = False

    # Telegram 审计日志：默认开启（记录入站/出站交互，便于排查“点了什么/发了什么/机器人做了什么”）。
    # 注意：日志可能包含敏感内容（消息文本/回调 data）。排查期结束后请自行清理日志。
    # Max length for auditing text/callback data in logs. Longer content will be truncated.
    TG_BOT_AUDIT_MAX_LEN: int = Field(default=2000, ge=120, le=20000)
    SHARE_TMDB_MAP_HISTORY: int = Field(default=3, ge=1, le=10)

    # ------------------------------------------------------------------
    # P3: TG 交互预算（用于“分段进度”与“超过预算提示”，不等于硬性取消）
    # ------------------------------------------------------------------

    # 总体验预算：超过该时间后，先在 TG 消息里提示“后台继续”，任务仍可继续跑完并最终更新。
    TG_BUDGET_TOTAL_SEC: float = Field(default=20.0, ge=5.0, le=120.0)

    # 115：快速扫描预算（超时则提示并降级/跳过某些深度校验）
    TG_BUDGET_SHARE115_FAST_SEC: float = Field(default=5.0, ge=1.0, le=60.0)
    # 115：深度扫描预算（超时则提示并降级）
    TG_BUDGET_SHARE115_DEEP_SEC: float = Field(default=10.0, ge=1.0, le=120.0)

    # TMDB：/find 预算
    TG_BUDGET_TMDB_FIND_SEC: float = Field(default=3.0, ge=0.5, le=30.0)
    # TMDB：detail 预算
    TG_BUDGET_TMDB_DETAIL_SEC: float = Field(default=3.0, ge=0.5, le=30.0)

    # 115 离线：最大等待（后台任务最长允许跑多久）。
    TG_BUDGET_OFFLINE_MAX_SEC: float = Field(default=60.0, ge=10.0, le=300.0)

    # P2: tg_bot feature modules are config-driven (comma-separated or JSON list).
    # This replaces the hardcoded list in tg_bot.app.feature_registry.
    TG_BOT_FEATURES: List[str] = Field(
        default_factory=lambda: [
            "tg_bot.features.cloud115",
            "tg_bot.features.mediahelp",
            "tg_bot.features.account",
            "tg_bot.features.hotlist",
            "tg_bot.features.share",
            "tg_bot.features.type_hub",
            "tg_bot.features.http_other",
            "tg_bot.features.rapid",
            "tg_bot.features.crawler",
            "tg_bot.features.hdhive",
        ]
    )
    TG_BOT_FEATURES_EXTRA: List[str] = Field(default_factory=list)
    TG_BOT_FEATURES_DISABLED: List[str] = Field(default_factory=list)

    @field_validator("TG_PARSE_MODE")
    @classmethod
    def _validate_parse_mode(cls, v: str) -> str:
        raw = (v or "").strip().lower()
        mapping = {
            "markdown": "Markdown",
            "md": "Markdown",
            "markdownv2": "MarkdownV2",
            "mdv2": "MarkdownV2",
            "html": "HTML",
        }
        if raw not in mapping:
            raise ValidationError("TG_PARSE_MODE 仅支持 markdown / markdownv2 / html")
        return mapping[raw]

    @field_validator("TG_BOT_ALLOWED_USER_IDS", "TG_BOT_ALLOWED_CHAT_IDS", mode="before")
    @classmethod
    def _parse_allowed_ids(cls, v: Any, info):
        # Canonical: JSON array (e.g. [123,456]).
        # UI/API should normalize user input; settings layer is strict.
        field = str(getattr(info, "field_name", "") or "")
        parsed = parse_env_int_list(v, field=field)
        if field == "TG_BOT_ALLOWED_CHAT_IDS" and _configured_list_value(v) and not parsed:
            return [0]
        return parsed

    @field_validator("TG_BOT_FEATURES", "TG_BOT_FEATURES_EXTRA", "TG_BOT_FEATURES_DISABLED", mode="before")
    @classmethod
    def _parse_feature_lists(cls, v: Any, info):
        return parse_env_str_list(v, field=str(getattr(info, "field_name", "") or ""))

    @field_validator("TG_BOT_DB_PATH", mode="before")
    @classmethod
    def _normalize_tg_bot_db_path(cls, v: Any) -> str:
        configured = str(v or "/data/tg_bot.db").strip() or "/data/tg_bot.db"
        resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name="tg_bot.db")
        if used_fallback:
            biz.warn_once(
                "⚠️ TG_BOT_DB_PATH 不可写：已自动回退到可写目录。",
                key=f"settings_tg_bot_db_path_fallback:{configured}",
                count_repeats=False,
                原路径=str(configured),
                备用路径=str(resolved),
                建议="如需固定路径，请将 TG_BOT_DB_PATH 设置为可写位置。",
            )
        return str(resolved)

    @field_validator("TG_BOT_POLL_OFFSET_PATH", mode="before")
    @classmethod
    def _normalize_tg_bot_poll_offset_path(cls, v: Any) -> str:
        configured = str(v or "/data/tg_bot_offset.json").strip() or "/data/tg_bot_offset.json"
        resolved, used_fallback = resolve_file_with_data_fallback(configured, fallback_name="tg_bot_offset.json")
        if used_fallback:
            biz.warn_once(
                "⚠️ TG_BOT_POLL_OFFSET_PATH 不可写：已自动回退到可写目录。",
                key=f"settings_tg_bot_poll_offset_path_fallback:{configured}",
                count_repeats=False,
                原路径=str(configured),
                备用路径=str(resolved),
                建议="如需固定路径，请将 TG_BOT_POLL_OFFSET_PATH 设置为可写位置。",
            )
        return str(resolved)

    # ---------------------------------------------------------------------
    # Grouped views (non-breaking)
    # ---------------------------------------------------------------------

    def telegram_view(self) -> "TelegramSettingsView":
        """Convenience grouped access for Telegram-related settings.

        This does NOT change how env keys are parsed (still the legacy
        UPPER_SNAKE fields). It only provides a more maintainable view for
        new code.
        """

        return TelegramSettingsView(
            BOT_TOKEN=self.TG_BOT_TOKEN,
            CHAT_ID=self.TG_CHAT_ID,
            PARSE_MODE=self.TG_PARSE_MODE,
            RATE_LIMIT_MS=self.TG_RATE_LIMIT_MS,
            OUTBOX_ENABLED=self.TG_OUTBOX_ENABLED,
            OUTBOX_MAX_PER_CHAT=self.TG_OUTBOX_MAX_PER_CHAT,
            BOT_MODE=self.TG_BOT_MODE,
            WEBHOOK_URL=self.TG_BOT_WEBHOOK_URL,
            WEBHOOK_BASE_URL=self.TG_BOT_WEBHOOK_BASE_URL,
        )

    @field_validator("TG_BOT_MODE")
    @classmethod
    def _validate_tg_bot_mode(cls, v: str) -> str:
        raw = (v or "").strip().lower()
        if raw in ("polling", "poll", "getupdates"):
            return "polling"
        if raw in ("webhook", "hook"):
            return "webhook"
        # default to polling to avoid requiring public HTTPS
        return "polling"


__all__ = ["TgSettings", "TelegramSettingsView"]
