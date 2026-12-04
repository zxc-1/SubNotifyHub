"""Authenticated management routes for STRM profiles and artifacts."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field, NonNegativeInt, PositiveInt

from admin.media_workflows_http import ExpectedRevision, MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.stores.strm import StrmAnalysisRef, StrmProfile, StrmProfileCreate

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media STRM"])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Admin = Annotated[str, Depends(get_admin_user)]
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=256)]
Id = Annotated[str, Field(min_length=1, max_length=256)]
ArtifactState = Literal["planned", "writing", "committed", "missing", "conflict", "revoked"]


class ProfileView(StrmProfile):
    raw_account_label: str | None = None
    profile_id: str
    revision: int
    created_at: str
    updated_at: str
    archived_at: str | None
    last_job_id: str | None
    last_run_at: str | None
    last_outcome: str | None
    next_run_at: str | None


class _SchedulePatch(Body):
    enabled: bool | None = None
    cron: str | None = None
    timezone: str | None = None


class _PostprocessPatch(Body):
    emby_refresh: bool | None = None
    notify: bool | None = None


class ProfilePatch(Revision):
    name: str | None = None
    binding_id: str | None = None
    cloud_root_id: str | None = None
    output_root: str | None = None
    mode: Literal["raw", "organized"] | None = None
    simple_naming: bool | None = None
    enabled: bool | None = None
    base_url: str | None = None
    play_mode: Literal["auto", "redirect", "proxy"] | None = None
    extensions: list[str] | None = None
    min_file_size_bytes: NonNegativeInt | None = None
    analysis_ref: StrmAnalysisRef | None = None
    filename_template: str | None = None
    schedule: _SchedulePatch | None = None
    task_timeout_seconds: PositiveInt | None = None
    postprocess: _PostprocessPatch | None = None


class FileRef(Body):
    binding_id: Id
    file_id: Id
    size: NonNegativeInt | None = None
    sha1: Annotated[str, Field(pattern=r"^[A-Fa-f0-9]{40}$")] | None = None


class Run(Revision):
    mode: Literal["full", "incremental", "repair"]
    snapshot_id: Id | None = None
    file_refs: list[FileRef] = Field(default_factory=list, max_length=2000)
    analysis_ref: StrmAnalysisRef | None = None


class Preview(Body):
    snapshot_id: Id
    analysis_ref: StrmAnalysisRef | None = None


class CleanupPreview(Body):
    snapshot_id: Id


class ArtifactView(Body):
    artifact_id: str
    profile_id: str
    binding_id: str
    file_id: str
    relative_path: str
    absolute_path: str
    content_hash: str
    state: ArtifactState
    revision: int
    playback: Literal["configured", "revoked"]
    committed_at: str | None


@router.get("/strm-profiles", response_model=ApiResponse[Page[ProfileView]])
async def profiles(request: Request, cursor: Cursor = None, limit: Limit = 50):
    rows = await get_ready_runtime(request).strm_store.list_profiles(cursor=cursor, limit=limit)
    return media_response(Page[ProfileView].model_validate(rows))


@router.post("/strm-profiles", response_model=ApiResponse[ProfileView], status_code=201)
async def create_profile(request: Request, user: Admin, key: RequestKey, body: StrmProfileCreate):
    status, data = await get_ready_runtime(request).strm_commands.create(request_context(request, user), key, body)
    return media_response(ProfileView.model_validate(data), status)


@router.get("/strm-profiles/{profile_id}", response_model=ApiResponse[ProfileView])
async def profile(request: Request, profile_id: str):
    return media_response(ProfileView.model_validate(await get_ready_runtime(request).strm_store.get(profile_id)))


@router.patch("/strm-profiles/{profile_id}", response_model=ApiResponse[ProfileView])
async def update_profile(request: Request, user: Admin, key: RequestKey, profile_id: str, body: ProfilePatch):
    patch = body.model_dump(exclude_unset=True, exclude={"expected_revision"}, mode="json")
    status, data = await get_ready_runtime(request).strm_commands.update(
        request_context(request, user),
        key,
        profile_id,
        body.expected_revision,
        patch,
    )
    return media_response(ProfileView.model_validate(data), status)


@router.delete("/strm-profiles/{profile_id}", response_model=ApiResponse[ProfileView])
async def archive_profile(request: Request, user: Admin, key: RequestKey, profile_id: str, expected_revision: ExpectedRevision):
    status, data = await get_ready_runtime(request).strm_commands.archive(request_context(request, user), key, profile_id, expected_revision)
    return media_response(ProfileView.model_validate(data), status)


async def _trigger(request: Request, user: str, key: str, profile_id: str, body: Body, *, preview: bool = False, cleanup: bool = False):
    status, data = await get_ready_runtime(request).strm_commands.trigger(
        request_context(request, user),
        key,
        profile_id,
        body.model_dump(mode="json", exclude_none=True),
        preview=preview,
        cleanup=cleanup,
    )
    return media_response(ReceiptView.model_validate(data), status)


@router.post("/strm-profiles/{profile_id}/preview", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview_profile(request: Request, user: Admin, key: RequestKey, profile_id: str, body: Preview):
    return await _trigger(request, user, key, profile_id, body, preview=True)


@router.post("/strm-profiles/{profile_id}/runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def run_profile(request: Request, user: Admin, key: RequestKey, profile_id: str, body: Run):
    return await _trigger(request, user, key, profile_id, body)


@router.post("/strm-profiles/{profile_id}/cleanup-preview", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview_cleanup(request: Request, user: Admin, key: RequestKey, profile_id: str, body: CleanupPreview):
    return await _trigger(request, user, key, profile_id, body, cleanup=True)


@router.get("/artifacts", response_model=ApiResponse[Page[ArtifactView]])
async def artifacts(request: Request, profile_id: str | None = None, state: ArtifactState | None = None, cursor: Cursor = None, limit: Limit = 50):
    rows = await get_ready_runtime(request).strm_store.list_artifacts(profile_id=profile_id, state=state, cursor=cursor, limit=limit)
    return media_response(Page[ArtifactView].model_validate(rows))


@router.get("/artifacts/{artifact_id}", response_model=ApiResponse[ArtifactView])
async def artifact(request: Request, artifact_id: str):
    return media_response(ArtifactView.model_validate(await get_ready_runtime(request).strm_store.get_artifact(artifact_id)))


@router.post("/artifacts/{artifact_id}/playback-grants/rotate", response_model=ApiResponse[ReceiptView], status_code=202)
async def rotate_grant(request: Request, user: Admin, key: RequestKey, artifact_id: str, body: Revision):
    status, data = await get_ready_runtime(request).strm_commands.rotate(
        request_context(request, user),
        key,
        artifact_id,
        body.expected_revision,
    )
    return media_response(ReceiptView.model_validate(data), status)
