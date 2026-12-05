"""Validated account and directory selections for the 115 life monitor."""

from typing import Annotated, Self

from pydantic import Field, StringConstraints, model_validator

from services.media_workflows.config import ConfigSection

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
BindingIds = Annotated[list[Identifier], Field(max_length=100)]
WatchDirs = Annotated[dict[Identifier, Annotated[list[Identifier], Field(max_length=100)]], Field(max_length=100)]
Debounce = Annotated[int, Field(ge=0, le=3600)]
PollInterval = Annotated[int, Field(ge=1, le=3600)]


class LifeMonitorConfig(ConfigSection):
    enabled: bool = False
    binding_ids: BindingIds = Field(default_factory=list)
    watch_dirs: WatchDirs = Field(default_factory=dict)
    debounce_seconds: Debounce = 60
    poll_seconds: PollInterval = 20

    @model_validator(mode="after")
    def unique_selections(self) -> Self:
        if len(set(self.binding_ids)) != len(self.binding_ids) or any(len(set(roots)) != len(roots) for roots in self.watch_dirs.values()):
            raise ValueError("duplicate 115 account or watch directory selection")
        return self
