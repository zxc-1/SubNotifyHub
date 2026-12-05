"""Versioned automatic task definitions and filters."""

from pathlib import PurePosixPath
from string import Formatter
from typing import Annotated, Literal

from pydantic import Field, PositiveInt, SecretStr, StringConstraints, TypeAdapter, field_validator, model_validator
from pydantic_core import SchemaError

from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.config import ConfigSection, FileFilter
from services.media_workflows.stores.schedules import CronSchedule

Id = Annotated[str, StringConstraints(min_length=1, max_length=256)]
CloudId = Annotated[str, StringConstraints(pattern=r"^[^\s\p{Cc}/\\]{1,256}$")]
Kind = Literal["auto_save", "organize"]


class AutomationTarget(ConfigSection):
    binding_id: Id
    root_id: CloudId


class AutomationDefinition(ConfigSection):
    name: Id
    cron: str = "0 */6 * * *"
    timezone: str = "Asia/Shanghai"
    enabled: bool = False
    timeout_seconds: Annotated[PositiveInt, Field(le=86400)] = 3600
    notify: bool = False

    @model_validator(mode="after")
    def validate_cron(self):
        CronSchedule(self.cron, self.timezone)
        return self


class AutoSaveDefinition(AutomationDefinition):
    kind: Literal["auto_save"]
    target: AutomationTarget
    source_root_id: CloudId = "0"
    # Existing definitions predate these two optional post-processing behaviours.
    ignore_extension: bool = False
    generate_strm: bool = False
    file_filter: FileFilter = Field(default_factory=FileFilter)
    exclude_extensions: list[str] = Field(default_factory=list, max_length=64)
    exclude_directories: list[Id] = Field(default_factory=list, max_length=200)
    include_regex: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None
    exclude_regex: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None
    filename_template: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None

    @field_validator("exclude_extensions")
    @classmethod
    def extensions(cls, values):
        return FileFilter(extensions=values).extensions

    @field_validator("include_regex", "exclude_regex")
    @classmethod
    def validate_regex(cls, value):
        if value is not None:
            try:
                filename_pattern(value)
            except SchemaError:
                raise ValueError("Invalid filename expression") from None
        return value

    @field_validator("filename_template")
    @classmethod
    def validate_template(cls, value):
        if value is not None:
            for _, field, spec, conversion in Formatter().parse(value):
                if field is not None and (field not in {"name", "stem", "extension"} or spec or conversion):
                    raise ValueError("Only name, stem and extension are supported")
            renamed_file(value, "Sample.mkv")
        return value


class AutoSaveCreate(AutoSaveDefinition):
    url: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    password: SecretStr | None = None


class OrganizeSource(ConfigSection):
    root_id: CloudId
    enabled: bool = True


class OrganizeDefinition(AutomationDefinition):
    kind: Literal["organize"]
    target: AutomationTarget
    sources: Annotated[list[OrganizeSource], Field(min_length=1, max_length=30)]
    operation_mode: Literal["copy", "move"] = "copy"
    rename: bool = False

    @model_validator(mode="after")
    def unique_sources(self):
        roots = [source.root_id for source in self.sources]
        if self.target.root_id in roots or len(set(roots)) != len(roots):
            raise ValueError("Organization source roots must be unique and differ from the target")
        return self


Definition = Annotated[AutoSaveDefinition | OrganizeDefinition, Field(discriminator="kind")]
CreateDefinition = Annotated[AutoSaveCreate | OrganizeDefinition, Field(discriminator="kind")]


def filename_pattern(value: str):
    return TypeAdapter(Annotated[str, StringConstraints(pattern=value)])


def renamed_file(template: str, name: str) -> str:
    path = PurePosixPath(name)
    rendered = template.format(name=name, stem=path.stem, extension=path.suffix)
    if not rendered.strip() or rendered in {".", ".."} or len(rendered.encode()) > 255 or any(char in '/\\<>:"|?*' or ord(char) < 32 for char in rendered):
        raise MediaWorkflowError("VALIDATION_ERROR", "自动转存模板生成了无效文件名")
    return rendered
