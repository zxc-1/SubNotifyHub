from __future__ import annotations

import re
from math import isfinite

from pydantic import field_validator, model_validator

from forward_bridge.models import ForwardSubscribePayload

MAX_TMDB_ID = (2**63 - 2) // 2


def parse_tmdb_id(value: object) -> int:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]+", value.strip()):
        number = int(value.strip())
    else:
        raise ValueError("tmdbid must be a positive decimal integer")
    if not 1 <= number <= MAX_TMDB_ID:
        raise ValueError("tmdbid is outside the supported Int64 identity range")
    return number


def parse_media_id(value: str) -> int:
    match = re.fullmatch(r"tmdb:([0-9]+)", value)
    if match is None:
        raise ValueError("mediaid must be tmdb:<positive integer>")
    return parse_tmdb_id(match.group(1))


class RexSubscribePayload(ForwardSubscribePayload):
    media_source: str | None = None
    media_id: str | None = None

    @field_validator("tmdbid", mode="before")
    @classmethod
    def normalize_tmdbid(cls, value):
        return str(parse_tmdb_id(value))

    @field_validator("type", mode="before")
    @classmethod
    def normalize_type(cls, value):
        if value is None or value == "":
            return None
        mapped = {"电影": "movie", "电视剧": "tv", "movie": "movie", "tv": "tv"}.get(str(value).strip().lower())
        if mapped is None:
            raise ValueError("unsupported media type")
        return mapped

    @field_validator("year", mode="before")
    @classmethod
    def validate_year_type(cls, value):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (str, int, float))):
            raise ValueError("year must be str or integer-like")
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("year must be integer-like")
        return value

    @field_validator("season", mode="before")
    @classmethod
    def validate_season_finite(cls, value):
        if isinstance(value, float) and not isfinite(value):
            raise ValueError("season must be finite")
        return value

    @model_validator(mode="after")
    def validate_media_identity(self):
        if self.media_source not in (None, "themoviedb"):
            raise ValueError("unsupported media source")
        if self.media_id is not None and parse_tmdb_id(self.media_id) != int(self.tmdbid):
            raise ValueError("media_id and tmdbid differ")
        return self

    def to_forward(self) -> ForwardSubscribePayload:
        fields = self.model_dump(exclude={"media_source", "media_id"})
        fields["source_tag"] = "Rex 客户端"
        return ForwardSubscribePayload.model_validate(fields)
