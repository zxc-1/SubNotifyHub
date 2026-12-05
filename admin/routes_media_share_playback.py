from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field, PositiveInt

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, ReceiptView
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.config import ServiceUrl

router = APIRouter(prefix="/api/media/share-playback", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class GrantInput(Body):
    mode: Literal["raw", "tmdb"] | None = None
    analysis_id: str = Field(min_length=1, max_length=128)
    expected_revision: PositiveInt
    entry_keys: list[str] = Field(min_length=1, max_length=5000)
    binding_id: str = Field(min_length=1, max_length=256)
    target_root_id: str | None = Field(default=None, min_length=1, max_length=256)
    base_url: ServiceUrl | None = None
    output_root: str | None = Field(default=None, min_length=1, max_length=4096)


class GrantView(Body):
    source_id: str
    binding_id: str
    relative_path: str
    created_at_ms: int
    revoked_at_ms: int | None


class GrantList(Body):
    items: list[GrantView]


class ReceivedCopy(Body):
    copy_id: str
    binding_id: str
    source_id: str
    state: str
    touched_at_ms: int
    file_id: str
    name: str
    size: int


class ReceivePage(Body):
    items: list[ReceivedCopy]
    next_cursor: str | None


@router.get("/recent-receives", response_model=ApiResponse[ReceivePage])
async def recent_receives(
    request: Request,
    binding_id: str | None = None,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    result = await get_ready_runtime(request).share_playback.recent_receives(binding_id, cursor, limit)
    return media_response(ReceivePage.model_validate(result))


class Cloud189Input(Body):
    binding_id: str = Field(min_length=1, max_length=256)
    url: str = Field(min_length=1, max_length=2048)
    password: str | None = Field(default=None, max_length=32)


class Cloud189Leaf(Body):
    id: str
    parent_id: str
    relative_path: str
    size: int
    md5: str


class Cloud189Manifest(Body):
    share_id: str
    manifest_digest: str
    entries: list[Cloud189Leaf]


class Cloud189Grant(Cloud189Input):
    manifest_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    file_ids: list[Annotated[str, Field(pattern=r"^[1-9][0-9]{0,23}$")]] = Field(min_length=1, max_length=5000)
    base_url: ServiceUrl | None = None
    output_root: str | None = Field(default=None, min_length=1, max_length=4096)


@router.post("/cloud189/manifest", response_model=ApiResponse[Cloud189Manifest])
async def cloud189_manifest(request: Request, body: Cloud189Input):
    manifest = await get_ready_runtime(request).share_playback.cloud189_manifest(body.model_dump())
    return media_response(Cloud189Manifest.model_validate(manifest))


@router.post("/cloud189/grants", response_model=ApiResponse[GrantList], status_code=201)
async def cloud189_grants(request: Request, body: Cloud189Grant, key: Key, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).share_playback.issue_cloud189(request_context(request, user), key, body.model_dump(exclude_none=True))
    return media_response(data, status)


@router.post("/grants", response_model=ApiResponse[GrantList], status_code=201)
async def issue_grants(request: Request, body: GrantInput, key: Key, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).share_playback.issue(request_context(request, user), key, body.model_dump(exclude_none=True))
    return media_response(data, status)


@router.post("/strm-runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def create_strm_run(request: Request, body: GrantInput, key: Key, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).share_playback.queue_strm(request_context(request, user), key, body.model_dump(exclude_none=True))
    return media_response(data, status)


@router.delete("/grants/{source_id}", response_model=ApiResponse[GrantView])
async def revoke(request: Request, source_id: str, key: Key, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).share_playback.revoke(request_context(request, user), key, source_id)
    return media_response(data, status)


@router.post("/grants/{source_id}/reissue", response_model=ApiResponse[GrantList], status_code=201)
async def reissue(request: Request, source_id: str, key: Key, user: str = Depends(get_admin_user)):
    status, data = await get_ready_runtime(request).share_playback.reissue(request_context(request, user), key, source_id)
    return media_response(data, status)


@router.post("/cleanup", response_model=ApiResponse[ReceiptView], status_code=202)
async def cleanup(request: Request, key: Key, user: str = Depends(get_admin_user)):
    runtime = get_ready_runtime(request)

    async def command(tx):
        return 202, await runtime.playback_copies.queue_cleanup(tx, "manual:" + user + ":" + key)

    status, data = await runtime.requests.execute(request_context(request, user).actor_key, "playback.cleanup", key, {}, command)
    return media_response(data, status)
