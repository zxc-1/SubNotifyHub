"""Validate versioned per-title episode mappings used by media workflows."""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

SeasonNumber = Annotated[int, Field(ge=0, le=10000)]
EpisodeNumber = Annotated[int, Field(ge=1, le=10000)]
EpisodeRange = Annotated[list[EpisodeNumber], Field(min_length=2, max_length=2)]


class EpisodeMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_default=True)

    resource_season: SeasonNumber
    resource_episodes_range: EpisodeRange
    tmdb_season: SeasonNumber
    tmdb_episodes_range: EpisodeRange

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        source, target = self.resource_episodes_range, self.tmdb_episodes_range
        if source[1] < source[0] or target[1] < target[0] or source[1] - source[0] != target[1] - target[0]:
            raise ValueError("Resource and TMDB episode ranges must be ascending and have the same length")
        return self


def _overlap(left: tuple[int, list[int]], right: tuple[int, list[int]]) -> bool:
    return left[0] == right[0] and max(left[1][0], right[1][0]) <= min(left[1][1], right[1][1])


class SeasonMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_default=True)

    tmdb_id: Annotated[int, Field(ge=1, le=2**63 - 1)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    enabled: bool = True
    notes: Annotated[str, Field(max_length=2000)] = ""
    mappings: Annotated[list[EpisodeMapping], Field(min_length=1, max_length=200)]

    @model_validator(mode="after")
    def validate_ambiguity(self) -> Self:
        sources = [(row.resource_season, row.resource_episodes_range) for row in self.mappings]
        targets = [(row.tmdb_season, row.tmdb_episodes_range) for row in self.mappings]
        for index, (source, target) in enumerate(zip(sources, targets, strict=True)):
            if any(_overlap(source, other) for other in sources[:index]) or any(_overlap(target, other) for other in targets[:index]):
                raise ValueError("Episode mapping source and target ranges must each be unique")
            if source != target and any(_overlap(target, other) for other in sources):
                raise ValueError("Mapped catalog coordinates cannot also be resource coordinates")
        return self


def unique_season_mappings(values: list[SeasonMapping]) -> list[SeasonMapping]:
    if len({entry.tmdb_id for entry in values}) != len(values):
        raise ValueError("Each TMDB television title must have one season mapping entry")
    return values


def release_mappings(values: list[SeasonMapping], media_type: str, tmdb_id: int) -> tuple[dict, ...]:
    if media_type != "tv":
        return ()
    selected = next((row for row in values if row.tmdb_id == tmdb_id and row.enabled), None)
    return tuple(row.model_dump() for row in selected.mappings) if selected else ()
