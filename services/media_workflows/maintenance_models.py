"""Persistent maintenance definitions for Emby artwork and cloud recycle bins."""

from typing import Annotated, Literal

from pydantic import Field, PositiveInt, StringConstraints, model_validator

from services.media_workflows.config import ConfigSection
from services.media_workflows.stores.schedules import CronSchedule

Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
MaintenanceKind = Literal["library_poster_refresh", "cloud_recycle_bin_clear"]


class MaintenanceDefinition(ConfigSection):
    kind: MaintenanceKind
    name: Identifier
    enabled: bool = False
    cron: str = "0 4 * * *"
    timezone: str = "Asia/Shanghai"
    timeout_seconds: Annotated[PositiveInt, Field(le=86400)] | None = None
    emby_server_ids: list[Identifier] = Field(default_factory=list, max_length=100)
    provider: Literal["pan115", "cloud189"] | None = None
    binding_ids: list[Identifier] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def validate_definition(self):
        CronSchedule(self.cron, self.timezone)
        if len(set(self.emby_server_ids)) != len(self.emby_server_ids) or len(set(self.binding_ids)) != len(self.binding_ids):
            raise ValueError("Maintenance targets must be unique")
        if self.kind == "library_poster_refresh" and (self.provider is not None or self.binding_ids):
            raise ValueError("Poster refresh requires Emby targets")
        if self.kind == "cloud_recycle_bin_clear" and (self.provider is None or self.emby_server_ids):
            raise ValueError("Recycle cleanup requires a cloud provider")
        return self
