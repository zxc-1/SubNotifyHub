from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, model_validator

CloudID = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_.~:-]+$")]
EntryName = Annotated[str, StringConstraints(min_length=1, max_length=255, pattern=r'^[^/\\<>:"|?*\x00-\x1f\x7f]+$')]
DirectoryOperation = Literal["mkdir", "rename", "move", "copy", "delete"]
MAX_SELECTION = 100
MAX_TREE_ENTRIES = 5000


class DirectoryPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    operation: DirectoryOperation
    binding_id: CloudID
    file_ids: Annotated[list[CloudID], Field(max_length=MAX_SELECTION)] = Field(default_factory=list)
    target_binding_id: CloudID | None = None
    target_parent_id: CloudID | None = None
    name: EntryName | None = None
    recursive: bool = False

    @model_validator(mode="after")
    def check_operation(self) -> Self:
        targeted = self.operation in {"mkdir", "move", "copy"}
        named = self.operation in {"mkdir", "rename"}
        selected = len(self.file_ids)
        if self.target_binding_id is not None and (not targeted or self.target_binding_id != self.binding_id):
            raise ValueError("The source and destination must belong to the same account")
        if targeted != (self.target_parent_id is not None) or named != (self.name is not None):
            raise ValueError("The operation requires its own destination and name fields")
        if (self.operation == "mkdir" and selected) or (self.operation in {"rename", "move", "copy"} and selected != 1):
            raise ValueError("The operation requires its own selection count")
        if (self.operation == "delete" and not selected) or (self.recursive and self.operation != "delete"):
            raise ValueError("Deletion requires a nonempty selection and explicit recursive mode for a folder tree")
        if selected != len(set(self.file_ids)) or {"0", ".", ".."}.intersection(self.file_ids):
            raise ValueError("Select distinct non-root entries")
        if self.name is not None and (not self.name.strip() or self.name.endswith((" ", ".")) or len(self.name.encode("utf-8")) > 255):
            raise ValueError("The destination name is not a valid path segment")
        return self


class ConfirmDirectoryPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    expected_revision: PositiveInt
    digest: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class DirectoryEntryView(BaseModel):
    binding_id: str
    file_id: str | None = None
    parent_id: str
    name: str
    is_dir: bool
    size: int | None = None
    sha1: str | None = None
    modified_at_ms: int | None = None


class DirectoryChangeView(BaseModel):
    before: DirectoryEntryView | None
    after: DirectoryEntryView | None


class DirectoryPreviewView(BaseModel):
    preview_job_id: str
    revision: int
    operation: DirectoryOperation
    binding_id: str
    actions: list[DirectoryChangeView]
    source_tree: list[DirectoryEntryView]
    digest: str
    expires_at_ms: int
