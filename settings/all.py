"""Aggregated Settings (compose domain mixins).

This module intentionally contains *no* parsing/validation logic.
"""

from __future__ import annotations

from typing import Any, List, Optional  # noqa: F401 (for pydantic forward refs)

from pydantic_settings import SettingsConfigDict

from core.runtime_env import get_env_path

from .admin import AdminSettings
from .base import BaseSettingsCore, StorageSettingsView
from .cloud115 import Cloud115Settings
from .crawler_deliver import CrawlerDeliverSettings
from .douban import DoubanSettings
from .hardcoded import CacheSettings, DatabaseSettings, RetrySettings, TimeoutSettings, UrlSettings
from .media_workflows import MediaWorkflowsSettings
from .notifier import NotifierSettings
from .tg import TelegramSettingsView, TgSettings
from .tmdb import TmdbSettings
from .webhook import WebhookSettings


class Settings(
    BaseSettingsCore,
    AdminSettings,
    WebhookSettings,
    TgSettings,
    TmdbSettings,
    Cloud115Settings,
    MediaWorkflowsSettings,
    CrawlerDeliverSettings,
    DoubanSettings,
    NotifierSettings,
    # Hardcoded-config unification (P6)
    TimeoutSettings,
    CacheSettings,
    RetrySettings,
    UrlSettings,
    DatabaseSettings,
):
    # Centralize pydantic-settings config here.
    model_config = SettingsConfigDict(
        env_file=get_env_path(),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        validate_default=True,
        validate_assignment=True,
        env_ignore_empty=True,
    )

    def __init__(self, **values: Any) -> None:
        values.setdefault("_env_file", get_env_path())
        super().__init__(**values)


__all__ = [
    "Settings",
    "TelegramSettingsView",
    "StorageSettingsView",
]
