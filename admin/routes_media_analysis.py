"""Authenticated analysis corrections, version confirmation and catalog reads."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, StringConstraints

from admin.media_artwork import with_artwork
from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows.analysis import AnalysisCommands
from domain.media_workflows.errors import MediaWorkflowError

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media Analysis"])
Admin = Annotated[str, Depends(get_admin_user)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=128)]
MediaType = Literal["movie", "tv"]
MediaHint = Literal["movie", "tv", "unknown"]
Decision = Literal["auto", "manual", "review", "ignored"]
OrganizationState = Literal["pending", "confirmed", "partial", "failed", "unknown"]
TmdbId = Annotated[int, Field(ge=1, le=2**63 - 1)]
Year = Annotated[int, Field(ge=1800, le=2200)]


class _Create(Body):
    snapshot_id: Identifier
    mode: Literal["raw", "tmdb"]


class _AnalysisEpisode(Body):
    season: int = Field(ge=0, le=10000)
    episode: int = Field(ge=1, le=10000)


class _Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    tmdb_id: TmdbId | None = None
    year: Year | None = None
    media_type: MediaType | None = None
    media_hint: MediaHint | None = None
    decision: Decision | None = None
    organization_state: OrganizationState | None = None
    group_key: Identifier | None = None


class _PageQuery(_Filters):
    cursor: Annotated[str, StringConstraints(max_length=1024)] | None = None
    limit: int = Field(default=50, ge=1, le=200)

    def filters(self) -> dict:
        return self.model_dump(exclude_none=True, exclude={"cursor", "limit"})


class _Selection(Body):
    match_ids: Annotated[list[Identifier], Field(min_length=1, max_length=5000)] | None = None
    group_keys: Annotated[list[Identifier], Field(min_length=1, max_length=5000)] | None = None
    filter: _Filters | None = None
    organization_revision: NonNegativeInt | None = None


class _Correction(Revision):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    decision: Literal["manual", "review", "ignored"]
    media_type: MediaType | None = None
    tmdb_id: TmdbId | None = None
    episodes: list[_AnalysisEpisode] = Field(default_factory=list, max_length=500)


class _BatchCorrection(_Correction):
    selection: _Selection
    episode_map: dict[Identifier, Annotated[list[_AnalysisEpisode], Field(max_length=500)]] = Field(default_factory=dict, max_length=5000)


class _Analysis(BaseModel):
    analysis_id: str
    snapshot_id: str
    job_id: str
    binding_id: str
    root_id: str
    mode: Literal["raw", "tmdb"] | None
    state: Literal["pending", "running", "complete", "failed"]
    revision: int
    organization_revision: NonNegativeInt
    confirmed_revision: int | None
    summary: dict
    created_at_ms: int


class _Group(BaseModel):
    group_key: str
    title: str
    year: int | None
    media_type: MediaType | None
    media_hint: MediaHint
    tmdb_id: int | None
    seasons: list[int]
    source_directories: list[str]
    source_directories_truncated: bool
    episode_count: int
    quality_distributions: dict
    quality_bytes: dict
    files: int
    version_files: int
    total_bytes: int


class _File(BaseModel):
    match_id: str
    analysis_id: str
    binding_id: str
    file_id: str
    group_key: str
    relative_path: str
    metadata: dict
    evidence: dict
    media_type: MediaType | None
    media_hint: MediaHint = "unknown"
    tmdb_id: int | None
    episodes: list[_AnalysisEpisode]
    decision: Decision
    confidence: float
    organization_state: OrganizationState
    organization_target: dict | None
    revision: PositiveInt


class _CorrectedFile(_File):
    analysis_revision: int


class _Corrected(BaseModel):
    analysis_id: str
    revision: int
    items: list[_File]


class _Confirmed(BaseModel):
    analysis_id: str
    confirmed_revision: int


class _GroupPage(Page[_Group]):
    revision: int
    organization_revision: NonNegativeInt


class _FilePage(Page[_File]):
    revision: int
    organization_revision: NonNegativeInt


class _LatestScan(BaseModel):
    job_id: str
    state: str
    binding_id: str
    root_id: str
    recursive: bool | None
    snapshot_id: str | None


class _LatestAnalysis(BaseModel):
    job_id: str
    state: str
    analysis_id: str | None
    snapshot_id: str
    binding_id: str
    root_id: str
    mode: Literal["raw", "tmdb"]


class _LatestOrganization(BaseModel):
    job_id: str
    state: str
    analysis_id: str
    target_root_id: str
    operation_mode: Literal["none", "move", "copy"]
    plan_id: str | None
    plan_state: str | None
    execution_job_id: str | None
    execution_state: str | None


class _LatestDirectory(BaseModel):
    scan: _LatestScan | None
    analysis: _LatestAnalysis | None
    organization: _LatestOrganization | None


class CatalogGenre(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int | None = None
    name: str | None = None


class CatalogCountry(BaseModel):
    model_config = ConfigDict(extra="allow")
    iso_3166_1: str | None = None
    name: str | None = None


class CatalogSeasonSummary(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: int | None = None
    season_number: int | None = None
    episode_count: int | None = None
    name: str | None = None
    air_date: str | None = None
    overview: str | None = None
    poster_path: str | None = None


class CatalogTitle(BaseModel):
    id: PositiveInt
    media_type: MediaType
    title: str | None = None
    name: str | None = None
    original_title: str | None = None
    original_name: str | None = None
    release_date: str | None = None
    first_air_date: str | None = None
    genres: list[CatalogGenre] | None = None
    genre_ids: list[int] | None = None
    production_countries: list[CatalogCountry] | None = None
    origin_country: list[str] | None = None
    original_language: str | None = None
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    poster_url: str | None = Field(None, description="poster_path served as a local /poster_cache/ URL, or the TMDB image URL when the cache is unavailable")
    backdrop_url: str | None = Field(None, description="backdrop_path, served the same way as poster_url")
    vote_average: float | None = None
    status: str | None = None
    in_production: bool | None = None
    number_of_episodes: int | None = None
    seasons: list[CatalogSeasonSummary] | None = None
    alternative_titles: dict[str, Any] | None = None
    translations: dict[str, Any] | None = None
    keywords: dict[str, Any] | None = None
    aliases: list[str] | None = None


class CatalogEpisode(BaseModel):
    episode_number: int
    name: str | None
    air_date: str | None
    overview: str | None


class CatalogSeason(BaseModel):
    tmdb_id: TmdbId
    season_number: int = Field(ge=0, le=10000)
    name: str | None
    air_date: str | None = None
    episodes: list[CatalogEpisode]


def _commands(request: Request) -> AnalysisCommands:
    return get_ready_runtime(request).analysis_commands


Commands = Annotated[AnalysisCommands, Depends(_commands)]
Listing = Annotated[_PageQuery, Query()]


@router.post("/analyses", response_model=ApiResponse[ReceiptView], status_code=202)
async def create_analysis(request: Request, body: _Create, user: Admin, key: IdempotencyKey, commands: Commands):
    status, result = await commands.create(request_context(request, user), key, body.model_dump())
    return media_response(result, status)


@router.get("/analyses/latest", response_model=ApiResponse[_LatestDirectory])
async def latest_directory(user: Admin, commands: Commands):
    return media_response(await commands.store.latest_directory())


@router.get("/analyses/{analysis_id}", response_model=ApiResponse[_Analysis])
async def get_analysis(analysis_id: Identifier, user: Admin, commands: Commands):
    return media_response(await commands.store.get(analysis_id))


@router.get("/analyses/{analysis_id}/groups", response_model=ApiResponse[_GroupPage])
async def list_groups(analysis_id: Identifier, user: Admin, commands: Commands, query: Listing):
    return media_response(await commands.store.list_groups(analysis_id, filters=query.filters(), cursor=query.cursor, limit=query.limit))


@router.get("/analyses/{analysis_id}/files", response_model=ApiResponse[_FilePage])
async def list_files(analysis_id: Identifier, user: Admin, commands: Commands, query: Listing):
    return media_response(await commands.list_files(analysis_id, filters=query.filters(), cursor=query.cursor, limit=query.limit))


@router.patch("/analyses/{analysis_id}/matches/{match_id}", response_model=ApiResponse[_CorrectedFile])
async def correct_one(
    request: Request,
    analysis_id: Identifier,
    match_id: Identifier,
    body: _Correction,
    user: Admin,
    key: IdempotencyKey,
    commands: Commands,
):
    status, result = await commands.correct(request_context(request, user), key, analysis_id, body.model_dump(), match_id=match_id)
    return media_response(result, status)


@router.patch("/analyses/{analysis_id}/matches", response_model=ApiResponse[_Corrected])
async def correct_many(request: Request, analysis_id: Identifier, body: _BatchCorrection, user: Admin, key: IdempotencyKey, commands: Commands):
    payload = body.model_dump()
    payload["selection"] = body.selection.model_dump(exclude_none=True)
    status, result = await commands.correct(request_context(request, user), key, analysis_id, payload)
    return media_response(result, status)


@router.post("/analyses/{analysis_id}/confirm", response_model=ApiResponse[_Confirmed])
async def confirm_analysis(request: Request, analysis_id: Identifier, body: Revision, user: Admin, key: IdempotencyKey, commands: Commands):
    status, result = await commands.confirm(request_context(request, user), key, analysis_id, body.expected_revision)
    return media_response(result, status)


@router.get("/catalog/search", response_model=ApiResponse[Page[CatalogTitle]])
async def search_catalog(
    request: Request,
    user: Admin,
    commands: Commands,
    query: Annotated[str, Query(min_length=1, max_length=200)],
    media_type: MediaType,
    year: Year | None = None,
):
    if not query.strip():
        raise MediaWorkflowError("VALIDATION_ERROR", "TMDB 查询标题不能为空")
    items = await commands.catalog.search(media_type, query.strip(), year)
    return media_response({"items": await with_artwork(request, items, keep_paths=True), "next_cursor": None, "total": None})


@router.get("/catalog/{media_type}/{tmdb_id}", response_model=ApiResponse[CatalogTitle | CatalogSeason])
async def catalog_detail(
    request: Request,
    user: Admin,
    commands: Commands,
    media_type: MediaType,
    tmdb_id: TmdbId,
    season: Annotated[int | None, Query(ge=0, le=10000)] = None,
):
    if season is not None:
        if media_type != "tv":
            raise MediaWorkflowError("VALIDATION_ERROR", "仅剧集可以查询季集详情")
        return media_response(await commands.catalog.season(tmdb_id, season))
    detail = await commands.catalog.details(media_type, tmdb_id)
    return media_response((await with_artwork(request, [detail], keep_paths=True))[0])
