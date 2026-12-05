"""Search inputs, discovered resources and per-source diagnostics."""

from dataclasses import dataclass, field

from ._validation import require_ids
from .library import MediaEvidence, media_year_matches

_SEARCHABLE_RESOURCE_KINDS = frozenset({"share", "magnet"})
_RESOURCE_KINDS = _SEARCHABLE_RESOURCE_KINDS | {"unknown"}
_ACCESS_STATES = frozenset({"ready", "locked", "unsupported"})
_SEARCH_STATUSES = frozenset({"success", "partial", "failed", "not_configured", "unsupported"})
_SOURCE_STATUSES = _SEARCH_STATUSES | {"skipped"}


@dataclass(frozen=True, slots=True)
class SearchQuery:
    media_type: str
    tmdb_id: int
    title: str
    original_title: str | None
    year: int | None
    seasons: tuple[int, ...]
    season_names: tuple[str, ...]
    custom_keywords: tuple[str, ...]
    requested_sources: tuple[str, ...]
    source_providers: tuple[str, ...]
    resource_kinds: tuple[str, ...]
    enable_rapid: bool
    aliases: tuple[str, ...] = ()
    season_years: dict[str, int] = field(default_factory=dict)
    episode_mappings: tuple[dict, ...] = ()
    canonical: dict = field(default_factory=dict)
    target_provider: str = "pan115"
    target_binding_id: str | None = None

    def __post_init__(self) -> None:
        if not _SEARCHABLE_RESOURCE_KINDS.issuperset(self.resource_kinds):
            raise ValueError("invalid search resource_kinds")

    def accepts_year(self, year: int | None, seasons=()) -> bool:
        return media_year_matches(self.media_type, year, self.year, seasons, self.season_years)

    def source_seasons(self) -> tuple[int, ...]:
        """Keep both catalog numbering and configured release numbering discoverable."""
        return tuple(sorted({*self.seasons, *(row["resource_season"] for row in self.episode_mappings if row["tmdb_season"] in self.seasons)}))


@dataclass(frozen=True, slots=True)
class ResourceProvenance:
    source_id: str
    query: str | None
    channel_id: str | None
    message_id: str | None
    page: int | None
    published_at_ms: int | None
    upstream_source: str | None = None

    def __post_init__(self) -> None:
        require_ids(source_id=self.source_id)


@dataclass(frozen=True, slots=True)
class ResourceHit:
    hit_id: str
    resource_kind: str
    access_state: str
    provider_id: str | None
    source_ref: dict
    secret_ref: str | None
    evidence: MediaEvidence
    reported_tmdb_id: int | None
    reported_media_type: str | None
    provenance: tuple[ResourceProvenance, ...]

    def __post_init__(self) -> None:
        require_ids(hit_id=self.hit_id)
        if self.resource_kind not in _RESOURCE_KINDS:
            raise ValueError("invalid resource_kind")
        if self.access_state not in _ACCESS_STATES:
            raise ValueError("invalid access_state")
        if self.provider_id is not None:
            if self.resource_kind != "share":
                raise ValueError("provider_id is only valid for shares")
            require_ids(provider_id=self.provider_id)


@dataclass(frozen=True, slots=True)
class SourceOutcome:
    source_id: str
    status: str
    hits: tuple[ResourceHit, ...]
    requests: int
    pages: int
    truncated: bool
    error_code: str | None
    retry_at_ms: int | None
    channel_errors: dict[str, str]
    user_entry_url: str | None = None

    def __post_init__(self) -> None:
        require_ids(source_id=self.source_id)
        if self.status not in _SOURCE_STATUSES:
            raise ValueError("invalid source status")


@dataclass(frozen=True, slots=True)
class SearchResult:
    hits: tuple[ResourceHit, ...]
    status: str
    outcomes: tuple[SourceOutcome, ...]
    truncated: bool

    def __post_init__(self) -> None:
        if self.status not in _SEARCH_STATUSES:
            raise ValueError("invalid aggregate search status")
