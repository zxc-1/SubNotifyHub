"""Startup-only settings for the isolated native media workflow."""

from typing import Literal

from pydantic import Field


class MediaWorkflowsSettings:
    MEDIA_WORKFLOWS_ENABLED: bool = False
    MEDIA_SUBSCRIPTION_BACKEND: Literal["mediahelp", "native"] = "mediahelp"
    MEDIA_WORKFLOWS_DB_PATH: str = "/data/media_workflows/runtime.db"
    MEDIA_STRM_ALLOWED_ROOTS: list[str] = Field(default_factory=list)
