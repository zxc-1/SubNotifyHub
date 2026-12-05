"""Cloud file identities, matching evidence and organization actions."""

from dataclasses import dataclass

from ._validation import require_ids


@dataclass(frozen=True, slots=True)
class CloudEntry:
    binding_id: str
    file_id: str
    parent_id: str
    name: str
    is_dir: bool
    size: int
    sha1: str | None
    pickcode: str | None
    modified_at_ms: int | None

    def __post_init__(self) -> None:
        require_ids(binding_id=self.binding_id, file_id=self.file_id, parent_id=self.parent_id)
        if self.pickcode is not None:
            require_ids(pickcode=self.pickcode)


@dataclass(frozen=True, slots=True)
class DirectoryPage:
    entries: tuple[CloudEntry, ...]
    next_cursor: str | None
    complete: bool


@dataclass(frozen=True, slots=True)
class EpisodeKey:
    media_type: str
    tmdb_id: int
    season: int
    episode: int

    def __post_init__(self) -> None:
        if type(self.tmdb_id) is not int or self.tmdb_id < 1:
            raise ValueError("tmdb_id must be a positive integer")
        if type(self.season) is not int or type(self.episode) is not int:
            raise ValueError("season and episode must be integers")
        if self.media_type == "movie" and (self.season, self.episode) == (-1, -1):
            return
        if self.media_type == "tv" and self.season >= 0 and self.episode >= 1:
            return
        raise ValueError("invalid season and episode for media_type")


@dataclass(frozen=True, slots=True)
class ParsedName:
    title: str
    year: int | None
    season_episodes: tuple[tuple[int, int], ...]
    quality: dict
    explicit_tmdb_id: int | None
    explicit_tmdb_ids: tuple[int, ...] = ()


def media_year_matches(media_type: str, year: int | None, series_year: int | None, seasons, season_years: dict[str, int]) -> bool:
    if year is None or year == series_year:
        return True
    if media_type == "tv" and seasons and all(season_years.get(str(season)) == year for season in seasons):
        return True
    return series_year is None and not any(str(season) in season_years for season in seasons)


@dataclass(frozen=True, slots=True)
class MediaEvidence:
    title: str
    year: int | None
    episodes: tuple[EpisodeKey, ...]
    quality: dict
    confidence: float
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PlanAction:
    action_id: str
    kind: str
    file_ref: dict
    before: dict
    after: dict
    operation_key: str
    ordinal: int
    depends_on: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_ids(action_id=self.action_id, operation_key=self.operation_key)
