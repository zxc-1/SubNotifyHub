"""Authenticated 115 share workbench and selective receive previews."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, NonNegativeInt, StringConstraints, model_validator

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from admin.routes_media_analysis import _AnalysisEpisode, _Correction, _Filters, _PageQuery
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256)]
CloudId = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,128}$")]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class ShareFilters(_Filters):
    decision: Literal["auto", "manual", "review", "ignored", "raw"] | None = None


class ShareQuery(_PageQuery):
    decision: Literal["auto", "manual", "review", "ignored", "raw"] | None = None


Listing = Annotated[ShareQuery, Query()]


class ShareAnalysisPayload(Body):
    provider: Literal["pan115", "quark", "uc", "cloud189"] | None = None
    binding_id: Identifier | None = None
    url: Annotated[str, StringConstraints(min_length=1, max_length=4096)]
    password: Annotated[str, StringConstraints(max_length=256)] | None = None
    root_entry_key: Identifier | None = None
    mode: Literal["raw", "tmdb"] = "raw"


class ReceiveSelection(Body):
    entry_keys: Annotated[list[Identifier], Field(min_length=1, max_length=5000)] | None = None
    group_keys: Annotated[list[Identifier], Field(min_length=1, max_length=5000)] | None = None
    filter: ShareFilters | None = None
    organization_revision: NonNegativeInt | None = None

    @model_validator(mode="after")
    def unique_selector(self):
        if sum(value is not None for value in (self.entry_keys, self.group_keys, self.filter)) != 1:
            raise ValueError("Exactly one receive selection is required")
        return self


class ReceivePreview(Revision):
    binding_id: Identifier
    target_root_id: CloudId
    selection: ReceiveSelection


class ShareAnalysisView(BaseModel):
    analysis_id: str
    job_id: str
    revision: int
    state: str
    mode: Literal["raw", "tmdb"]
    complete: bool
    truncated: bool
    summary: dict[str, Any]
    source: dict[str, Any]
    organization_revision: NonNegativeInt
    created_at_ms: int
    finished_at_ms: int | None
    directories: list[dict[str, str]] = Field(default_factory=list)


class ShareFileView(BaseModel):
    entry_key: str
    name: str
    relative_path: str
    size: int | None
    sha1: str | None
    group_key: str
    title: str
    year: int | None
    media_type: str | None
    tmdb_id: int | None
    episodes: list[dict]
    decision: str
    kind: Literal["video", "subtitle", "other"]
    canonical: dict | None
    original: dict
    quality: dict
    candidates: list[dict]
    reasons: list[str]
    confidence: float
    media_hint: Literal["movie", "tv", "unknown"]
    companion_entry_key: str | None
    manual_identity: dict | None
    organization_state: Literal["pending", "confirmed", "partial", "failed", "unknown"]
    organization_target: dict | None


class ShareGroupView(BaseModel):
    group_key: str
    title: str
    year: int | None
    media_type: str | None
    tmdb_id: int | None
    file_count: int
    seasons: list[int]
    media_hint: Literal["movie", "tv", "unknown"]
    version_files: int
    total_bytes: int
    episode_count: int
    source_directories: list[str]
    source_directories_truncated: bool
    quality_distributions: dict
    quality_bytes: dict


class ShareFilePage(Page[ShareFileView]):
    revision: int
    organization_revision: NonNegativeInt


class ShareGroupPage(Page[ShareGroupView]):
    revision: int
    organization_revision: NonNegativeInt


class ShareBatchCorrection(_Correction):
    selection: ReceiveSelection
    episode_map: dict[Identifier, Annotated[list[_AnalysisEpisode], Field(max_length=500)]] = Field(default_factory=dict, max_length=5000)


class ShareCorrectedFile(ShareFileView):
    analysis_revision: int


class ShareCorrected(BaseModel):
    analysis_id: str
    revision: int
    items: list[ShareFileView]


class LatestShareView(BaseModel):
    analysis: ShareAnalysisView | None
    organization: dict | None
    strm: dict | None


def _workbench(request: Request):
    return get_ready_runtime(request).share_workbench


@router.post("/share-analyses", response_model=ApiResponse[ReceiptView], status_code=202)
async def create_share_analysis(request: Request, body: ShareAnalysisPayload, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    status, result = await _workbench(request).create(request_context(request, user), key, body.model_dump(exclude_none=True))
    return media_response(ReceiptView.model_validate(result), status)


@router.get("/share-analyses/latest", response_model=ApiResponse[LatestShareView])
async def latest_share_analysis(request: Request):
    return media_response(LatestShareView.model_validate(await _workbench(request).latest()))


@router.get("/share-analyses/{analysis_id}", response_model=ApiResponse[ShareAnalysisView])
async def read_share_analysis(request: Request, analysis_id: str):
    return media_response(ShareAnalysisView.model_validate(await _workbench(request).get(analysis_id)))


@router.get("/share-analyses/{analysis_id}/groups", response_model=ApiResponse[ShareGroupPage])
async def list_share_groups(request: Request, analysis_id: str, query: Listing):
    page = await _workbench(request).groups(analysis_id, cursor=query.cursor, limit=query.limit, filters=query.filters())
    return media_response(ShareGroupPage.model_validate(page))


@router.get("/share-analyses/{analysis_id}/files", response_model=ApiResponse[ShareFilePage])
async def list_share_files(request: Request, analysis_id: str, query: Listing):
    page = await _workbench(request).files(analysis_id, cursor=query.cursor, limit=query.limit, filters=query.filters())
    return media_response(ShareFilePage.model_validate(page))


@router.patch("/share-analyses/{analysis_id}/matches/{entry_key}", response_model=ApiResponse[ShareCorrectedFile])
async def correct_share_file(request: Request, analysis_id: str, entry_key: str, body: _Correction, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    status, result = await _workbench(request).correct(request_context(request, user), key, analysis_id, body.model_dump(), entry_key=entry_key)
    return media_response(ShareCorrectedFile.model_validate(result), status)


@router.patch("/share-analyses/{analysis_id}/matches", response_model=ApiResponse[ShareCorrected])
async def correct_share_files(request: Request, analysis_id: str, body: ShareBatchCorrection, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    payload = body.model_dump()
    payload["selection"] = body.selection.model_dump(exclude_none=True)
    status, result = await _workbench(request).correct(request_context(request, user), key, analysis_id, payload)
    return media_response(ShareCorrected.model_validate(result), status)


@router.post("/share-analyses/{analysis_id}/receive-plans", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview_share_receive(request: Request, analysis_id: str, body: ReceivePreview, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    status, result = await _workbench(request).request_receive(
        request_context(request, user),
        key,
        analysis_id,
        body.model_dump(exclude_none=True),
    )
    return media_response(ReceiptView.model_validate(result), status)
