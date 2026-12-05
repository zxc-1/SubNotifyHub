from __future__ import annotations

from typing import Optional

from pydantic import Field


class DoubanSettings:
    """Douban hotlist related settings."""

    HOTLIST_ENABLED: bool = True
    HOTLIST_POLL_INTERVAL_SEC: int = Field(default=3600, ge=60, le=86400)
    HOTLIST_HTTP_TIMEOUT_SEC: float = Field(default=15.0, ge=3.0, le=60.0)
    DOUBAN_PROXY_URL: Optional[str] = None  # e.g. http://127.0.0.1:7890
    HOTLIST_POLL_JITTER_RATIO: float = Field(default=0.10, ge=0.0, le=0.5)
    HOTLIST_NOTIFY_COALESCE_WINDOW_SEC: int = Field(default=45, ge=0, le=600)
    HOTLIST_DEFAULT_MODE_PRIVATE: str = "incremental"  # incremental|digest
    HOTLIST_DEFAULT_MODE_GROUP: str = "digest"  # incremental|digest (group not supported for inbound by default)
    HOTLIST_DEDUP_TTL_DAYS: int = Field(default=30, ge=1, le=365)
    HOTLIST_DIGEST_HOUR_LOCAL: int = Field(default=9, ge=0, le=23)
    HOTLIST_DIGEST_TOP_N: int = Field(default=15, ge=1, le=50)
    HOTLIST_DIGEST_CHECK_INTERVAL_SEC: int = Field(default=60, ge=10, le=3600)
    HOTLIST_AUTO_CREATE_SUBS: bool = True
    HOTLIST_AUTO_CREATE_CONCURRENCY: int = Field(default=4, ge=1, le=20)
    HOTLIST_SUBSCRIBE_BACKFILL: bool = True
    HOTLIST_BACKFILL_LIMIT: int = Field(default=50, ge=0, le=500)
    # 热榜自动化：每轮新建上限、Emby 已有就跳过、TMDB 黑名单、TMDB 榜单和运行记录。默认关，关着时热榜和 main 一样；重启生效
    HOTLIST_AUTOMATION_ENABLED: bool = False


__all__ = ["DoubanSettings"]
