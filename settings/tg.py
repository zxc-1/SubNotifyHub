from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import List, Optional

from pydantic import AliasChoices, Field, field_validator

from core.exceptions.base import ValidationError
from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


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
    TG_BOT_MODE: str = "polling"
    TG_BOT_POLL_TIMEOUT: int = Field(default=25, ge=5, le=60)
    TG_BOT_POLL_OFFSET_PATH: str = "/data/tg_bot_offset.json"
    TG_BOT_POLL_DROP_PENDING_UPDATES: bool = False

    # Telegram 审计日志：默认开启（记录入站/出站交互，便于排查“点了什么/发了什么/机器人做了什么”）。
    # 注意：日志可能包含敏感内容（消息文本/回调 data）。排查期结束后请自行清理日志。
    # Max length for auditing text/callback data in logs. Longer content will be truncated.
    TG_BOT_AUDIT_MAX_LEN: int = Field(default=2000, ge=120, le=20000)
    SHARE_TMDB_MAP_HISTORY: int = Field(default=3, ge=1, le=10)

    # P2: tg_bot feature modules are config-driven (comma-separated or JSON list).
    # This replaces the hardcoded list in tg_bot.app.feature_registry.
    TG_BOT_FEATURES: List[str] = Field(
        default_factory=lambda: [
            "tg_bot.features.cloud115",
            "tg_bot.features.mediahelp",
            "tg_bot.features.account",
            "tg_bot.features.hotlist",
            "tg_bot.features.share",
            "tg_bot.features.http_other",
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

    @field_validator("TG_BOT_ALLOWED_USER_IDS", mode="before")
    @classmethod
    def _parse_int_list(cls, v):
        """Parse allowed Telegram user IDs.

        Accepts:
        - "123,456" / "123 456" / "123\n456" (any whitespace/comma)
        - JSON array: [123, 456]
        - Any mixed text: extracts digit runs as IDs

        Empty / None => [].
        """
        if v is None or v == "":
            return []

        # pydantic-settings may json-load a single numeric value like "1042764734" into int.
        # Treat it as a single-item allow list.
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            try:
                n = int(v)
                return [n] if n > 0 else []
            except Exception:
                biz.detail("⚠️ 解析 TG_BOT_ALLOWED_USER_IDS 数值失败", exc_info=True)
                return []

        def _uniq_keep_order(nums: List[int]) -> List[int]:
            seen: set[int] = set()
            out: List[int] = []
            for n in nums:
                if n in seen:
                    continue
                seen.add(n)
                out.append(n)
            return out

        if isinstance(v, list):
            out: List[int] = []
            for it in v:
                try:
                    out.append(int(it))
                except Exception:
                    biz.detail("⚠️ 解析 TG_BOT_ALLOWED_USER_IDS 列表项失败", exc_info=True)
            return _uniq_keep_order(out)

        if isinstance(v, str):
            raw = v.strip()
            if not raw:
                return []

            # JSON array
            if raw.startswith("["):
                try:
                    data = json.loads(raw)
                    if isinstance(data, list):
                        outj: List[int] = []
                        for it in data:
                            try:
                                outj.append(int(it))
                            except Exception:
                                biz.detail("⚠️ 解析 TG_BOT_ALLOWED_USER_IDS JSON 项失败", exc_info=True)
                        if outj:
                            return _uniq_keep_order(outj)
                except Exception:
                    biz.detail("⚠️ 解析 TG_BOT_ALLOWED_USER_IDS JSON 数组失败", exc_info=True)

            # Extract digits from any text (covers "[123]" etc.)
            nums = re.findall(r"\d+", raw)
            out2: List[int] = []
            for n in nums:
                try:
                    out2.append(int(n))
                except Exception:
                    biz.detail("⚠️ 解析 TG_BOT_ALLOWED_USER_IDS 数字失败", exc_info=True)
            return _uniq_keep_order(out2)

        return []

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
