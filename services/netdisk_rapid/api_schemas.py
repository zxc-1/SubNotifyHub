from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from services.netdisk_rapid.models import RapidTaskView
from services.netdisk_rapid.options import RapidBatchOptions

SourceType = Literal["share_url", "openlist_path", "openlist_share", "openlist_directory"]
TargetType = Literal["115_normal", "115_open"]
CapabilityStatus = Literal["ready", "not_configured", "unsupported", "legacy"]


class RapidOpenListProviderCapabilityView(BaseModel):
    provider: str
    label: str
    status: CapabilityStatus
    message: str | None = None


class RapidOpenListCapabilitiesView(BaseModel):
    mode: Literal["discovered", "legacy_create_probe"]
    checked_at: datetime
    providers: list[RapidOpenListProviderCapabilityView]


class RapidTargetInput(BaseModel):
    target_type: TargetType
    target_cid: str = Field(min_length=1)
    label: str | None = None

    @field_validator("target_cid", "label", mode="before")
    @classmethod
    def _strip_target_strings(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class RapidTaskCreateRequest(BaseModel):
    source_type: SourceType
    target_cid: str = Field(min_length=1)
    target_type: TargetType
    raw_url: str | None = None
    password: str | None = None
    path: str | None = None
    share_id: str | None = None
    entry_path: str | None = None
    recursive: bool = False
    concurrency: int | None = Field(default=None, ge=1, le=8)
    targets: list[RapidTargetInput] | None = None

    @field_validator("target_cid", "raw_url", "password", "path", "share_id", "entry_path", mode="before")
    @classmethod
    def _strip_string_fields(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @model_validator(mode="after")
    def _validate_source_fields(self) -> RapidTaskCreateRequest:
        if self.source_type == "share_url" and not self.raw_url:
            raise ValueError("raw_url is required for share_url")
        if self.source_type in {"openlist_path", "openlist_directory"} and not self.path:
            raise ValueError("path is required for OpenList path/directory")
        if self.source_type == "openlist_share":
            if not self.share_id:
                raise ValueError("share_id is required for openlist_share")
            if not self.entry_path:
                raise ValueError("entry_path is required for openlist_share in P0+P1")
        return self

    def rapid_batch_options(self) -> RapidBatchOptions:
        return RapidBatchOptions(
            recursive=self.recursive,
            concurrency=self.concurrency,
        )


class RapidTaskListView(BaseModel):
    items: list[RapidTaskView]
    next_cursor: str | None = None
