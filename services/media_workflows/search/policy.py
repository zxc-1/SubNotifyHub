"""Resolve per-subscription overrides against the frozen global source plan."""

from dataclasses import dataclass

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.search import ResourceHit, SearchQuery
from services.media_workflows.config import SearchConfig

SOURCE_IDS = ("tg_public", "dian115", "re0", "pansou", "tg_private", "crawler", "manual")
DISCOVERY_REJECTION = "discovery_rejection"


@dataclass(frozen=True, slots=True)
class PlannedSource:
    source_id: str
    excluded_reason: str | None = None


def plan_sources(config: SearchConfig, source_override: tuple[str, ...] | None) -> tuple[PlannedSource, ...]:
    global_plan = {source.id: source.enabled for source in config.sources}
    ordered = tuple(global_plan) if source_override is None else tuple("re0" if source == "hdhive" else source for source in source_override)
    if len(set(ordered)) != len(ordered) or any(source not in SOURCE_IDS for source in ordered):
        raise MediaWorkflowError("VALIDATION_ERROR", "Unknown or duplicate search source")
    return tuple(
        PlannedSource(source, None if source == "manual" or global_plan.get(source) else "SOURCE_DISABLED" if source in global_plan else "SOURCE_REMOVED")
        for source in ordered
    )


def effective_providers(
    enable_rapid: bool,
    rapid_providers: tuple[str, ...],
    override: tuple[str, ...] | None,
    target_provider: str = "pan115",
) -> tuple[str, ...]:
    available = tuple(dict.fromkeys((target_provider, *(rapid_providers if enable_rapid and target_provider == "pan115" else ()))))
    return available if override is None else tuple(provider for provider in available if provider in override)


def filter_reason(hit: ResourceHit, query: SearchQuery) -> str | None:
    if hit.resource_kind == "unknown":
        return "RESOURCE_KIND_UNKNOWN" if not query.enable_rapid else None
    if hit.resource_kind not in query.resource_kinds:
        return "RESOURCE_KIND_FILTERED"
    if hit.resource_kind == "share":
        if hit.provider_id != query.target_provider and not query.enable_rapid:
            return "RAPID_DISABLED_BY_POLICY"
        if hit.provider_id not in query.source_providers:
            return "SOURCE_PROVIDER_UNAVAILABLE"
    return None
