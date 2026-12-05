"""Admin routes for organization configuration and read-only path previews."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, StringConstraints

from admin.media_workflows_http import ExpectedRevision, MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows.organization_settings import (
    LegacyOrganizationDocument,
    NativeOrganizationDocument,
    OrganizationSettings,
    naming_reference,
)
from services.media_workflows.config import NamingTemplate, NamingTemplateDefinition, OrganizationConfig, OrganizationRule
from services.media_workflows.library.directory_rule_models import DirectoryMap

router = APIRouter(prefix="/api/media/organization", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media Organization"])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Admin = Annotated[str, Depends(get_admin_user)]
RuleId = Annotated[str, Path(min_length=1, max_length=256)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=256)]
Year = Annotated[int, Field(ge=1800, le=2200)]


class RuleUpsert(Revision):
    rule: OrganizationRule


class RulePage(BaseModel):
    revision: int
    items: list[OrganizationRule]


class RuleView(BaseModel):
    revision: int
    rule: OrganizationRule


class OrganizationConfigView(BaseModel):
    revision: int
    organization: OrganizationConfig


class ExportView(BaseModel):
    revision: int
    document: NativeOrganizationDocument | LegacyOrganizationDocument


class LegacyRulesWrite(Revision):
    tmdbDirectoryConfig: DirectoryMap


class LegacyRulesView(BaseModel):
    revision: int
    tmdbDirectoryConfig: DirectoryMap


class ImportBody(Revision):
    document: NativeOrganizationDocument | LegacyOrganizationDocument


class ImportWarning(BaseModel):
    directory: str
    field: str
    code: Literal["TEMPLATE_REQUIRES_REVIEW"]


class ImportReport(BaseModel):
    format: Literal["subnotifyhub_organization", "mediahelp_tmdb_directory"]
    rules: int
    converted_fields: list[str]
    warnings: list[ImportWarning]


class ImportView(OrganizationConfigView):
    report: ImportReport


class Episode(Body):
    season: NonNegativeInt
    episode: PositiveInt


class TmdbKeyword(Body):
    id: PositiveInt
    name: Text


class CanonicalMetadata(Body):
    title: Text
    original_title: Text | None = None
    year: Year | None = None
    season_years: dict[Annotated[str, StringConstraints(pattern=r"^(0|[1-9][0-9]{0,4})$")], Year] = Field(default_factory=dict, max_length=500)
    genre_ids: Annotated[list[PositiveInt], Field(max_length=200)] = Field(default_factory=list)
    countries: Annotated[list[Text], Field(max_length=200)] = Field(default_factory=list)
    production_countries: Annotated[list[Text], Field(max_length=200)] = Field(default_factory=list)
    origin_countries: Annotated[list[Text], Field(max_length=200)] = Field(default_factory=list)
    original_language: Text | None = None
    keywords: Annotated[list[Text], Field(max_length=200)] = Field(default_factory=list)
    tmdb_keywords: Annotated[list[TmdbKeyword], Field(max_length=200)] = Field(default_factory=list)


class TechnicalMetadata(Body):
    resolution: Text | None = None
    video_codec: Text | None = None
    hdr: Text | None = None
    release_source: Text | None = None
    audio_codec: Text | None = None


class PreviewBody(Body):
    media_type: Literal["movie", "tv"]
    tmdb_id: PositiveInt
    filename: Annotated[str, StringConstraints(min_length=1, max_length=512, pattern=r"^[^/\\]+$")]
    size: NonNegativeInt | None = None
    episodes: Annotated[list[Episode], Field(max_length=500)] = Field(default_factory=list)
    canonical: CanonicalMetadata
    quality: TechnicalMetadata = Field(default_factory=TechnicalMetadata)
    rename: bool = True
    rule_ids: Annotated[list[Text], Field(max_length=200)] | None = None
    organization: OrganizationConfig | None = None

    def match(self) -> dict:
        return {
            "decision": "manual",
            "media_type": self.media_type,
            "tmdb_id": self.tmdb_id,
            "episodes": [episode.model_dump() for episode in self.episodes],
            "evidence": {"canonical": self.canonical.model_dump(), "quality": self.quality.model_dump()},
            "metadata": {"name": self.filename, "size": self.size},
        }


class PreviewView(BaseModel):
    revision: int | None
    rule_id: str | None
    relative_path: str
    cloud_absolute: bool = False


class ReferenceView(BaseModel):
    condition_fields: list[str]
    template_fields: list[str]
    integer_template_fields: list[str]
    season_directory_formats: dict[str, str]
    legacy_condition_fields: list[str]
    title_styles: dict[str, str]
    rule_templates: dict[str, list[str]]


def _settings(request: Request) -> OrganizationSettings:
    runtime = get_ready_runtime(request)
    return OrganizationSettings(runtime.config, runtime.requests, runtime.events)


@router.get("/rules", response_model=ApiResponse[RulePage])
async def rules(request: Request):
    revision, config = await _settings(request).read()
    return media_response(RulePage(revision=revision, items=config.rules))


@router.get("/rules/{rule_id}", response_model=ApiResponse[RuleView])
async def rule(request: Request, rule_id: RuleId):
    return media_response(RuleView.model_validate(await _settings(request).get_rule(rule_id)))


@router.put("/rules/{rule_id}", response_model=ApiResponse[OrganizationConfigView])
async def upsert_rule(request: Request, user: Admin, key: RequestKey, rule_id: RuleId, body: RuleUpsert):
    status, value = await _settings(request).update_rule(request_context(request, user), key, body.expected_revision, rule_id, body.rule)
    return media_response(OrganizationConfigView.model_validate(value), status)


@router.delete("/rules/{rule_id}", response_model=ApiResponse[OrganizationConfigView])
async def delete_rule(request: Request, user: Admin, key: RequestKey, rule_id: RuleId, expected_revision: ExpectedRevision):
    status, value = await _settings(request).update_rule(request_context(request, user), key, expected_revision, rule_id, None)
    return media_response(OrganizationConfigView.model_validate(value), status)


@router.get("/export", response_model=ApiResponse[ExportView])
async def export_settings(request: Request, format: Literal["native", "mediahelp"] = "native"):
    return media_response(ExportView.model_validate(await _settings(request).export(format)))


@router.get("/legacy-rules", response_model=ApiResponse[LegacyRulesView])
async def legacy_rules(request: Request):
    exported = await _settings(request).export("mediahelp")
    return media_response(LegacyRulesView(revision=exported["revision"], tmdbDirectoryConfig=exported["document"].tmdbDirectoryConfig))


@router.put("/legacy-rules", response_model=ApiResponse[ImportView])
async def save_legacy_rules(request: Request, user: Admin, key: RequestKey, body: LegacyRulesWrite):
    document = LegacyOrganizationDocument(version="1.0", tmdbDirectoryConfig=body.tmdbDirectoryConfig)
    status, value = await _settings(request).import_document(request_context(request, user), key, body.expected_revision, document)
    return media_response(ImportView.model_validate(value), status)


@router.post("/import", response_model=ApiResponse[ImportView])
async def import_settings(request: Request, user: Admin, key: RequestKey, body: ImportBody):
    status, value = await _settings(request).import_document(request_context(request, user), key, body.expected_revision, body.document)
    return media_response(ImportView.model_validate(value), status)


@router.post("/preview", response_model=ApiResponse[PreviewView])
async def preview(request: Request, body: PreviewBody):
    value = await _settings(request).preview(body.match(), rename=body.rename, rule_ids=body.rule_ids, organization=body.organization)
    return media_response(PreviewView.model_validate(value))


@router.get("/reference", response_model=ApiResponse[ReferenceView])
async def reference(request: Request):
    _, organization = await _settings(request).read()
    return media_response(ReferenceView.model_validate(naming_reference(organization.templates)))


class DictionaryEntry(BaseModel):
    value: str | int
    label: str


class DictionaryView(BaseModel):
    items: list[DictionaryEntry]


class OrganizationTemplateList(BaseModel):
    revision: int
    items: list[NamingTemplate]


class TemplateView(BaseModel):
    revision: int
    template: NamingTemplate


class TemplateWrite(Revision):
    template: NamingTemplateDefinition


class TemplatePreview(BaseModel):
    revision: int
    filename: str


class TemplateChange(BaseModel):
    revision: int
    created_at_ms: int
    action: Literal["created", "updated", "activated", "deactivated", "deleted"]
    template: NamingTemplate | None


class TemplateHistory(BaseModel):
    items: list[TemplateChange]
    next_revision: int | None


@router.get("/reference/{dictionary}", response_model=ApiResponse[DictionaryView])
async def dictionary(request: Request, dictionary: Literal["movie-genres", "tv-genres", "countries", "languages"]):
    return media_response(DictionaryView(items=await get_ready_runtime(request).catalog.dictionary(dictionary)))


@router.get("/templates", response_model=ApiResponse[OrganizationTemplateList])
async def templates(request: Request):
    revision, config = await _settings(request).read()
    return media_response(OrganizationTemplateList(revision=revision, items=config.templates))


@router.get("/templates/{template_id}", response_model=ApiResponse[TemplateView])
async def template(request: Request, template_id: RuleId):
    return media_response(TemplateView.model_validate(await _settings(request).get_template(template_id)))


async def _change(request, user, key, body, operation, template_id):
    status, value = await _settings(request).template_change(
        request_context(request, user), key, body.expected_revision, operation, template_id, body.template if isinstance(body, TemplateWrite) else None
    )
    return media_response(OrganizationConfigView.model_validate(value), status)


@router.post("/templates", response_model=ApiResponse[OrganizationConfigView])
async def create_template(request: Request, user: Admin, key: RequestKey, body: TemplateWrite):
    return await _change(request, user, key, body, "create", body.template.template_id)


@router.put("/templates/{template_id}", response_model=ApiResponse[OrganizationConfigView])
async def update_template(request: Request, user: Admin, key: RequestKey, template_id: RuleId, body: TemplateWrite):
    return await _change(request, user, key, body, "update", template_id)


@router.delete("/templates/{template_id}", response_model=ApiResponse[OrganizationConfigView])
async def remove_template(request: Request, user: Admin, key: RequestKey, template_id: RuleId, expected_revision: ExpectedRevision):
    return await _change(request, user, key, Revision(expected_revision=expected_revision), "delete", template_id)


@router.post("/templates/{template_id}/activate", response_model=ApiResponse[OrganizationConfigView])
async def activate_template(request: Request, user: Admin, key: RequestKey, template_id: RuleId, body: Revision):
    return await _change(request, user, key, body, "activate", template_id)


@router.post("/templates/{template_id}/deactivate", response_model=ApiResponse[OrganizationConfigView])
async def deactivate_template(request: Request, user: Admin, key: RequestKey, template_id: RuleId, body: Revision):
    return await _change(request, user, key, body, "deactivate", template_id)


@router.post("/templates/{template_id}/enable", response_model=ApiResponse[OrganizationConfigView])
async def enable_template(request: Request, user: Admin, key: RequestKey, template_id: RuleId, body: Revision):
    return await _change(request, user, key, body, "enable", template_id)


@router.post("/templates/{template_id}/disable", response_model=ApiResponse[OrganizationConfigView])
async def disable_template(request: Request, user: Admin, key: RequestKey, template_id: RuleId, body: Revision):
    return await _change(request, user, key, body, "disable", template_id)


@router.post("/templates/{template_id}/preview", response_model=ApiResponse[TemplatePreview])
async def preview_template(request: Request, template_id: RuleId, body: PreviewBody):
    return media_response(TemplatePreview.model_validate(await _settings(request).preview_template(template_id, body.match())))


@router.get("/templates/{template_id}/history", response_model=ApiResponse[TemplateHistory])
async def template_history(request: Request, template_id: RuleId, before_revision: PositiveInt | None = None, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return media_response(TemplateHistory.model_validate(await _settings(request).template_history(template_id, before_revision, limit)))
