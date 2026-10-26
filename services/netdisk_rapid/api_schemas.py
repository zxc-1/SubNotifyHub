from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from services.netdisk_rapid.models import RapidTaskView
from services.netdisk_rapid.options import RapidBatchOptions

SourceType = Literal["share_url", "provider_share_entry", "provider_share_directory", "openlist_path", "openlist_share", "openlist_directory"]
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


class RapidSourceConfigureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    values: dict[str, str]


class RapidSourceLoginStartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    provider_id: str = Field(min_length=1, max_length=32)
    method: Literal["qr"]


class RapidShareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    raw_url: str = Field(min_length=1)
    password: str | None = None

    @field_validator("raw_url", "password", mode="before")
    @classmethod
    def _strip_share_strings(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class RapidShareListRequest(RapidShareRequest):
    cid: str = Field(default="0", min_length=1)

    @field_validator("cid", mode="before")
    @classmethod
    def _strip_cid(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class RapidShareSelectionRequest(RapidShareRequest):
    refs: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    target_cid: str = Field(default="0", pattern=r"^[0-9]+$")
    target_type: TargetType = "115_normal"
    directory: bool = False

    @field_validator("target_cid", mode="before")
    @classmethod
    def _strip_target_cid(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("refs", mode="before")
    @classmethod
    def _strip_refs(cls, value: object) -> object:
        if isinstance(value, list):
            return [item.strip() if isinstance(item, str) else item for item in value]
        return value

    @model_validator(mode="after")
    def _validate_directory_selection(self) -> RapidShareSelectionRequest:
        if self.directory and len(self.refs) != 1:
            raise ValueError("directory selection requires one entry")
        return self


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
    entry_ref: str | None = None
    recursive: bool = False
    concurrency: int | None = Field(default=None, ge=1, le=8)
    targets: list[RapidTargetInput] | None = None

    @field_validator("target_cid", "raw_url", "password", "path", "share_id", "entry_path", "entry_ref", mode="before")
    @classmethod
    def _strip_string_fields(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value

    @model_validator(mode="after")
    def _validate_source_fields(self) -> RapidTaskCreateRequest:
        if self.source_type == "share_url" and not self.raw_url:
            raise ValueError("raw_url is required for share_url")
        if self.source_type in {"provider_share_entry", "provider_share_directory"}:
            if not self.raw_url:
                raise ValueError("raw_url is required for native share selection")
            if not self.entry_ref:
                raise ValueError("entry_ref is required for native share selection")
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


# ============ 媒体信息装饰（纯展示，见 services/netdisk_rapid/media_enrichment.py） ============


class RapidMediaResolveItem(BaseModel):
    key: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=512)

    @field_validator("key", "name", mode="before")
    @classmethod
    def _strip_media_strings(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip()
        return value


class RapidMediaResolveRequest(BaseModel):
    items: list[RapidMediaResolveItem] = Field(min_length=1, max_length=50)


class RapidMediaInfoView(BaseModel):
    matched: bool
    kind: Literal["movie", "tv", "file"]
    title: str | None = None
    year: int | None = None
    rating: float | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
