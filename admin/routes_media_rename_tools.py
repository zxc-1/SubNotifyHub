"""Admin-only filename generation, preview and operation history."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, StringConstraints

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows.rename_tools import clear_history, generate_names, history, record_generation, template_reference

router = APIRouter(prefix="/api/media/rename-tools", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media Rename"])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Admin = Annotated[str, Depends(get_admin_user)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=512, pattern=r"^[^/\\\p{Cc}]+$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=256)]


class RenameMetadata(Body):
    media_type: Literal["movie", "tv", "variety", "anime", "documentary", "unknown"] | None = None
    title: Text | None = None
    season: NonNegativeInt | None = None
    episode: PositiveInt | None = None
    year: Annotated[int, Field(ge=1, le=9999)] | None = None
    month: Annotated[int, Field(ge=1, le=12)] | None = None
    day: Annotated[int, Field(ge=1, le=31)] | None = None
    quality: Text | None = None
    hdr: Text | None = None
    source: Text | None = None
    codec: Text | None = None
    format: Text | None = None
    audio: Text | None = None
    audio_codec: Text | None = None
    language: Text | None = None
    subtitle: Text | None = None
    group: Text | None = None
    episode_title: Text | None = None


class Generation(Body):
    filenames: Annotated[list[Name], Field(min_length=1, max_length=1000)]
    template_name: Text | None = None
    custom_template: Annotated[str, StringConstraints(min_length=1, max_length=512)] | None = None
    custom_title: Text | None = None
    metadata: RenameMetadata | None = None


class NameRecord(BaseModel):
    original: str
    renamed: str | None = None
    status: str
    error: str | None = None
    media_type: str | None = None
    title: str | None = None
    season: int | None = None
    episode: int | None = None


class GenerationResult(BaseModel):
    items: list[NameRecord]
    success_count: int
    failed_count: int


class HistoryRecord(BaseModel):
    id: int
    original: str
    renamed: str
    timestamp: int
    media_type: str
    title: str | None
    season: int | None
    episode: int | None


class HistoryPage(BaseModel):
    total: int
    items: list[HistoryRecord]
    next_cursor: int | None


class Cleared(BaseModel):
    deleted: int


class Template(BaseModel):
    name: str
    type: str
    enabled: bool
    template: str
    description: str = ""
    display_name: str | None = None
    active: bool = False
    media_type: str | None = None


class RenameTemplateList(BaseModel):
    items: list[Template]
    variables: list[str]


@router.get("/templates", response_model=ApiResponse[RenameTemplateList])
async def templates(request: Request, enabled_only: bool = False):
    from services.media_workflows.config import OrganizationConfig

    saved = await get_ready_runtime(request).config.get()
    return media_response(template_reference(OrganizationConfig.model_validate(saved["values"]["organization"]).templates, enabled_only=enabled_only))


@router.post("/preview", response_model=ApiResponse[GenerationResult])
async def preview(request: Request, body: Generation):
    from services.media_workflows.config import OrganizationConfig

    saved = await get_ready_runtime(request).config.get()
    return media_response(generate_names(body, OrganizationConfig.model_validate(saved["values"]["organization"]).templates))


@router.post("/generate", response_model=ApiResponse[GenerationResult])
async def generate(request: Request, body: Generation, key: Key, user: Admin):
    status, result = await record_generation(get_ready_runtime(request), body, key, request_context(request, user))
    return media_response(result, status)


@router.get("/history", response_model=ApiResponse[HistoryPage])
async def get_history(request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50, before: PositiveInt | None = None):
    return media_response(await history(get_ready_runtime(request), limit, before))


@router.delete("/history", response_model=ApiResponse[Cleared])
async def truncate_history(request: Request, key: Key, user: Admin):
    status, result = await clear_history(get_ready_runtime(request), request_context(request, user), key)
    return media_response(result, status)
