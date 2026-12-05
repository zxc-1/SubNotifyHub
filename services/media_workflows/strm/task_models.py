"""A scheduled STRM task owns an ordered set of independently enabled mappings."""

from typing import Annotated, Self

from pydantic import Field, model_validator

from services.media_workflows.config import ConfigSection, PostprocessConfig, ServiceUrl
from services.media_workflows.stores.strm import StrmSchedule

Identifier = Annotated[str, Field(min_length=1, max_length=256)]


class TaskMapping(ConfigSection):
    mapping_id: Identifier
    cloud_root_id: Identifier
    output_root: Identifier
    enabled: bool = True


class StrmTaskDefinition(ConfigSection):
    name: Identifier
    binding_id: Identifier
    base_url: ServiceUrl = ""
    enabled: bool = True
    schedule: StrmSchedule = Field(default_factory=StrmSchedule)
    path_mappings: list[TaskMapping] = Field(default_factory=list, max_length=100)
    postprocess: PostprocessConfig = Field(default_factory=PostprocessConfig)
    task_timeout_seconds: Annotated[int, Field(gt=0)] | None = None

    @model_validator(mode="after")
    def unique_mappings(self) -> Self:
        if len({entry.mapping_id for entry in self.path_mappings}) != len(self.path_mappings):
            raise ValueError("duplicate mapping_id")
        enabled = [entry for entry in self.path_mappings if entry.enabled]
        if len({entry.cloud_root_id for entry in enabled}) != len(enabled):
            raise ValueError("enabled mappings must have distinct cloud roots")
        return self
