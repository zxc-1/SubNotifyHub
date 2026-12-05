"""Authenticated directory, binding and snapshot endpoints."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, StringConstraints

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import BindingView, Body, Page, ReceiptView
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows.library import LibraryCommands

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media Library"])

Admin = Annotated[str, Depends(get_admin_user)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
BoundId = Annotated[str, StringConstraints(min_length=1, max_length=128)]
CloudId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
Cursor = Annotated[str | None, Query(max_length=512)]
PageSize = Annotated[int, Query(ge=1, le=200)]


class _Verify(Body):
    pass


class _Scan(Body):
    binding_id: BoundId
    root_id: CloudId
    recursive: bool = True


class _Binding(BindingView):
    capabilities: list[str]


class _Entry(BaseModel):
    binding_id: str
    file_id: str
    parent_id: str
    name: str
    is_dir: bool
    size: int
    sha1: str | None
    modified_at_ms: int | None


class _SnapshotEntry(_Entry):
    relative_path: str
    extension: str | None


class _Scope(BaseModel):
    root_id: str
    recursive: bool
    filters: dict
    rules_version: int


class _DirectoryFailure(BaseModel):
    parent_id: str
    code: str


class _Snapshot(BaseModel):
    snapshot_id: str
    job_id: str
    binding_id: str
    root_id: str
    scope: _Scope
    state: Literal["scanning", "complete", "incomplete", "cancelled"]
    complete: bool
    revision: int
    discovered_files: int
    discovered_dirs: int
    failure_count: int
    failed_directories: list[_DirectoryFailure]
    unstable_directory_count: int
    created_at_ms: int
    finished_at_ms: int | None


def _library(request: Request) -> LibraryCommands:
    return get_ready_runtime(request).library_commands


Library = Annotated[LibraryCommands, Depends(_library)]


@router.get("/bindings", response_model=ApiResponse[list[_Binding]])
async def bindings(user: Admin, library: Library):
    return media_response(await library.list_bindings())


@router.post("/bindings/verify", response_model=ApiResponse[_Binding])
async def verify_binding(request: Request, body: _Verify, user: Admin, key: IdempotencyKey, library: Library):
    status, data = await library.verify_binding(request_context(request, user), key)
    return media_response(data, status)


@router.get("/directories", response_model=ApiResponse[Page[_Entry]])
async def directories(
    user: Admin,
    library: Library,
    binding_id: BoundId,
    parent_id: CloudId = "0",
    cursor: Cursor = None,
    limit: PageSize = 50,
    include_files: bool = True,
):
    return media_response(await library.directories(binding_id, parent_id, cursor, limit, include_files=include_files))


@router.post("/scans", response_model=ApiResponse[ReceiptView], status_code=202)
async def create_scan(request: Request, body: _Scan, user: Admin, key: IdempotencyKey, library: Library):
    status, data = await library.scan(request_context(request, user), key, body.model_dump())
    return media_response(data, status)


@router.get("/snapshots/{snapshot_id}", response_model=ApiResponse[_Snapshot])
async def snapshot(snapshot_id: BoundId, user: Admin, library: Library):
    return media_response(await library.snapshot(snapshot_id))


@router.get("/snapshots/{snapshot_id}/files", response_model=ApiResponse[Page[_SnapshotEntry]])
async def snapshot_files(
    snapshot_id: BoundId,
    user: Admin,
    library: Library,
    cursor: Cursor = None,
    limit: PageSize = 50,
    is_dir: bool | None = None,
    extension: Annotated[str | None, Query(min_length=1, max_length=20)] = None,
):
    return media_response(await library.snapshot_files(snapshot_id, cursor, limit, is_dir=is_dir, extension=extension))
