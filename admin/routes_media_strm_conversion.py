"""Authenticated tools for bulk conversion of existing STRM files."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, Page
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.strm.conversion import convert_url

router = APIRouter(prefix="/api/media/strm-conversion", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media STRM"])
Admin = Annotated[str, Depends(get_admin_user)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class ParamMapping(BaseModel):
    old_name: str = Field(min_length=1, max_length=256)
    new_name: str = Field(min_length=1, max_length=256)
    default_value: str | None = Field(None, max_length=16384)
    force_override: bool = False


class UrlReplace(BaseModel):
    protocol: str | None = Field("http", max_length=5)
    host: str | None = Field("127.0.0.1", max_length=255)
    port: str | None = Field("8091", max_length=5)
    path: str | None = Field("", max_length=4096)


class ConversionOptions(BaseModel):
    param_mappings: list[ParamMapping] = Field(default_factory=list, max_length=200)
    url_replace: UrlReplace | None = None


class CreateConvertTaskRequest(ConversionOptions):
    scan_dir: str = Field(min_length=1, max_length=4096)
    max_threads: int = Field(10, ge=1, le=20)


class TestConvertRequest(ConversionOptions):
    url: str = Field(min_length=1, max_length=16384)


class ConvertTaskResponse(BaseModel):
    task_id: str
    status: str
    progress: int
    current_step: str
    total_files: int
    processed_files: int
    result: dict | None = None
    error: str | None = None
    created_at: float
    started_at: float | None = None
    completed_at: float | None = None
    elapsed_time: float


class ConversionPreview(BaseModel):
    original_url: str
    converted_url: str


class DirectoryEntry(BaseModel):
    name: str
    path: str


class Directories(BaseModel):
    current_path: str
    parent_path: str | None
    directories: list[DirectoryEntry]


class SampleParameters(BaseModel):
    sample_file: str
    sample_url: str
    params: dict[str, str]


class CleanupResult(BaseModel):
    deleted_count: int


class ConversionCleanupRequest(Body):
    max_age_hours: int = Field(24, ge=0, le=87600, description="Remove finished conversion records older than this many hours")


@router.post("/tasks", response_model=ApiResponse[ConvertTaskResponse], status_code=202)
async def create_convert_task(request: Request, body: CreateConvertTaskRequest, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_conversion.create(request_context(request, user), key, body.model_dump())
    return media_response(ConvertTaskResponse.model_validate(data), status)


@router.get("/tasks/{task_id}", response_model=ApiResponse[ConvertTaskResponse])
async def get_task_status(request: Request, task_id: str):
    data = await get_ready_runtime(request).strm_conversion.get(task_id)
    return media_response(ConvertTaskResponse.model_validate(data))


@router.post("/tasks/{task_id}/cancel", response_model=ApiResponse[ConvertTaskResponse], status_code=202)
async def cancel_task(request: Request, task_id: str, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_conversion.cancel(request_context(request, user), key, task_id)
    return media_response(ConvertTaskResponse.model_validate(data), status)


@router.get("/tasks", response_model=ApiResponse[Page[ConvertTaskResponse]])
async def list_tasks(request: Request, limit: Annotated[int, Query(ge=1, le=200)] = 50, cursor: str | None = None):
    data = await get_ready_runtime(request).strm_conversion.history(limit=limit, cursor=cursor)
    return media_response(Page[ConvertTaskResponse].model_validate(data))


@router.post("/tasks/cleanup", response_model=ApiResponse[CleanupResult])
async def cleanup_old_tasks(request: Request, body: ConversionCleanupRequest, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_conversion.cleanup(request_context(request, user), key, body.max_age_hours)
    return media_response(CleanupResult.model_validate(data), status)


@router.get("/samples", response_model=ApiResponse[SampleParameters])
async def parse_strm_params(request: Request, directory: Annotated[str, Query(min_length=1, max_length=4096)]):
    data = await get_ready_runtime(request).strm_conversion.samples(directory)
    return media_response(SampleParameters.model_validate(data))


@router.get("/directories", response_model=ApiResponse[Directories])
async def list_strm_directories(request: Request, path: Annotated[str, Query(max_length=4096)] = ""):
    data = await get_ready_runtime(request).strm_conversion.browse(path)
    return media_response(Directories.model_validate(data))


@router.post("/previews", response_model=ApiResponse[ConversionPreview])
async def test_convert(body: TestConvertRequest):
    options = body.model_dump()
    converted = convert_url(body.url, options["param_mappings"], options["url_replace"])
    return media_response(ConversionPreview(original_url=body.url, converted_url=converted))
