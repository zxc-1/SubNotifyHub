"""Explicit native import, STRM adoption and rollback endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field, NonNegativeInt, StringConstraints, model_validator

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256)]
RelativePath = Annotated[str, StringConstraints(min_length=1, max_length=1024)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class LegacyExport(Body):
    source_instance_id: Identifier
    subscriptions: list[dict] = Field(default_factory=list, max_length=1000)
    strm_profiles: list[dict] = Field(default_factory=list, max_length=1000)
    binding_mapping: dict[Identifier, Identifier] = Field(default_factory=dict)
    source_timezone: Identifier | None = None
    legacy_playback: dict = Field(default_factory=dict)
    native_base_url: Identifier | None = None
    legacy_artifacts: list[dict] = Field(default_factory=list, max_length=1000)
    search_config: dict = Field(default_factory=dict)
    tg_channels: list[dict] = Field(default_factory=list, max_length=1000)
    secret_bindings: dict = Field(default_factory=dict)


class ImportCommit(Revision):
    digest: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class ImportSourceCounts(BaseModel):
    total: NonNegativeInt
    unchecked: NonNegativeInt
    requires_rebind: NonNegativeInt


class ImportFieldIssue(BaseModel):
    status: Literal["requires_review", "not_applicable"]
    code: str
    count: NonNegativeInt


class ImportFieldResult(BaseModel):
    status: Literal["converted", "requires_review", "not_applicable"]
    target: str | None
    value: str | int | float | bool | list | dict | None = None
    original: bool | int | str | None = None
    code: str | None = None
    counts: ImportSourceCounts | None = None
    issues: list[ImportFieldIssue] | None = None
    aliases: dict[str, list[str]] | None = None


class ImportDefinition(BaseModel):
    kind: Literal["subscription", "strm_profile"]
    external_id: str
    field_report: dict[str, ImportFieldResult]
    manual_source_count: NonNegativeInt
    schedule_report: dict | None = None
    validation_budget: dict | None = None
    original_enabled: bool | None = None


class ImportMapping(BaseModel):
    entity_kind: str
    external_id: str
    local_id: str


class ImportPreviewView(BaseModel):
    import_id: str
    revision: int
    state: str
    source_instance_id: str
    digest: str
    expires_at: str
    conflicts: list[dict]
    warnings: list[dict]
    can_import: NonNegativeInt
    config_revision: int
    definitions: list[ImportDefinition]
    mappings: list[ImportMapping]


class LegacyStrmPlan(Revision):
    profile_id: Identifier
    direction: Literal["adopt", "rollback"]
    relative_paths: Annotated[list[RelativePath], Field(min_length=1, max_length=5000)]
    original_plan_id: Identifier | None = None

    @model_validator(mode="after")
    def original_for_rollback(self):
        if (self.direction == "rollback") != (self.original_plan_id is not None):
            raise ValueError("A rollback requires the adopted plan identity")
        return self


@router.post("/imports/mediahelp/preview", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview_mediahelp_import(request: Request, body: LegacyExport, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).import_commands.preview(
        request_context(request, user),
        key,
        body.model_dump(exclude_none=True),
    )
    return media_response(ReceiptView.model_validate(data), status)


@router.get("/imports/{import_id}", response_model=ApiResponse[ImportPreviewView])
async def read_mediahelp_import(request: Request, import_id: str):
    report = ImportPreviewView.model_validate(await get_ready_runtime(request).imports.get(import_id))
    return media_response(report.model_dump(mode="json", exclude_unset=True))


@router.post("/imports/{import_id}/commit", response_model=ApiResponse[ReceiptView], status_code=202)
async def commit_mediahelp_import(request: Request, import_id: str, body: ImportCommit, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).import_commands.commit(
        request_context(request, user),
        key,
        import_id,
        **body.model_dump(),
    )
    return media_response(ReceiptView.model_validate(data), status)


@router.post("/imports/{import_id}/strm-plans", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview_mediahelp_strm(request: Request, import_id: str, body: LegacyStrmPlan, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).import_commands.strm_plan(
        request_context(request, user),
        key,
        import_id,
        **body.model_dump(),
    )
    return media_response(ReceiptView.model_validate(data), status)
