"""Editable MediaHelp directory configuration and its ordered revision snapshot."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_serializer

MediaType = Literal["movie", "tv"]
DirectoryName = Annotated[str, StringConstraints(min_length=1, max_length=256)]
MAX_DIRECTORIES = 200


class LegacyDirectory(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    media_types: Annotated[list[MediaType], Field(min_length=1, max_length=2)]
    path: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    priority: Annotated[float, Field(ge=1, allow_inf_nan=False)]
    conditions: dict[str, str] = Field(default_factory=dict)
    title_style: Annotated[str, StringConstraints(min_length=1, max_length=512)] = "simple"
    rename_template: str | None = None
    rename_templates: dict[MediaType, str | None] | None = None
    min_file_size_gb: Annotated[float, Field(ge=0, le=2**32)] | None = None
    max_file_size_gb: Annotated[float, Field(ge=0, le=2**32)] | None = None

    @model_serializer(mode="wrap")
    def preserve_supplied_fields(self, handler) -> dict:
        # The old form distinguishes an omitted option from an explicit null or zero.
        return {key: value for key, value in handler(self).items() if key in self.model_fields_set}


DirectoryMap = Annotated[dict[DirectoryName, LegacyDirectory], Field(max_length=MAX_DIRECTORIES)]


class LegacyOrganizationDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal["1.0"]
    exportTime: str = ""
    tmdbDirectoryConfig: DirectoryMap


class SourceDirectory(BaseModel):
    name: DirectoryName
    directory: LegacyDirectory


class DirectoryRuleSource(BaseModel):
    export_time: str
    rules_digest: str
    # Lists are replaced atomically by ConfigStore and retain equal-priority order.
    directories: list[SourceDirectory] = Field(max_length=MAX_DIRECTORIES)

    @classmethod
    def from_document(cls, document: LegacyOrganizationDocument, rules_digest: str):
        return cls(
            export_time=document.exportTime,
            rules_digest=rules_digest,
            directories=[SourceDirectory(name=k, directory=v) for k, v in document.tmdbDirectoryConfig.items()],
        )

    def document(self) -> LegacyOrganizationDocument:
        return LegacyOrganizationDocument(version="1.0", exportTime=self.export_time, tmdbDirectoryConfig={v.name: v.directory for v in self.directories})
