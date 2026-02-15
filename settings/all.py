"""Aggregated Settings (compose domain mixins).

This module intentionally contains *no* parsing/validation logic.
"""

from __future__ import annotations

from typing import List, Optional  # noqa: F401 (for pydantic forward refs)

from pydantic_settings import SettingsConfigDict

from .base import BaseSettingsCore, StorageSettingsView
from .cloud115 import Cloud115Settings
from .douban import DoubanSettings
from .notifier import NotifierSettings
from .tg import TelegramSettingsView, TgSettings
from .tmdb import TmdbSettings


class Settings(
    BaseSettingsCore,
    TgSettings,
    TmdbSettings,
    Cloud115Settings,
    DoubanSettings,
    NotifierSettings,
):
    # Ensure strict config comes from a single place
    # Note: env_file is set to None because BaseSettingsCore.settings_customise_sources
    # already handles loading from /data/.env via get_env_path()
    model_config = SettingsConfigDict(
        env_file=None,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        validate_assignment=True,
    )


__all__ = [
    "Settings",
    "TelegramSettingsView",
    "StorageSettingsView",
]
